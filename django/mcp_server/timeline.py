"""Relational event-schedule tools exposed over MCP.

These adapters call the same views as `/api/timeline`. The schedule store is
`timeline_blocks`, not the legacy JSON column on `events`; block ids let the
agent change one row without a read-modify-write of the whole schedule.
"""

from types import SimpleNamespace

from .schemas import APPROVAL_ID

from timeline.views import TimelineCreateView, TimelineEventView


def _request(request, data=None, query=None):
    return SimpleNamespace(user=request.user, data=data or {}, query_params=query or {})


def _list_blocks(request, args):
    return TimelineEventView().get(
        _request(request), args.get('event_id')
    )


def _create_block(request, args):
    return TimelineCreateView().post(_request(request, data=args))


def _update_block(request, args):
    return TimelineEventView().put(
        _request(request, data=args), args.get('block_id')
    )


def _delete_block(request, args):
    return TimelineEventView().delete(
        _request(request, data=args), args.get('block_id')
    )


_EVENT_ID = {
    'type': 'string',
    'format': 'uuid',
    'description': 'Event whose schedule is being read or changed.',
}
_BLOCK_ID = {
    'type': 'string',
    'format': 'uuid',
    'description': 'Timeline block to change. Access is checked against its event.',
}
_MUTABLE_FIELDS = {
    'label': {'type': 'string', 'minLength': 1, 'maxLength': 255},
    'description': {'type': 'string', 'maxLength': 2000},
    'start_time': {
        'type': 'string',
        'format': 'date-time',
        'description': 'ISO-8601 start instant, including timezone.',
    },
    'duration': {
        'type': 'integer',
        'minimum': 1,
        'description': 'Duration in minutes.',
    },
    'type': {
        'type': 'string',
        'enum': ['activity', 'meal', 'speech', 'performance', 'break', 'custom'],
    },
    'host_notes': {
        'type': 'string',
        'maxLength': 2000,
        'description': 'Host-only notes; never returned to guests or public readers.',
    },
    'guest_visible': {'type': 'boolean'},
    'notify_before': {
        'type': 'integer',
        'minimum': 0,
        'description': 'Minutes before start_time to send a reminder.',
    },
    'location': {'type': 'string', 'maxLength': 255},
    'assigned_to': {
        'type': 'array',
        'items': {'type': 'string'},
        'description': 'Assigned user ids, not display names or email addresses.',
    },
    'order_index': {'type': 'integer'},
    'approval_id': APPROVAL_ID,
}

TOOLS = [
    {
        'name': 'timeline_list_blocks',
        'description': (
            "List an event's schedule. Guests and public readers receive only "
            'guest-visible blocks and never host notes.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'event_id': _EVENT_ID},
            'required': ['event_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'timeline_create_block',
        'description': (
            'Add one block to an event schedule. Requires edit access. Read the '
            'schedule first to avoid duplicate or overlapping blocks.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'event_id': _EVENT_ID, **_MUTABLE_FIELDS},
            'required': ['event_id', 'label', 'start_time', 'duration'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'timeline_update_block',
        'description': (
            'Update selected fields on one timeline block. Requires edit access. '
            'Unspecified fields remain unchanged.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'block_id': _BLOCK_ID, **_MUTABLE_FIELDS},
            'required': ['block_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'timeline_delete_block',
        'description': (
            'Permanently delete one timeline block. Requires edit access. Use '
            'only when the user explicitly asked for deletion.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {'block_id': _BLOCK_ID, 'approval_id': APPROVAL_ID},
            'required': ['block_id'],
            'additionalProperties': False,
        },
    },
]

HANDLERS = {
    'timeline_list_blocks': _list_blocks,
    'timeline_create_block': _create_block,
    'timeline_update_block': _update_block,
    'timeline_delete_block': _delete_block,
}
