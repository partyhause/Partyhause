"""Quota lifecycle tests for complete tool-using agent turns."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.session_auth import sign_token
from ai_chat.models import AiUsage
from ai_chat.views import FREE_AI_TURNS

User = get_user_model()
CLAIM_URL = '/api/ai/agent/turns/'


def _user(email):
    user = User.objects.create_user(email=email, password='pass12345')
    user.email_verified = True
    user.save(update_fields=['email_verified'])
    return user


def _client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {sign_token(user)}')
    return client


def _settle_url(turn_id):
    return f'/api/ai/agent/turns/{turn_id}/'


class AgentTurnQuotaTests(TestCase):
    def setUp(self):
        self.user = _user('agent-quota@example.com')
        self.client = _client(self.user)

    def claim(self):
        return self.client.post(CLAIM_URL, {}, format='json')

    def test_requires_a_verified_bearer_token(self):
        self.assertEqual(APIClient().post(CLAIM_URL, {}, format='json').status_code, 401)

    def test_one_loop_claims_once_and_failed_turns_release_quota(self):
        turn_ids = []
        for _ in range(FREE_AI_TURNS):
            response = self.claim()
            self.assertEqual(response.status_code, 201, response.content)
            turn_ids.append(response.json()['turn_id'])

        exhausted = self.claim()
        self.assertEqual(exhausted.status_code, 402)
        self.assertEqual(exhausted.json()['ai']['remaining'], 0)

        completed = self.client.patch(
            _settle_url(turn_ids[0]), {'outcome': 'completed'}, format='json'
        )
        self.assertEqual(completed.json()['source'], 'llm')
        self.assertEqual(self.claim().status_code, 402)

        failed = self.client.patch(
            _settle_url(turn_ids[1]), {'outcome': 'failed'}, format='json'
        )
        self.assertEqual(failed.json()['source'], 'failed')
        replacement = self.claim()
        self.assertEqual(replacement.status_code, 201)

        sources = list(AiUsage.objects.filter(user=self.user).values_list('source', flat=True))
        self.assertEqual(sources.count('agent_pending'), 2)
        self.assertEqual(sources.count('llm'), 1)
        self.assertEqual(sources.count('failed'), 1)

    def test_settlement_is_idempotent_and_does_not_resurrect_a_failed_turn(self):
        turn_id = self.claim().json()['turn_id']
        url = _settle_url(turn_id)
        first = self.client.patch(url, {'outcome': 'failed'}, format='json')
        self.assertTrue(first.json()['settled'])

        repeated = self.client.patch(url, {'outcome': 'completed'}, format='json')
        self.assertFalse(repeated.json()['settled'])
        self.assertEqual(repeated.json()['source'], 'failed')
        self.assertEqual(AiUsage.objects.get(id=turn_id).source, 'failed')

    def test_only_the_owner_can_settle_a_turn(self):
        turn_id = self.claim().json()['turn_id']
        other = _client(_user('agent-quota-other@example.com'))

        response = other.patch(_settle_url(turn_id), {'outcome': 'completed'}, format='json')

        self.assertEqual(response.status_code, 404)
        self.assertEqual(AiUsage.objects.get(id=turn_id).source, 'agent_pending')

    def test_invalid_outcome_is_rejected(self):
        turn_id = self.claim().json()['turn_id']
        response = self.client.patch(
            _settle_url(turn_id), {'outcome': 'perhaps'}, format='json'
        )
        self.assertEqual(response.status_code, 400)

    def test_abandoned_pending_turn_expires_instead_of_locking_quota_forever(self):
        turn_id = self.claim().json()['turn_id']
        AiUsage.objects.filter(id=turn_id).update(
            created_at=timezone.now() - timedelta(minutes=16)
        )

        replacement = self.claim()

        self.assertEqual(replacement.status_code, 201)
        self.assertEqual(AiUsage.objects.get(id=turn_id).source, 'failed')
