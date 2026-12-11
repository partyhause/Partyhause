"""Quota lifecycle for tool-using agent turns.

A single `Harness.run` may make several LLM completions and MCP calls. It claims
once before starting and settles once at the end, so multi-step planning costs
one turn rather than one turn per completion. Failed turns release the claim;
abandoned claims expire conservatively after fifteen minutes.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.session_auth import SessionAuthMixin

from .models import AiUsage
from .views import FREE_AI_TURNS, _load_entitlement

AGENT_PENDING_TTL = timedelta(minutes=15)
ACTIVE_SOURCES = ('llm', 'agent_pending')


def _ai_payload(entitlement, used):
    return {
        **entitlement.get('ai', {}),
        'used': used,
        'limit': FREE_AI_TURNS,
        'remaining': max(0, FREE_AI_TURNS - used),
    }


class AgentTurnView(SessionAuthMixin, APIView):
    """POST /api/ai/agent/turns/ — claim one complete agent loop."""

    def post(self, request):
        with transaction.atomic():
            # Serialize claims per account. A count-then-insert without this
            # lock lets two concurrent runs both pass the same free-turn count.
            get_user_model().objects.select_for_update().get(id=request.user.id)
            AiUsage.objects.filter(
                user=request.user,
                source='agent_pending',
                created_at__lt=timezone.now() - AGENT_PENDING_TTL,
            ).update(source='failed')

            entitlement = _load_entitlement(request.user)
            used = AiUsage.objects.filter(
                user=request.user, source__in=ACTIVE_SOURCES
            ).count()
            if entitlement.get('is_entitled', False):
                return Response({
                    'success': True,
                    'turn_id': None,
                    'entitled': True,
                    'ai': _ai_payload(entitlement, used),
                })

            if used >= FREE_AI_TURNS:
                return Response(
                    {
                        'error': 'Your free turns are used up.',
                        'code': 'PAYMENT_REQUIRED',
                        'paywall': entitlement.get('paywall'),
                        'ai': {**_ai_payload(entitlement, used), 'remaining': 0},
                    },
                    status=402,
                )

            turn = AiUsage.objects.create(user=request.user, source='agent_pending')

        return Response(
            {
                'success': True,
                'turn_id': str(turn.id),
                'entitled': False,
                'ai': _ai_payload(entitlement, used + 1),
            },
            status=status.HTTP_201_CREATED,
        )


class AgentTurnSettleView(SessionAuthMixin, APIView):
    """PATCH /api/ai/agent/turns/:id/ — settle only the caller's claim."""

    def patch(self, request, turn_id):
        outcome = request.data.get('outcome')
        if outcome not in ('completed', 'failed'):
            return Response(
                {'error': "outcome must be 'completed' or 'failed'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            turn = (
                AiUsage.objects.select_for_update()
                .filter(id=turn_id, user=request.user)
                .first()
            )
            if turn is None:
                return Response(
                    {'error': 'Agent turn not found'},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if turn.source != 'agent_pending':
                # Settling twice, or settling after the stale-claim reaper, is
                # idempotent and must not resurrect a failed row as billable.
                return Response({
                    'success': True,
                    'settled': False,
                    'source': turn.source,
                })

            turn.source = 'llm' if outcome == 'completed' else 'failed'
            turn.save(update_fields=['source'])

        return Response({'success': True, 'settled': True, 'source': turn.source})
