"""Allow the agent-turn lifecycle in ai_usage.source.

Prisma's billing migration constrained source to ('llm', 'heuristic'). Agent
claim/settlement adds 'agent_pending' and 'failed'; without widening that
constraint, every live claim fails with ai_usage_source_check before the LLM
starts. DROP IF EXISTS also covers Django-built databases where the Prisma
constraint was never created.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('ai_chat', '0001_initial')]

    operations = [
        migrations.RunSQL(
            sql=(
                "ALTER TABLE ai_usage DROP CONSTRAINT IF EXISTS ai_usage_source_check; "
                "ALTER TABLE ai_usage ADD CONSTRAINT ai_usage_source_check "
                "CHECK (source IN ('llm', 'heuristic', 'agent_pending', 'failed'));"
            ),
            reverse_sql=(
                "ALTER TABLE ai_usage DROP CONSTRAINT IF EXISTS ai_usage_source_check; "
                "ALTER TABLE ai_usage ADD CONSTRAINT ai_usage_source_check "
                "CHECK (source IN ('llm', 'heuristic'));"
            ),
        ),
    ]
