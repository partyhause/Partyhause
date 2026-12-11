from django.urls import path

from .views import PartyboardMcpView

urlpatterns = [
    path('partyboard/', PartyboardMcpView.as_view(), name='partyboard_mcp'),
]
