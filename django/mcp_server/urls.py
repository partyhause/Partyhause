from django.urls import path

from .approvals import ActionApprovalView
from .views import PartyboardMcpView, TimelineMcpView

urlpatterns = [
    path('partyboard/', PartyboardMcpView.as_view(), name='partyboard_mcp'),
    path('timeline/', TimelineMcpView.as_view(), name='timeline_mcp'),
    path('approvals/', ActionApprovalView.as_view(), name='agent_action_approval'),
]
