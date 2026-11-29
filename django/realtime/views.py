from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.session_auth import SessionAuthMixin

try:
    from azure.messaging.webpubsubservice import WebPubSubServiceClient
except ImportError:  # pragma: no cover - production installs requirements.txt
    WebPubSubServiceClient = None


def _service():
    if WebPubSubServiceClient is None:
        return None
    connection_string = getattr(settings, 'WEBPUBSUB_CONNECTION_STRING', '')
    if not connection_string:
        return None
    return WebPubSubServiceClient.from_connection_string(
        connection_string, hub=getattr(settings, 'WEBPUBSUB_HUB', 'partyhause')
    )


class NegotiateView(SessionAuthMixin, APIView):
    """GET /api/realtime/negotiate — obtain a Web PubSub client access URL."""

    def get(self, request):
        service = _service()
        if service is None:
            return Response(
                {'configured': False, 'url': None},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        user_id = str(request.user.id)
        # TTL 60 minutes, matching the Express implementation.
        minutes_to_expire = 60

        try:
            # `minutes_to_expire`, not `expires_at`: the 1.4.0 signature the
            # original call was written against does not exist. 1.4.0 is
            # absent from PyPI entirely (CI died on "No matching distribution
            # found", which is why the Django step could not install its own
            # requirements at all), and the newest published version, 1.3.0,
            # takes an integer count of minutes rather than a datetime.
            #
            # The return type changed shape too: 1.3.0 returns a plain JSON
            # dict, so the URL is `token['url']` rather than `token.url`.
            token = service.get_client_access_token(
                user_id=user_id,
                roles=[f'webpubsub.joinLeaveGroup.{user_id}'],
                minutes_to_expire=minutes_to_expire,
            )
            # `url` is the full WebSocket URL including the access token.
            return Response({'configured': True, 'url': token['url']})
        except Exception:
            return Response(
                {'configured': False, 'url': None, 'error': 'Failed to obtain token'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )