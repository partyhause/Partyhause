from django.urls import path

from .views import PartyboardMcpView, TimelineMcpView

urlpatterns = [
    path('partyboard/', PartyboardMcpView.as_view(), name='partyboard_mcp'),
    path('timeline/', TimelineMcpView.as_view(), name='timeline_mcp'),
]
