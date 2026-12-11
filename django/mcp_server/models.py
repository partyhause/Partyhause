from django.conf import settings
from django.db import models

from partyhause.model_utils import uuid_str


class AgentActionApproval(models.Model):
    """One user's approval of one exact agent write.

    The SHA-256 binds the approval to canonical tool arguments. An approval is
    valid for ten minutes and one successful execution; it is not a general
    permission for the agent to repeat or reshape the action.
    """

    id = models.CharField(primary_key=True, default=uuid_str, editable=False, max_length=64)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='agent_action_approvals',
        db_column='user_id',
    )
    tool_name = models.CharField(max_length=100)
    arguments = models.JSONField(default=dict)
    arguments_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        db_table = 'agent_action_approvals'
        indexes = [
            models.Index(fields=['user', 'tool_name']),
            models.Index(fields=['expires_at']),
        ]
