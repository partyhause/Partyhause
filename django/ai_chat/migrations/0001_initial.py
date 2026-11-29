"""The `ai_usage` table, in Django's migration graph.

WHY THIS FILE EXISTS
    `ai_chat` is in `INSTALLED_APPS` with a model that maps to
    `db_table = 'ai_usage'`, but this app had no `migrations/` package at all.
    Django therefore reported `(no migrations)` for it and never created the
    table on a database built by `manage.py migrate`.

    That failure mode is invisible to the guard that should catch it:

      * `makemigrations --check --dry-run` answers "No changes detected",
        because an app with no migrations package and no explicit
        `initial_migration` marker is treated as unmigrated rather than as
        missing its history — so the drift is not "detected" as a change.
      * The table existed anyway on every deployment so far, because
        `prisma/migrations/20260913120000_billing_and_onboarding/migration.sql`
        creates it, and production's database has always been Prisma-built
        before Django ran.

    The mismatch only surfaces when Django is the sole source of the schema —
    which is now the normal deploy path, since `docker/entrypoint.sh` runs
    `manage.py migrate_safe` and never touches Prisma. Against such a
    database:

        ProgrammingError: relation "ai_usage" does not exist

    every authenticated request that counts turns against the quota.

WHY SeparateDatabaseAndState
    The table already exists on a Prisma-built database, and its columns match
    this model exactly — `id TEXT`, `user_id TEXT`, `source TEXT`,
    `created_at TIMESTAMP(3)` (see the migration named above). A plain
    `CreateModel` would emit `CREATE TABLE` and fail with
    `relation "ai_usage" already exists` there.

    So the state is declared, and the DDL is conditional: `CREATE TABLE IF NOT
    EXISTS` is a no-op where the table exists and creates it where it does not.
    One migration therefore works on both database shapes, which is the only
    property that makes this safe to deploy to a database built either way.
"""

from django.conf import settings
from django.db import migrations, models

import partyhause.model_utils


class Migration(migrations.Migration):
    initial = True

    # `accounts/0003_alter_user_id`, NOT the swappable dependency.
    #
    # The swappable dependency resolves to whatever the newest `accounts`
    # migration is, which on a Django-built database means this migration can
    # run BEFORE `users.id` has been converted from `uuid` to `text`. It then
    # fails to create its own FK:
    #
    #   ProgrammingError: foreign key constraint "ai_usage_user_id_fkey"
    #   cannot be implemented
    #   DETAIL: Key columns "user_id" and "id" are of incompatible types:
    #   text and uuid.
    #
    # Pinning `0003` — the migration that leaves `users.id` as `text` — makes
    # the two column types agree by construction. `0003` also depends on
    # `event_templates/0007`, so the FKs are already reconciled by the time
    # this runs. The dependency ordering is the point, not an afterthought.
    dependencies = [
        ("accounts", "0003_alter_user_id"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="AiUsage",
                    fields=[
                        (
                            "id",
                            models.CharField(
                                default=partyhause.model_utils.uuid_str,
                                editable=False,
                                max_length=64,
                                primary_key=True,
                                serialize=False,
                            ),
                        ),
                        (
                            "source",
                            models.CharField(max_length=20),
                        ),
                        (
                            "created_at",
                            models.DateTimeField(auto_now_add=True),
                        ),
                        (
                            "user",
                            models.ForeignKey(
                                db_column="user_id",
                                on_delete=models.CASCADE,
                                related_name="ai_usage",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                    ],
                    options={
                        "db_table": "ai_usage",
                    },
                ),
            ],
            database_operations=[
                # IF NOT EXISTS: a no-op on a Prisma-built database, the
                # creation on a Django-built one. The column types are taken
                # verbatim from the Prisma migration above so the two paths
                # converge on the same shape.
                migrations.RunSQL(
                    sql=(
                        "CREATE TABLE IF NOT EXISTS ai_usage ("
                        "  id         TEXT NOT NULL DEFAULT gen_random_uuid(),"
                        "  user_id    TEXT NOT NULL,"
                        "  source     TEXT NOT NULL,"
                        "  created_at TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,"
                        "  CONSTRAINT ai_usage_pkey PRIMARY KEY (id),"
                        "  CONSTRAINT ai_usage_user_id_fkey"
                        "    FOREIGN KEY (user_id) REFERENCES users (id)"
                        "    ON DELETE CASCADE ON UPDATE CASCADE"
                        ")"
                    ),
                    reverse_sql="DROP TABLE IF EXISTS ai_usage",
                ),
                migrations.RunSQL(
                    sql=(
                        "CREATE INDEX IF NOT EXISTS ai_usage_user_id_source_idx "
                        "ON ai_usage (user_id, source)"
                    ),
                    reverse_sql="DROP INDEX IF EXISTS ai_usage_user_id_source_idx",
                ),
                migrations.RunSQL(
                    sql=(
                        "CREATE INDEX IF NOT EXISTS ai_usage_user_id_created_at_idx "
                        "ON ai_usage (user_id, created_at)"
                    ),
                    reverse_sql="DROP INDEX IF EXISTS ai_usage_user_id_created_at_idx",
                ),
            ],
        ),
        # Declare the two indexes in STATE only. The model's Meta.indexes
        # entries describe them, and without a state declaration
        # `makemigrations --check` reports permanent drift:
        #
        #     - Create index ai_usage_user_id_4601c4_idx on field(s) user, source
        #
        # which is exactly the "uncommitted work reaches CI" shape, and it
        # would fail the Django migrations step on every run.
        #
        # The names are Django's generated ones, matching what 0002 creates.
        # The DDL for them is in 0002; this block only records that they exist,
        # so `SeparateDatabaseAndState` here keeps state and database aligned
        # without emitting anything.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddIndex(
                    model_name="aiusage",
                    index=models.Index(
                        fields=["user", "source"],
                        name="ai_usage_user_id_4601c4_idx",
                    ),
                ),
                migrations.AddIndex(
                    model_name="aiusage",
                    index=models.Index(
                        fields=["user", "created_at"],
                        name="ai_usage_user_id_71a7cc_idx",
                    ),
                ),
            ],
        ),
    ]