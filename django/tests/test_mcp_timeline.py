"""Contract tests for the authenticated timeline MCP endpoint."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.session_auth import sign_token
from events.models import Event
from onboarding.models import OnboardingResponse
from timeline.models import TimelineBlock

User = get_user_model()
URL = '/api/mcp/timeline/'


def _user(email):
    user = User.objects.create_user(email=email, password='pass12345')
    user.email_verified = True
    user.save(update_fields=['email_verified'])
    return user


def _client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {sign_token(user)}')
    return client


def _event(host, public=False):
    start = timezone.now() + timedelta(days=30)
    return Event.objects.create(
        host=host,
        name='Timeline MCP event',
        start_date=start,
        end_date=start + timedelta(hours=3),
        is_public=public,
        privacy='public' if public else 'private',
    )


def _call(client, name, arguments):
    return client.post(URL, {
        'jsonrpc': '2.0',
        'id': 'timeline-request',
        'method': 'tools/call',
        'params': {'name': name, 'arguments': arguments},
    }, format='json')


def _result(response):
    assert response.status_code == 200, response.content
    body = response.json()
    assert 'error' not in body, body
    return body['result']


class McpTimelineTests(TestCase):
    def setUp(self):
        self.host = _user('timeline-host@example.com')
        self.outsider = _user('timeline-outsider@example.com')
        for user in (self.host, self.outsider):
            OnboardingResponse.objects.create(
                user=user, responses={'autonomy_level': 'act_autonomously'}
            )
        self.event = _event(self.host)
        self.client = _client(self.host)
        self.outside_client = _client(self.outsider)

    def test_requires_a_verified_bearer_token(self):
        response = APIClient().post(URL, {
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list',
        }, format='json')
        self.assertEqual(response.status_code, 401)

    def test_discovers_schedule_crud_tools(self):
        result = _result(self.client.post(URL, {
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list',
        }, format='json'))
        self.assertEqual({tool['name'] for tool in result['tools']}, {
            'timeline_list_blocks',
            'timeline_create_block',
            'timeline_update_block',
            'timeline_delete_block',
        })

    def test_create_read_update_and_delete_one_block(self):
        start = timezone.now() + timedelta(days=31)
        created = _result(_call(self.client, 'timeline_create_block', {
            'event_id': self.event.id,
            'label': 'Welcome drinks',
            'start_time': start.isoformat(),
            'duration': 30,
            'type': 'meal',
            'host_notes': 'Confirm allergies',
            'guest_visible': True,
            'order_index': 2,
        }))
        self.assertFalse(created['isError'])
        block_id = created['structuredContent']['block']['id']
        block = TimelineBlock.objects.get(id=block_id)
        self.assertEqual(block.duration, 30)
        self.assertEqual(block.order_index, 2)

        listed = _result(_call(self.client, 'timeline_list_blocks', {
            'event_id': self.event.id,
        }))
        self.assertEqual(listed['structuredContent']['count'], 1)
        self.assertEqual(
            listed['structuredContent']['blocks'][0]['host_notes'],
            'Confirm allergies',
        )

        updated = _result(_call(self.client, 'timeline_update_block', {
            'block_id': block_id,
            'label': 'Welcome dinner',
            'duration': 45,
        }))
        self.assertEqual(updated['structuredContent']['block']['label'], 'Welcome dinner')
        block.refresh_from_db()
        self.assertEqual(block.duration, 45)
        self.assertEqual(block.type, 'meal')

        deleted = _result(_call(self.client, 'timeline_delete_block', {
            'block_id': block_id,
        }))
        self.assertFalse(deleted['isError'])
        self.assertFalse(TimelineBlock.objects.filter(id=block_id).exists())

    def test_outsider_cannot_read_or_write_a_private_schedule(self):
        read = _result(_call(self.outside_client, 'timeline_list_blocks', {
            'event_id': self.event.id,
        }))
        self.assertTrue(read['isError'])

        write = _result(_call(self.outside_client, 'timeline_create_block', {
            'event_id': self.event.id,
            'label': 'Unauthorized',
            'start_time': timezone.now().isoformat(),
            'duration': 15,
        }))
        self.assertTrue(write['isError'])
        self.assertFalse(TimelineBlock.objects.filter(event=self.event).exists())

    def test_public_reader_gets_only_guest_visible_blocks_without_host_notes(self):
        public_event = _event(self.host, public=True)
        visible = TimelineBlock.objects.create(
            event=public_event,
            label='Public speech',
            start_time=timezone.now() + timedelta(days=31),
            duration=20,
            type='speech',
            host_notes='Do not leak the speaker briefing',
            guest_visible=True,
        )
        TimelineBlock.objects.create(
            event=public_event,
            label='Host rehearsal',
            start_time=timezone.now() + timedelta(days=30),
            duration=20,
            host_notes='Private preparation',
            guest_visible=False,
        )

        result = _result(_call(self.outside_client, 'timeline_list_blocks', {
            'event_id': public_event.id,
        }))
        self.assertFalse(result['isError'])
        self.assertEqual(result['structuredContent']['count'], 1)
        block = result['structuredContent']['blocks'][0]
        self.assertEqual(block['id'], visible.id)
        self.assertNotIn('host_notes', block)
        self.assertNotIn('speaker briefing', result['content'][0]['text'])

    def test_rest_validation_is_returned_as_a_tool_error(self):
        result = _result(_call(self.client, 'timeline_create_block', {
            'event_id': self.event.id,
            'label': 'Invalid date',
            'start_time': 'not-a-date',
            'duration': 15,
        }))
        self.assertTrue(result['isError'])
        self.assertIn('startTime', result['structuredContent']['error'])
        self.assertFalse(TimelineBlock.objects.filter(event=self.event).exists())
