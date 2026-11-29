'use strict';

const { createHash, randomUUID } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { Client } = require('pg');

const REPOSITORY_ROOT = path.resolve(__dirname, '..');

const MIGRATIONS = [
  {
    name: '20260905000000_baseline',
    checksum: '9bbb71e20b93512bde022f508fed6d9a3fdb34aee405f882f698e14109404603',
    baseline: true,
  },
  {
    name: '20260905000100_database_functions',
    checksum: '9e604d2f354eff1aec0d7a7971e4e2e186edabba045c984f3295f4887481ebdb',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260905000100_database_functions/migration.sql'),
  },
  {
    name: '20260905000200_core_integrity_constraints',
    checksum: '7c9c5ca270b6bf922bc9d2ddcea51644201b837d216efb12bfe98cfd65bc532e',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260905000200_core_integrity_constraints/migration.sql'),
  },
  {
    name: '20260906000000_ios_mvp_domain',
    checksum: '2762cd762beae573b13c9a562ba708e14a50d248955380fc3828270e68556157',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260906000000_ios_mvp_domain/migration.sql'),
  },
  {
    name: '20260909000000_partyboard_vote_tables',
    checksum: 'b1e71b949cabfb1b03de6c0b1196d3a89e11a10d6159ae2e73e682a6fde6e6a1',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260909000000_partyboard_vote_tables/migration.sql'),
  },
  {
    name: '20260913000000_username_identity',
    checksum: '67f92679976febb3e394d00ede759a571f299c18eb4f683504de5a5976c6a4d9',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260913000000_username_identity/migration.sql'),
  },
  {
    name: '20260913120000_billing_and_onboarding',
    checksum: '444dee33c1fe9df966fe3ce69bdc41a5022ab65326a2d6eb8e03eb0189fbc52b',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260913120000_billing_and_onboarding/migration.sql'),
  },
  {
    name: '20260915000000_rsvp_requires_account',
    checksum: 'b90501844f56a3c5bcd14f78889d503fcccf07d8143118941bcc0564bcf64b01',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260915000000_rsvp_requires_account/migration.sql'),
  },
  {
    name: '20260921000000_add_stripe_customer_id_to_user',
    checksum: '13f76b0b1cb3ae83aa328c6925ca4dba359ad77afbdab8435630dc9785645895',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260921000000_add_stripe_customer_id_to_user/migration.sql'),
  },
  {
    name: '20260922000000_subscription_plan_values',
    checksum: '1b718def5af89c98bff19240eaa0079b9231276e2ba86cadad45704b0d5455d4',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20260922000000_subscription_plan_values/migration.sql'),
  },
  {
    name: '20261014000000_rls_user_scoping',
    checksum: '2c3e5edb151f28f83ee57a139a9bead111895f77773e8f3dcfc451c79212d717',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20261014000000_rls_user_scoping/migration.sql'),
  },
  {
    name: '20261022000000_onboarding_interests',
    checksum: 'a5a49e3ab346d4879267c136de3641840a20fa70f2f3eafee31f0d5643652432',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20261022000000_onboarding_interests/migration.sql'),
  },
  {
    name: '20261112000000_partyboard_operations_room',
    checksum: '5386b64d541e94b3e50d8eab5254e8d5fa760c63b61a1d3fc800b603921a9f0e',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20261112000000_partyboard_operations_room/migration.sql'),
  },
  {
    name: '20261126000000_django_auth_columns',
    checksum: 'c5d0ec96e7a9b82d82e5506cdce658f94e2425693493a0db935684c079ef9414',
    file: path.join(REPOSITORY_ROOT, 'prisma/migrations/20261126000000_django_auth_columns/migration.sql'),
  },
];

// The checksums above are a guard, not bookkeeping: executableSql refuses to
// run a migration whose file has changed since this plan was written, because
// enrolling a production database against SQL nobody reviewed is the failure
// this script exists to prevent.
//
// That means editing any migration.sql requires updating its checksum here, and
// adding a migration requires adding an entry. `npm run test:migrations` will
// not catch an omission: it replays from an empty database and never consults
// this list. Verify with:
//
//   for m in prisma/migrations/2026*/; do
//     printf '%s %s\n' "$(basename "$m")" "$(shasum -a 256 "$m/migration.sql" | cut -d' ' -f1)"
//   done
const MIGRATION_DIRECTORY = path.join(REPOSITORY_ROOT, 'prisma/migrations');
const onDisk = fs
  .readdirSync(MIGRATION_DIRECTORY, { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name)
  .sort();
const planned = MIGRATIONS.map((migration) => migration.name).sort();
if (onDisk.length !== planned.length || onDisk.some((name, i) => name !== planned[i])) {
  throw new Error(
    'enroll-production-migrations is out of date with prisma/migrations.\n'
    + `  on disk: ${onDisk.join(', ')}\n`
    + `  planned: ${planned.join(', ')}`,
  );
}

const CREATE_HISTORY = `
  CREATE TABLE IF NOT EXISTS public._prisma_migrations (
    id VARCHAR(36) PRIMARY KEY,
    checksum VARCHAR(64) NOT NULL,
    finished_at TIMESTAMPTZ,
    migration_name VARCHAR(255) NOT NULL,
    logs TEXT,
    rolled_back_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    applied_steps_count INTEGER NOT NULL DEFAULT 0
  )
`;

const PREFLIGHT = `
  SELECT
    (SELECT count(*) FROM guests WHERE length(btrim(email)) = 0) AS blank_email,
    (SELECT count(*) FROM (
      SELECT event_id, lower(btrim(email))
      FROM guests
      GROUP BY event_id, lower(btrim(email))
      HAVING count(*) > 1
    ) duplicates) AS duplicate_email,
    (SELECT count(*) FROM (
      SELECT event_id FROM guests GROUP BY event_id HAVING count(*) > 50
    ) oversized) AS over_50,
    (SELECT count(*) FROM events
      WHERE max_guests IS NOT NULL AND (max_guests < 1 OR max_guests > 50)) AS bad_capacity,
    (SELECT count(*) FROM guests
      WHERE (checked_in OR is_checked_in)
        AND rsvp_status NOT IN ('accepted', 'confirmed')) AS bad_checkin,
    (SELECT count(*) FROM events WHERE end_date < start_date) AS bad_event_window,
    (SELECT count(*) FROM events
      WHERE event_type NOT IN ('single_day', 'multi_day')) AS bad_event_type,
    (SELECT count(*) FROM events
      WHERE privacy NOT IN ('public', 'private', 'unlisted')) AS bad_event_privacy,
    (SELECT count(*) FROM events
      WHERE status NOT IN ('draft', 'published', 'active', 'completed', 'cancelled', 'archived')) AS bad_event_status,
    (SELECT count(*) FROM guests
      WHERE email_status NOT IN ('not_sent', 'sent', 'delivered', 'opened', 'clicked', 'bounced', 'failed')) AS bad_email_status,
    (SELECT count(*) FROM guests
      WHERE rsvp_status NOT IN ('pending', 'accepted', 'confirmed', 'declined', 'maybe')) AS bad_rsvp_status,
    (SELECT count(*) FROM guests
      WHERE role NOT IN ('host', 'co-host', 'guest', 'vendor', 'volunteer')) AS bad_guest_role,
    (SELECT count(*) FROM guests WHERE plus_ones < 0) AS bad_plus_ones,
    (SELECT count(*) FROM user_profiles
      WHERE char_length(username) < 3
        OR username !~ '^[a-zA-Z0-9_]+$') AS bad_username,
    (SELECT count(*) FROM (
      SELECT left(username, 30)
      FROM user_profiles
      GROUP BY left(username, 30)
      HAVING count(*) > 1 AND bool_or(char_length(username) > 30)
    ) collisions) AS username_truncation_collision,
    -- 20260913000000_username_identity puts a unique index on lower(username).
    -- This script runs that migration after enrolling the baseline, so the
    -- precondition belongs here too, not only in
    -- production-migration-preflight.cjs. The migration re-checks and aborts
    -- with the same count; this is the cheaper, earlier read.
    (SELECT count(*) FROM (
      SELECT lower(username)
      FROM user_profiles
      GROUP BY lower(username)
      HAVING count(*) > 1
    ) case_collisions) AS username_case_collision,
    (SELECT count(*) FROM event_invite_tokens
      WHERE max_uses IS NOT NULL AND max_uses <= 0) AS bad_invite_max_uses,
    (SELECT count(*) FROM event_invite_tokens
      WHERE current_uses < 0
        OR current_uses > COALESCE(max_uses, current_uses)) AS bad_invite_current_uses
`;

function connectionConfig() {
  return {
    host: process.env.POSTGRES_HOST,
    port: Number(process.env.POSTGRES_PORT || 5432),
    user: process.env.POSTGRES_USER,
    password: process.env.POSTGRES_PASSWORD,
    database: process.env.POSTGRES_DB,
    ssl: process.env.POSTGRES_SSL_MODE === 'disable' ? false : { rejectUnauthorized: false },
  };
}

function migrationSql(file) {
  return fs.readFileSync(file, 'utf8');
}

function executableSql(migration) {
  const sql = migrationSql(migration.file);
  const checksum = createHash('sha256').update(sql).digest('hex');
  if (checksum !== migration.checksum) {
    throw new Error(`Migration checksum mismatch: ${migration.name}`);
  }
  return sql.trim().replace(/^BEGIN;\s*/i, '').replace(/\s*COMMIT;\s*$/i, '');
}

async function recordMigration(client, migration) {
  await client.query(
    `INSERT INTO public._prisma_migrations (
       id, checksum, finished_at, migration_name, logs, rolled_back_at,
       started_at, applied_steps_count
     ) VALUES ($1, $2, now(), $3, NULL, NULL, now(), 1)`,
    [randomUUID(), migration.checksum, migration.name],
  );
}

async function applyMigration(client, migration) {
  if (migration.baseline) {
    await client.query('BEGIN');
    try {
      await recordMigration(client, migration);
      await client.query('COMMIT');
    } catch (error) {
      await client.query('ROLLBACK');
      throw error;
    }
    return;
  }

  const sql = executableSql(migration);
  await client.query('BEGIN');
  try {
    await client.query(sql);
    await recordMigration(client, migration);
    await client.query('COMMIT');
  } catch (error) {
    await client.query('ROLLBACK');
    throw error;
  }
}

async function assertPreflight(client) {
  const result = await client.query(PREFLIGHT);
  const unsafe = Object.entries(result.rows[0]).filter(([, count]) => Number(count) !== 0);
  if (unsafe.length > 0) {
    throw new Error(`Production preflight failed: ${unsafe.map(([name]) => name).join(', ')}`);
  }
}

async function readHistory(client) {
  await client.query(CREATE_HISTORY);
  const result = await client.query(
    `SELECT migration_name, checksum, finished_at, rolled_back_at
     FROM public._prisma_migrations
     ORDER BY started_at`,
  );
  if (result.rows.length > MIGRATIONS.length) {
    throw new Error('Migration history contains more entries than expected');
  }
  result.rows.forEach((row, index) => {
    const expected = MIGRATIONS[index];
    if (row.migration_name !== expected.name || row.checksum !== expected.checksum) {
      throw new Error(`Unexpected migration history entry: ${row.migration_name}`);
    }
    if (!row.finished_at || row.rolled_back_at) {
      throw new Error(`Incomplete migration history entry: ${row.migration_name}`);
    }
  });
  return result.rows;
}

async function applyPendingMigrations(client, history) {
  for (let index = history.length; index < MIGRATIONS.length; index += 1) {
    const migration = MIGRATIONS[index];
    await applyMigration(client, migration);
    console.log(`APPLIED ${migration.name}`);
  }
}

async function printHistory(client) {
  const result = await client.query(
    `SELECT migration_name, checksum, finished_at IS NOT NULL AS finished
     FROM public._prisma_migrations
     ORDER BY migration_name`,
  );
  console.log(JSON.stringify(result.rows));
}

async function main() {
  const client = new Client(connectionConfig());
  await client.connect();
  try {
    await client.query("SET lock_timeout = '10s'");
    await client.query("SET statement_timeout = '5min'");
    await assertPreflight(client);
    const history = await readHistory(client);
    await applyPendingMigrations(client, history);
    await printHistory(client);
  } finally {
    await client.end();
  }
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
