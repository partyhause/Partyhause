"""Authenticated MCP Streamable HTTP endpoints.

One endpoint per feature keeps tool discovery and authorization scoped. The
endpoint speaks JSON-RPC over a single POST URL; notifications receive 202 and
requests receive JSON responses. No SSE response is required for this small,
request/response-only tool surface.
"""

import json
import logging

from django.http import HttpResponse, JsonResponse
from rest_framework.views import APIView

from accounts.session_auth import SessionAuthMixin

from .autonomy import execute_with_autonomy
from .partyboard import HANDLERS as PARTYBOARD_HANDLERS
from .partyboard import TOOLS as PARTYBOARD_TOOLS
from .timeline import HANDLERS as TIMELINE_HANDLERS
from .timeline import TOOLS as TIMELINE_TOOLS

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = '2025-03-26'
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def _response(request_id, result=None, error=None):
    payload = {'jsonrpc': '2.0', 'id': request_id}
    if error is not None:
        payload['error'] = error
    else:
        payload['result'] = result
    return JsonResponse(payload)


def _error(request_id, code, message):
    return _response(request_id, error={'code': code, 'message': message})


def _without_personal_names(value):
    """Do not send user names or email fallbacks to a third-party LLM.

    REST payloads include `created_by_name` for display, and that field falls
    back to an email address. MCP responses retain ids and operational data but
    remove that display-only field recursively.
    """
    if isinstance(value, dict):
        return {
            key: _without_personal_names(item)
            for key, item in value.items()
            if key != 'created_by_name'
        }
    if isinstance(value, list):
        return [_without_personal_names(item) for item in value]
    return value


def _tool_result(response):
    data = _without_personal_names(response.data)
    return {
        'content': [
            {
                'type': 'text',
                'text': json.dumps(data, separators=(',', ':'), default=str),
            }
        ],
        'structuredContent': data if isinstance(data, dict) else {'value': data},
        'isError': response.status_code >= 400,
    }


class McpView(SessionAuthMixin, APIView):
    """Shared JSON-RPC dispatch for one feature's tool registry."""

    tools = []
    handlers = {}
    server_name = 'partyhause'
    instructions = ''

    # SessionAuthMixin.initial enforces a valid, verified bearer token before
    # this handler runs. Each tool then applies EventAccess through its REST
    # view; authentication alone never grants access to another event.
    def post(self, request):
        try:
            message = json.loads(request.body.decode('utf-8') or '{}')
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _error(None, PARSE_ERROR, 'Invalid JSON')

        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            return _error(None, INVALID_REQUEST, 'Expected one JSON-RPC 2.0 message')

        method = message.get('method')
        request_id = message.get('id')
        is_notification = 'id' not in message

        if method == 'notifications/initialized':
            return HttpResponse(status=202) if is_notification else _response(request_id, {})
        if is_notification:
            # Other notifications have no response by JSON-RPC definition.
            return HttpResponse(status=202)

        if method == 'initialize':
            return _response(request_id, {
                'protocolVersion': PROTOCOL_VERSION,
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': self.server_name, 'version': '1.0.0'},
                'instructions': self.instructions,
            })

        if method == 'tools/list':
            return _response(request_id, {'tools': self.tools})

        if method != 'tools/call':
            return _error(request_id, METHOD_NOT_FOUND, f'Unknown method: {method}')

        params = message.get('params') or {}
        if not isinstance(params, dict):
            return _error(request_id, INVALID_PARAMS, 'params must be an object')
        name = params.get('name')
        arguments = params.get('arguments') or {}
        handler = self.handlers.get(name)
        if handler is None:
            return _error(request_id, INVALID_PARAMS, f'Unknown tool: {name}')
        if not isinstance(arguments, dict):
            return _error(request_id, INVALID_PARAMS, 'Tool arguments must be an object')

        try:
            result = execute_with_autonomy(request, name, arguments, handler)
        except Exception:
            # Do not return exception text to the model: it may contain schema,
            # SQL or deployment details. The server log retains the traceback.
            logger.exception('MCP tool failed on %s: %s', self.server_name, name)
            return _error(request_id, INTERNAL_ERROR, 'Tool execution failed')

        return _response(request_id, _tool_result(result))


class PartyboardMcpView(McpView):
    """POST /api/mcp/partyboard/ — PartyBoard MCP tools for the caller."""

    tools = PARTYBOARD_TOOLS
    handlers = PARTYBOARD_HANDLERS
    server_name = 'partyhause-partyboard'
    instructions = (
        'Read the board before changing it. Use partyboard tools only for '
        'events the current user may access.'
    )


class TimelineMcpView(McpView):
    """POST /api/mcp/timeline/ — relational event-schedule MCP tools."""

    tools = TIMELINE_TOOLS
    handlers = TIMELINE_HANDLERS
    server_name = 'partyhause-timeline'
    instructions = (
        'Read the schedule before changing it. Create, update or delete one '
        'block at a time; never replace a schedule from a stale read.'
    )
