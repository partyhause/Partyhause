from django.urls import path

from . import views
from .agent_turns import AgentTurnSettleView, AgentTurnView

urlpatterns = [
    path('chat/', views.ChatView.as_view(), name='chat'),
    path('board-action/', views.BoardActionView.as_view(), name='board_action'),
    path('agent/turns/', AgentTurnView.as_view(), name='agent_turn_claim'),
    path('agent/turns/<uuid:turn_id>/', AgentTurnSettleView.as_view(), name='agent_turn_settle'),
]