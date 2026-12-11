"""Autonomy policy and exact-approval tests for agent writes."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.session_auth import sign_token
from events.models import Event
from mcp_server.models import AgentActionApproval
from onboarding.models import OnboardingResponse
from partyboard.models import PartyBoardSticky
from timeline.models import TimelineBlock

User = get_user_model()
BOARD_URL = '/api/mcp/partyboard/'
TIMELINE_URL = '/api/mcp/timeline/'
APPROVALS_URL = '/api/mcp/approvals/'


def _user(email, level=None):
    user = User.objects.create_user(email=email, password='pass12345')
    user.email_verified = True
    user.save(update_fields=['email_verified'])
    if level is not None:
        OnboardingResponse.objects.create(
            user=user, responses={'autonomy_level': level}
        )
    return user


def _client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {sign_token(user)}')
    return client


def _call(client, url, name, arguments):
    return client.post(url, {
        'jsonrpc': '2.0',
        'id': 'autonomy-request',
        'method': 'tools/call',
        'params': {'name': name, 'arguments': arguments},
    }, format='json')


def _result(response):
    assert response.status_code == 200, response.content
    body = response.json()
    assert 'error' not in body, body
    return body['result']


class McpAutonomyTests(TestCase):
    def setUp(self):
        start = timezone.now() + timedelta(days=30)
        self.user = _user('autonomy@example.com')
        self.event = Event.objects.create(
            host=self.user,
            name='Autonomy event',
            start_date=start,
            end_date=start + timedelta(hours=2),
        )
        self.client = _client(self.user)
        self.create_args = {
            'event_id': self.event.id,
            'data': {'content': 'Agent proposal'},
        }

    def set_level(self, level):
        obj, _ = OnboardingResponse.objects.get_or_create(user=self.user)
        obj.responses = {**(obj.responses or {}), 'autonomy_level': level}
        obj.save(update_fields=['responses'])

    def create_approval(self, arguments=None):
        return self.client.post(APPROVALS_URL, {
            'tool_name': 'partyboard_create_sticky',
            'arguments': self.create_args if arguments is None else arguments,
        }, format='json')

    def test_missing_level_defaults_to_read_only(self):
        read = _result(_call(self.client, BOARD_URL, 'partyboard_list_stickies', {
            'event_id': self.event.id,
        }))
        self.assertFalse(read['isError'])

        write = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', self.create_args))
        self.assertTrue(write['isError'])
        self.assertEqual(write['structuredContent']['code'], 'AUTONOMY_WRITE_FORBIDDEN')
        self.assertEqual(write['structuredContent']['autonomy_level'], 'suggest')
        self.assertFalse(PartyBoardSticky.objects.filter(event=self.event).exists())

    def test_draft_cannot_write_either(self):
        self.set_level('draft')
        write = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', self.create_args))
        self.assertEqual(write['structuredContent']['code'], 'AUTONOMY_WRITE_FORBIDDEN')

    def test_autonomous_level_can_write(self):
        self.set_level('act_autonomously')
        result = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', self.create_args))
        self.assertFalse(result['isError'])
        self.assertEqual(PartyBoardSticky.objects.filter(event=self.event).count(), 1)

    def test_approval_binds_exact_arguments_and_cannot_be_replayed(self):
        self.set_level('act_with_approval')
        missing = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', self.create_args))
        self.assertEqual(missing['structuredContent']['code'], 'APPROVAL_REQUIRED')

        approved = self.create_approval()
        self.assertEqual(approved.status_code, 201, approved.content)
        approval_id = approved.json()['approval_id']

        tampered = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', {
            **self.create_args,
            'data': {'content': 'Changed after approval'},
            'approval_id': approval_id,
        }))
        self.assertEqual(tampered['structuredContent']['code'], 'APPROVAL_REQUIRED')
        self.assertFalse(PartyBoardSticky.objects.filter(event=self.event).exists())

        executed = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', {
            **self.create_args,
            'approval_id': approval_id,
        }))
        self.assertFalse(executed['isError'])
        self.assertEqual(PartyBoardSticky.objects.filter(event=self.event).count(), 1)
        approval = AgentActionApproval.objects.get(id=approval_id)
        self.assertIsNotNone(approval.used_at)

        replayed = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', {
            **self.create_args,
            'approval_id': approval_id,
        }))
        self.assertEqual(replayed['structuredContent']['code'], 'APPROVAL_REQUIRED')
        self.assertEqual(PartyBoardSticky.objects.filter(event=self.event).count(), 1)

    def test_expired_approval_is_refused(self):
        self.set_level('act_with_approval')
        approval_id = self.create_approval().json()['approval_id']
        AgentActionApproval.objects.filter(id=approval_id).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        result = _result(_call(self.client, BOARD_URL, 'partyboard_create_sticky', {
            **self.create_args,
            'approval_id': approval_id,
        }))
        self.assertEqual(result['structuredContent']['code'], 'APPROVAL_REQUIRED')
        self.assertFalse(PartyBoardSticky.objects.filter(event=self.event).exists())

    def test_approval_endpoint_is_not_an_agent_self_approval_primitive(self):
        response = self.create_approval()
        self.assertEqual(response.status_code, 403)

        self.set_level('act_with_approval')
        read_tool = self.client.post(APPROVALS_URL, {
            'tool_name': 'partyboard_list_stickies',
            'arguments': {'event_id': self.event.id},
        }, format='json')
        self.assertEqual(read_tool.status_code, 400)

    def test_timeline_uses_the_same_policy(self):
        args = {
            'event_id': self.event.id,
            'label': 'Unapproved schedule change',
            'start_time': timezone.now().isoformat(),
            'duration': 15,
        }
        denied = _result(_call(self.client, TIMELINE_URL, 'timeline_create_block', args))
        self.assertEqual(denied['structuredContent']['code'], 'AUTONOMY_WRITE_FORBIDDEN')
        self.assertFalse(TimelineBlock.objects.filter(event=self.event).exists())
