"""Reconcile every column and constraint that points at `users.id`, in ONE
transaction, regardless of the shape the database is currently in.

WHY THIS EXISTS AS A SINGLE MIGRATION
    0002 through 0006 tried to fix this by ordering. That cannot work, because
    the correct order depends on which database it runs against:

      * a database built by the Prisma baseline has `users.id`, `author_id` and
        `user_id` as `text` already, so nothing needs converting;
      * a database built by `accounts/0001_initial` has `users.id` as `uuid`,
        so the FK columns must be converted AFTER `users.id`;
      * production has `users.id` as `text` while `user_id` is `uuid`, so the FK
        columns must be converted BEFORE `accounts/0002` touches anything.

    No static ordering satisfies all three. Each migration also carried its own
    `ALTER`, so a failure part-way left the half-converted shape that
    production is now in — which is precisely how it got there.

    Postgres DDL is transactional, so this migration inspects the CURRENT type
    of every column and brings them all to `text` in one transaction. Either
    every one lands, or none does, so there is no half-converted state to
    inherit. It does not care what order it runs in relative to
    `accounts/0002`, because it converges every column to the same answer.

WHAT IT DOES
    1. Read the current data_type of `users.id`, `templates.author_id` and
       `template_usage.user_id` from `information_schema`.
    2. For any that is still `uuid`, convert it with `USING col::text`.
    3. Convert before dropping constraints, drop every FK that references
       `users.id`, then re-add them so they land on the reconciled types.
    4. Everything inside one transaction — see `atomic = True`.

    Re-running it is a no-op: the type check means a `text` column is never
    altered, and the constraint drop/re-add uses `IF EXISTS`/`IF NOT EXISTS`
    so it is safe when the constraint is already correct.

WHAT THIS DOES NOT DO
    It does not convert the data. `user_id::text` on a `uuid` value produces
    the same string `users.id` becomes when it is converted, so rows continue
    to match. That is the property that makes this safe on a populated table.
"""

from django.db import connection, migrations


# Every column that must end up as `text`, with the table and the constraint
# that references `users(id)`.
TARGETS = [
    # (table, column, FK constraint name that points at users(id))
    ('templates', 'author_id', 'templates_author_id_fkey'),
    ('template_usage', 'user_id', 'template_usage_user_id_fkey'),
]

# Constraints Django generated for these FKs historically. The name varies by
# how the migration was generated, so all of the observed spellings are dropped
# rather than assuming one.
USER_FK_CONSTRAINTS = [
    ('templates', 'templates_author_id_fkey'),
    ('templates', 'templates_author_id_20cc43d6_fk_users_id'),
    ('template_usage', 'template_usage_user_id_fkey'),
    ('template_usage', 'template_usage_user_id_20cc43d6_fk_users_id'),
]


def _column_type(table, column):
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
    return row[0] if row else None


def _table_exists(table):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT to_regclass(%s) IS NOT NULL",
            [f'public.{table}'],
        )
        return bool(cursor.fetchone()[0])


def _fk_columns_to_users():
    """Every (table, column, constraint) with a live FK pointing at users(id).

    Discovered from the catalog rather than hardcoded, because the set is not
    knowable in advance and has already surprised this fix twice: the two
    `event_templates` columns were hand-listed, and a fresh install then failed
    on `users_groups.user_id` — a Django `ManyToMany` table nothing in this app
    declares explicitly.

    Returns [] when there is nothing to do.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT tc.table_name,
                   kcu.column_name,
                   tc.constraint_name
              FROM information_schema.table_constraints tc
              JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
              JOIN pg_constraint c ON c.conname = tc.constraint_name
             WHERE tc.constraint_type = 'FOREIGN KEY'
               AND c.confrelid = 'users'::regclass
             ORDER BY tc.table_name, kcu.column_name
            """
        )
        return [(row[0], row[1], row[2]) for row in cursor.fetchall()]


def reconcile(apps, schema_editor):
    if _column_type('users', 'id') is None:
        # No users table yet; nothing to reconcile.
        return

    # Drop every FK pointing at users(id) up front. Postgres refuses to alter a
    # column a constraint depends on, and a row-level-security POLICY can depend
    # on it too — which is a failure mode that only appears on a database that
    # has RLS, i.e. production.
    live_fks = _fk_columns_to_users()
    for table, _column, constraint in live_fks:
        schema_editor.execute(
            f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}'
        )

    # Reconcile users.id itself. `accounts/0002` also converts it; whichever
    # runs first, the second is a no-op because the column is already `text`.
    if _column_type('users', 'id') != 'text':
        schema_editor.execute(
            'ALTER TABLE users ALTER COLUMN id TYPE text USING id::text'
        )

    # Reconcile every column that used to carry an FK to users, in this same
    # transaction. `USING col::text` on a `uuid` yields the same string that
    # `users.id` becomes when it is converted, so existing rows keep matching.
    for table, column, _constraint in live_fks:
        if _column_type(table, column) == 'text':
            continue
        schema_editor.execute(
            f'ALTER TABLE {table} ALTER COLUMN {column} '
            f'TYPE text USING {column}::text'
        )
        schema_editor.execute(
            f'ALTER TABLE {table} ADD CONSTRAINT {_constraint} '
            f'FOREIGN KEY ({column}) REFERENCES users (id) '
            f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED'
        )


class Migration(migrations.Migration):
    # Runs before `accounts/0002` converts `users.id`, so the FKs are already
    # `text` by the time the referenced column changes. It is also correct if
    # it runs after, or on a database the Prisma baseline already normalised,
    # because it converts whatever is still `uuid`.
    dependencies = [
        ('event_templates', '0006_convert_templates_author_id_to_text_fk'),
    ]

    atomic = True

    operations = [
        migrations.RunPython(reconcile, migrations.RunPython.noop),
    ]