"""PartyBoard tools exposed over MCP.

Handlers adapt the existing REST views rather than writing models directly.
That keeps `EventAccess`, field validation and payload shapes in one place: the
planning agent has exactly the authority of the user whose JWT it carries, and
no second write path can drift away from the browser's authorization rules.
"""

from types import SimpleNamespace

from .schemas import APPROVAL_ID

from partyboard.views import (
    CreateTaskFromStickyView,
    DeleteStickyView,
    IndexStickiesView,
    IndexTasksView,
    UpdateStickyPositionView,
    UpdateStickyVoteView,
    _create_sticky,
)


def _request(request, data=None, query=None):
    """The small request surface the existing views actually read."""
    return SimpleNamespace(
        user=request.user,
        data=data or {},
        query_params=query or {},
    )


def _list_stickies(request, args):
    return IndexStickiesView().get(
        _request(request, query={
            'event_id': args.get('event_id'),
            'session_id': args.get('session_id'),
        })
    )


def _create(request, args):
    return _create_sticky(_request(request, data=args))


def _move_sticky(request, args):
    return UpdateStickyPositionView().patch(
        _request(request, data=args), args.get('sticky_id')
    )


def _vote(request, args):
    return UpdateStickyVoteView().patch(
        _request(request, data=args), args.get('sticky_id')
    )


def _convert_to_task(request, args):
    return CreateTaskFromStickyView().post(
        _request(request, data=args), args.get('sticky_id')
    )


def _list_tasks(request, args):
    return IndexTasksView().get(
        _request(request, query={'event_id': args.get('event_id')})
    )


def _delete_sticky(request, args):
    return DeleteStickyView().delete(
        _request(request, data=args), args.get('sticky_id')
    )


_EVENT_ID = {
    'type': 'string',
    'format': 'uuid',
    'description': 'Event whose board is being read or changed.',
}
_STICKY_ID = {
    'type': 'string',
    'format': 'uuid',
    'description': 'Sticky to change. It must belong to an event the caller may access.',
}

TOOLS = [
    {
        'name': 'partyboard_list_stickies',
        'description': (
            "List an event's partyboard stickies. Use before proposing board changes "
            'so existing ideas are not duplicated. Returns no creator names or emails.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'event_id': _EVENT_ID,
                'session_id': {'type': 'string', 'format': 'uuid'},
            },
            'required': ['event_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_create_sticky',
        'description': (
            'Create one sticky on an event board. Requires edit access. Supply useful '
            'coordinates rather than leaving every sticky at the default origin.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'event_id': _EVENT_ID,
                'session_id': {'type': 'string', 'format': 'uuid'},
                'type': {
                    'type': 'string',
                    'enum': ['note', 'idea', 'checklist', 'link', 'cost', 'image'],
                },
                'category': {'type': 'string'},
                'data': {
                    'type': 'object',
                    'description': 'Sticky content, for example {"content":"Book the DJ"}.',
                },
                'position_x': {'type': 'integer'},
                'position_y': {'type': 'integer'},
                'width': {'type': 'integer'},
                'height': {'type': 'integer'},
                'z_index': {'type': 'integer'},
                'approval_id': APPROVAL_ID,
            },
            'required': ['event_id', 'data'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_move_sticky',
        'description': 'Move a sticky or change its stacking order. Requires edit access.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'sticky_id': _STICKY_ID,
                'position': {
                    'type': 'object',
                    'properties': {
                        'x': {'type': 'integer'},
                        'y': {'type': 'integer'},
                    },
                    'additionalProperties': False,
                },
                'z_index': {'type': 'integer'},
                'approval_id': APPROVAL_ID,
            },
            'required': ['sticky_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_vote_sticky',
        'description': (
            "Toggle the current user's vote on a sticky, or explicitly set it with "
            "direction 'up' or 'down'."
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'sticky_id': _STICKY_ID,
                'direction': {'type': 'string', 'enum': ['up', 'down', 'toggle']},
                'approval_id': APPROVAL_ID,
            },
            'required': ['sticky_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_convert_sticky_to_task',
        'description': (
            'Turn a sticky into a committed task, or update its existing task. '
            'Requires edit access.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'sticky_id': _STICKY_ID,
                'title': {'type': 'string'},
                'description': {'type': 'string'},
                'assignee_id': {'type': 'string', 'format': 'uuid'},
                'due_date': {'type': 'string', 'format': 'date-time'},
                'priority': {
                    'type': 'string',
                    'enum': ['low', 'medium', 'high', 'critical'],
                },
                'estimated_cost': {'type': 'number'},
                'actual_cost': {'type': 'number'},
                'status': {'type': 'string', 'enum': ['open', 'done']},
                'approval_id': APPROVAL_ID,
            },
            'required': ['sticky_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_list_tasks',
        'description': (
            "List an event's committed board tasks. Returns no assignee or creator "
            'names or emails.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'event_id': _EVENT_ID},
            'required': ['event_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'partyboard_delete_sticky',
        'description': (
            'Permanently delete a sticky and its votes/task. Requires edit access. '
            'Use only when the user explicitly asked for deletion.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'sticky_id': _STICKY_ID, 'approval_id': APPROVAL_ID},
            'required': ['sticky_id'],
            'additionalProperties': False,
        },
    },
]

HANDLERS = {
    'partyboard_list_stickies': _list_stickies,
    'partyboard_create_sticky': _create,
    'partyboard_move_sticky': _move_sticky,
    'partyboard_vote_sticky': _vote,
    'partyboard_convert_sticky_to_task': _convert_to_task,
    'partyboard_list_tasks': _list_tasks,
    'partyboard_delete_sticky': _delete_sticky,
}
