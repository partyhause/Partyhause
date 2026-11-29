"""Convert `templates.author_id` from a bare uuid column to the text FK the
model now declares.

WHY THIS EXISTS AS ITS OWN MIGRATION
    0005 alters `eventtemplate.author` in state, but it emits no DDL, because
    the DB column it targets was never a foreign key: 0002 created
    `templates.author_id` as a plain `models.UUIDField(blank=True, null=True)`
    inside its `CreateModel`, while it declared `template_usage.template` and
    `template_usage.user` as real `ForeignKey`s. So the two FKs were created by
    different mechanisms, and only the ones 0002 created as FKs exist in the
    database.

    That leaves a state-vs-database divergence `makemigrations` cannot see —
    running it against a database in this state answers "No changes detected",
    because the migration state is self-consistent. Only the column types
    disagree:

        templates.author_id        uuid      (column has no FK constraint)
        users.id                   text      (converted by accounts/0002, 0003)

    Left alone, any query that joins a template to its author, or any future
    migration that tries to attach the constraint, fails with the same
    ProgrammingError that took login down:

        foreign key constraint ... cannot be implemented
        DETAIL: Key columns "user_id" and "id" are of incompatible types:
        uuid and text.

WHAT IT DOES, AND WHY IN THIS ORDER
    RunSQL for the column type, then AlterField so Django rebuilds the
    constraint from the model definition. The AlterField is what creates the
    FK; the RunSQL is what makes the types comparable first.

    Idempotent by construction: the `ALTER COLUMN TYPE` uses `USING author_id::text`,
    which is a no-op for a text column, and AlterField only recreates the
    constraint when the model definition and the database disagree. So this
    migration is safe to re-run against a database that already has the FK.

    Reversible: the down migration restores the uuid column and drops the
    constraint. It is lossy in the narrow sense that a text value which is not
    a valid uuid cast back fails — which is correct, because going backwards
    from text ids to uuid ids was never valid.
"""

from django.conf import settings
from django.db import connection, migrations, models
import django.db.models.deletion


def _column_type(table: str, column: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT data_type
              FROM information_schema.columns
             WHERE table_name = %s AND column_name = %s
            """,
            [table, column],
        )
        row = cursor.fetchone()
    return row[0] if row else ""


def convert_author_id_to_text(apps, schema_editor):
    """`author_id` to text, only when it is still a uuid column."""
    if _column_type("templates", "author_id") != "uuid":
        return

    # `USING author_id::text` is what makes the cast legal; without it Postgres
    # refuses to convert uuid to text implicitly in an ALTER.
    schema_editor.execute(
        "ALTER TABLE templates ALTER COLUMN author_id TYPE text USING author_id::text"
    )
    # Create the FK constraint that 0002 never created, because it declared
    # `author_id` as a bare UUIDField rather than a ForeignKey.
    #
    # `AlterField` cannot do this: it diffs the model definition against the
    # migration STATE, and 0004 already declared `author` in state, so from
    # Django's point of view nothing differs. The database genuinely lacks the
    # constraint, which is a divergence the state machine cannot see — the same
    # reason `makemigrations` answers "No changes detected" here.
    #
    # NOT VALID first: existing rows may reference authors in other tables, and
    # VALIDATE afterwards covers them. Dropping and recreating rather than
    # `ADD CONSTRAINT IF NOT EXISTS`-style checks keeps this idempotent even if
    # a partial earlier run left the constraint present.
    schema_editor.execute("ALTER TABLE templates DROP CONSTRAINT IF EXISTS templates_author_id_fkey")
    schema_editor.execute(
        "ALTER TABLE templates ADD CONSTRAINT templates_author_id_fkey "
        "FOREIGN KEY (author_id) REFERENCES users (id) ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED"
    )
    schema_editor.execute("ALTER TABLE templates VALIDATE CONSTRAINT templates_author_id_fkey")


def revert_author_id_to_uuid(apps, schema_editor):
    """Restore the original bare uuid column, dropping the FK first."""
    if _column_type("templates", "author_id") != "text":
        return

    schema_editor.execute("ALTER TABLE templates DROP CONSTRAINT IF EXISTS templates_author_id_fkey")
    schema_editor.execute(
        "ALTER TABLE templates ALTER COLUMN author_id TYPE uuid USING author_id::uuid"
    )


class Migration(migrations.Migration):
    # SUPERSEDED BY 0007 — THIS MIGRATION IS NOW A NO-OP.
    #
    # It used to convert `templates.author_id` and create the FK. That was the
    # wrong shape for a fix: converting one column at a time is what produced
    # production's half-converted state in the first place, and it cannot be
    # ordered safely because the correct order depends on the database:
    #
    #   * Prisma-built DB: users.id, author_id, user_id all `text` already
    #   * Django-built DB: users.id `uuid`, FKs `uuid` — FK must convert AFTER
    #   * production:        users.id `text`, FKs `uuid` — FK must convert BEFORE
    #
    # No single ordering satisfies all three. `event_templates/0007` reconciles
    # all of them in ONE transaction instead, which is order-independent.
    #
    # Left as a no-op rather than deleted, because a database that already ran
    # the old version of this migration has it recorded in `django_migrations`
    # and a delete would leave an orphaned row.
    dependencies = [
        ("event_templates", "0005_alter_eventtemplate_id_alter_templateusage_event_id_and_more"),
        ("accounts", "0001_initial"),
    ]

    operations = [
    ]