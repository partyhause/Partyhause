"""Human-facing REST endpoint for approving an exact proposed agent write."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.session_auth import SessionAuthMixin

from .autonomy import create_approval


class ActionApprovalView(SessionAuthMixin, APIView):
    """POST /api/mcp/approvals/ — approve one tool and one argument payload.

    This is deliberately not an MCP tool. The planning agent has no way to mint
    its own approval through the tool protocol; the host application calls this
    endpoint only after a person confirms the rendered action.
    """

    def post(self, request):
        name = request.data.get('tool_name')
        arguments = request.data.get('arguments')
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return Response(
                {'error': 'tool_name and an arguments object are required'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return create_approval(request.user, name, arguments)
