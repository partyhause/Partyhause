"""Server-side autonomy policy for agent tool execution.

A model cannot grant itself authority by emitting `approved: true`. For
`act_with_approval`, a separate REST call creates a short-lived approval of the
exact tool arguments. The agent must receive that approval id from the user or
host application and present it with the unchanged write.
"""

import hashlib
import json
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from onboarding.models import OnboardingResponse

from .models import AgentActionApproval
from .partyboard import HANDLERS as PARTYBOARD_HANDLERS
from .timeline import HANDLERS as TIMELINE_HANDLERS

APPROVAL_TTL = timedelta(minutes=10)
READ_ONLY_TOOLS = {
    'partyboard_list_stickies',
    'partyboard_list_tasks',
    'timeline_list_blocks',
}
HANDLERS = {**PARTYBOARD_HANDLERS, **TIMELINE_HANDLERS}
VALID_LEVELS = {'suggest', 'draft', 'act_with_approval', 'act_autonomously'}


def autonomy_level(user):
    """Return the stored level, failing closed to read-only `suggest`."""
    obj = OnboardingResponse.objects.filter(user=user).first()
    level = (obj.responses or {}).get('autonomy_level') if obj else None
    return level if level in VALID_LEVELS else 'suggest'


def is_write_tool(name):
    """Unknown/new tools are writes by default, never accidental read-only tools."""
    return name in HANDLERS and name not in READ_ONLY_TOOLS


def canonical_arguments(arguments):
    return json.dumps(arguments, sort_keys=True, separators=(',', ':'))


def arguments_hash(arguments):
    return hashlib.sha256(canonical_arguments(arguments).encode('utf-8')).hexdigest()


def _deny(code, message, level, http_status=status.HTTP_403_FORBIDDEN):
    return Response(
        {'error': message, 'code': code, 'autonomy_level': level},
        status=http_status,
    )


def execute_with_autonomy(request, name, arguments, handler):
    """Execute a tool only under the caller's stored autonomy level.

    Successful approval-backed writes consume the approval atomically. Failed
    validation leaves it unused so the user can correct the action and retry;
    a concurrent replay blocks on the row lock and then sees `used_at`.
    """
    level = autonomy_level(request.user)
    clean_arguments = {
        key: value for key, value in arguments.items() if key != 'approval_id'
    }

    if not is_write_tool(name) or level == 'act_autonomously':
        return handler(request, clean_arguments)

    if level != 'act_with_approval':
        return _deny(
            'AUTONOMY_WRITE_FORBIDDEN',
            f"Your assistant is set to '{level}', so it cannot change plans. "
            'Change the autonomy setting to approve changes or act autonomously.',
            level,
        )

    approval_id = arguments.get('approval_id')
    if not isinstance(approval_id, str) or not approval_id:
        return _deny(
            'APPROVAL_REQUIRED',
            'This change needs your approval. Create an approval for the exact '
            'tool arguments, then retry with its approval_id.',
            level,
        )

    with transaction.atomic():
        approval = (
            AgentActionApproval.objects.select_for_update()
            .filter(
                id=approval_id,
                user=request.user,
                tool_name=name,
                used_at__isnull=True,
            )
            .first()
        )
        if (
            approval is None
            or approval.expires_at <= timezone.now()
            or approval.arguments_sha256 != arguments_hash(clean_arguments)
        ):
            return _deny(
                'APPROVAL_REQUIRED',
                'The approval is missing, expired, already used, or does not '
                'match these exact tool arguments.',
                level,
            )

        response = handler(request, clean_arguments)
        if response.status_code < 400:
            approval.used_at = timezone.now()
            approval.save(update_fields=['used_at'])
        return response


def create_approval(user, name, arguments):
    """Create the human-approval artifact for one exact proposed write."""
    level = autonomy_level(user)
    if level != 'act_with_approval':
        return _deny(
            'AUTONOMY_APPROVAL_NOT_AVAILABLE',
            "Approvals are used when your assistant is set to 'act_with_approval'. "
            f"The current setting is '{level}'.",
            level,
        )
    if not is_write_tool(name):
        return Response(
            {'error': 'tool_name must identify a write tool'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if 'approval_id' in arguments:
        return Response(
            {'error': 'arguments must not contain approval_id'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    approval = AgentActionApproval.objects.create(
        user=user,
        tool_name=name,
        arguments=arguments,
        arguments_sha256=arguments_hash(arguments),
        expires_at=timezone.now() + APPROVAL_TTL,
    )
    return Response(
        {
            'approval_id': str(approval.id),
            'tool_name': approval.tool_name,
            'arguments': approval.arguments,
            'expires_at': approval.expires_at.isoformat(),
        },
        status=status.HTTP_201_CREATED,
    )
