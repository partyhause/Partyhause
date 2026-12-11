"""Contract tests for the authenticated PartyBoard MCP endpoint."""

import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.session_auth import sign_token
from events.models import Event
from onboarding.models import OnboardingResponse
from partyboard.models import PartyBoardSticky, PartyBoardTask

User = get_user_model()
URL = '/api/mcp/partyboard/'


def _user(email):
    user = User.objects.create_user(email=email, password='pass12345')
    user.email_verified = True
    user.save(update_fields=['email_verified'])
    return user


def _client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {sign_token(user)}')
    return client


def _event(host, name='Planning event'):
    start = timezone.now() + timedelta(days=30)
    return Event.objects.create(
        host=host,
        name=name,
        start_date=start,
        end_date=start + timedelta(hours=3),
    )


def _payload(method, params=None, request_id='request-1'):
    payload = {'jsonrpc': '2.0', 'method': method}
    if request_id is not None:
        payload['id'] = request_id
    if params is not None:
        payload['params'] = params
    return payload


def _call(client, name, arguments):
    return client.post(
        URL,
        _payload('tools/call', {'name': name, 'arguments': arguments}),
        format='json',
    )


def _result(response):
    assert response.status_code == 200, response.content
    body = response.json()
    assert 'error' not in body, body
    return body['result']


class McpProtocolTests(TestCase):
    def setUp(self):
        self.user = _user('mcp-host@example.com')
        self.client = _client(self.user)

    def test_requires_a_verified_bearer_token(self):
        response = APIClient().post(URL, _payload('initialize'), format='json')
        self.assertEqual(response.status_code, 401)

        unverified = User.objects.create_user(
            email='mcp-unverified@example.com', password='pass12345'
        )
        response = _client(unverified).post(URL, _payload('initialize'), format='json')
        self.assertEqual(response.status_code, 403)

    def test_initialize_and_tool_discovery(self):
        initialized = _result(self.client.post(URL, _payload('initialize'), format='json'))
        self.assertEqual(initialized['protocolVersion'], '2025-03-26')
        self.assertIn('tools', initialized['capabilities'])

        listed = _result(self.client.post(URL, _payload('tools/list'), format='json'))
        names = {tool['name'] for tool in listed['tools']}
        self.assertEqual(names, {
            'partyboard_list_stickies',
            'partyboard_create_sticky',
            'partyboard_move_sticky',
            'partyboard_vote_sticky',
            'partyboard_convert_sticky_to_task',
            'partyboard_list_tasks',
            'partyboard_delete_sticky',
        })
        for tool in listed['tools']:
            self.assertEqual(tool['inputSchema']['type'], 'object')
            self.assertIs(tool['inputSchema']['additionalProperties'], False)

    def test_initialized_notification_has_no_json_rpc_response(self):
        response = self.client.post(
            URL,
            _payload('notifications/initialized', request_id=None),
            format='json',
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.content, b'')

    def test_invalid_json_is_a_json_rpc_parse_error(self):
        response = self.client.post(URL, '{broken', content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['error']['code'], -32700)

    def test_unknown_tool_is_an_invalid_params_error(self):
        response = _call(self.client, 'partyboard_drop_database', {})
        self.assertEqual(response.json()['error']['code'], -32602)


class McpPartyboardAuthorizationTests(TestCase):
    def setUp(self):
        self.host = _user('mcp-owner@example.com')
        self.outsider = _user('mcp-outsider@example.com')
        for user in (self.host, self.outsider):
            OnboardingResponse.objects.create(
                user=user, responses={'autonomy_level': 'act_autonomously'}
            )
        self.event = _event(self.host)
        self.other_event = _event(self.outsider, name='Other event')
        self.client = _client(self.host)
        self.outside_client = _client(self.outsider)

    def test_outsider_cannot_read_or_write_a_private_event(self):
        read = _result(_call(self.outside_client, 'partyboard_list_stickies', {
            'event_id': self.event.id,
        }))
        self.assertTrue(read['isError'])
        self.assertEqual(read['structuredContent']['error'], 'Permission denied')

        write = _result(_call(self.outside_client, 'partyboard_create_sticky', {
            'event_id': self.event.id,
            'data': {'content': 'unauthorized'},
        }))
        self.assertTrue(write['isError'])
        self.assertFalse(PartyBoardSticky.objects.filter(event=self.event).exists())

    def test_sticky_from_another_event_cannot_become_a_task(self):
        foreign_sticky = PartyBoardSticky.objects.create(
            event=self.other_event,
            creator=self.outsider,
            data={'content': 'foreign'},
        )
        result = _result(_call(self.client, 'partyboard_convert_sticky_to_task', {
            'sticky_id': foreign_sticky.id,
            'title': 'stolen',
        }))
        self.assertTrue(result['isError'])
        self.assertFalse(PartyBoardTask.objects.filter(sticky=foreign_sticky).exists())


class McpPartyboardToolTests(TestCase):
    def setUp(self):
        self.user = _user('mcp-tools@example.com')
        OnboardingResponse.objects.create(
            user=self.user, responses={'autonomy_level': 'act_autonomously'}
        )
        self.event = _event(self.user)
        self.client = _client(self.user)

    def test_create_and_list_stickies_without_creator_pii(self):
        created = _result(_call(self.client, 'partyboard_create_sticky', {
            'event_id': self.event.id,
            'type': 'idea',
            'category': 'welcome',
            'data': {'content': 'Welcome guests'},
            'position_x': 120,
            'position_y': 80,
        }))
        self.assertFalse(created['isError'])
        sticky_id = created['structuredContent']['sticky']['id']
        sticky = PartyBoardSticky.objects.get(id=sticky_id)
        self.assertEqual(sticky.creator, self.user)
        self.assertEqual((sticky.position_x, sticky.position_y), (120, 80))

        listed = _result(_call(self.client, 'partyboard_list_stickies', {
            'event_id': self.event.id,
        }))
        self.assertEqual(listed['structuredContent']['count'], 1)
        wire_text = listed['content'][0]['text']
        self.assertNotIn('created_by_name', wire_text)
        self.assertNotIn(self.user.email, wire_text)

    def test_move_vote_convert_and_delete_sticky(self):
        sticky = PartyBoardSticky.objects.create(
            event=self.event,
            creator=self.user,
            data={'content': 'Book the DJ'},
        )

        moved = _result(_call(self.client, 'partyboard_move_sticky', {
            'sticky_id': sticky.id,
            'position': {'x': 300, 'y': 200},
            'z_index': 4,
        }))
        self.assertFalse(moved['isError'])
        sticky.refresh_from_db()
        self.assertEqual((sticky.position_x, sticky.position_y, sticky.z_index), (300, 200, 4))

        voted = _result(_call(self.client, 'partyboard_vote_sticky', {
            'sticky_id': sticky.id,
            'direction': 'up',
        }))
        self.assertEqual(voted['structuredContent']['votes'], 1)
        self.assertTrue(voted['structuredContent']['user_has_voted'])

        converted = _result(_call(self.client, 'partyboard_convert_sticky_to_task', {
            'sticky_id': sticky.id,
            'title': 'Confirm DJ booking',
            'priority': 'high',
            'estimated_cost': 450,
        }))
        self.assertEqual(converted['structuredContent']['status'], 'created')
        task = PartyBoardTask.objects.get(sticky=sticky)
        self.assertEqual(task.title, 'Confirm DJ booking')
        self.assertEqual(task.priority, 'high')

        tasks = _result(_call(self.client, 'partyboard_list_tasks', {
            'event_id': self.event.id,
        }))
        self.assertEqual(tasks['structuredContent']['count'], 1)
        self.assertNotIn('created_by_name', tasks['content'][0]['text'])

        deleted = _result(_call(self.client, 'partyboard_delete_sticky', {
            'sticky_id': sticky.id,
        }))
        self.assertFalse(deleted['isError'])
        self.assertFalse(PartyBoardSticky.objects.filter(id=sticky.id).exists())
        self.assertFalse(PartyBoardTask.objects.filter(id=task.id).exists())

    def test_rest_validation_is_returned_as_a_tool_error(self):
        result = _result(_call(self.client, 'partyboard_create_sticky', {
            'event_id': self.event.id,
            'type': 'not-a-sticky-type',
            'data': {'content': 'bad'},
        }))
        self.assertTrue(result['isError'])
        self.assertEqual(result['structuredContent']['error'], 'Invalid sticky type')
        self.assertFalse(PartyBoardSticky.objects.filter(event=self.event).exists())
