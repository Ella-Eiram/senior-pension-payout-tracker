-- Pensyon: Senior Citizen Pension Payout Tracker (SQLite schema)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS barangays (
    code          TEXT PRIMARY KEY,              -- PSGC 9-digit code
    name          TEXT NOT NULL,
    municipality  TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'psgc'   -- live | cache | fallback
);

CREATE TABLE IF NOT EXISTS beneficiaries (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    osca_id            TEXT NOT NULL UNIQUE,
    last_name          TEXT NOT NULL,
    first_name         TEXT NOT NULL,
    middle_name        TEXT NOT NULL DEFAULT '',
    sex                TEXT NOT NULL CHECK (sex IN ('M', 'F')),
    birthdate          TEXT NOT NULL,            -- ISO date
    barangay_code      TEXT NOT NULL REFERENCES barangays(code),
    address            TEXT NOT NULL DEFAULT '',
    contact_no         TEXT NOT NULL DEFAULT '',
    monthly_income     REAL NOT NULL DEFAULT 0,
    has_other_pension  INTEGER NOT NULL DEFAULT 0,
    payout_method      TEXT NOT NULL DEFAULT 'cash'
                       CHECK (payout_method IN ('cash', 'ewallet', 'bank')),
    payout_provider    TEXT NOT NULL DEFAULT '',   -- GCash, Maya, LANDBANK ...
    payout_account     TEXT NOT NULL DEFAULT '',   -- wallet number or bank account
    status             TEXT NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('eligible', 'ineligible', 'pending', 'inactive')),
    status_reason      TEXT NOT NULL DEFAULT '',
    registered_at      TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_beneficiaries_barangay ON beneficiaries(barangay_code);

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    full_name       TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('staff', 'official', 'beneficiary')),
    barangay_code   TEXT REFERENCES barangays(code),
    beneficiary_id  INTEGER REFERENCES beneficiaries(id) ON DELETE SET NULL,
    email           TEXT NOT NULL DEFAULT '',
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS payout_schedules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    barangay_code  TEXT NOT NULL REFERENCES barangays(code),
    period         TEXT NOT NULL,                -- e.g. 2026-Q4
    payout_date    TEXT NOT NULL,
    original_date  TEXT NOT NULL,
    moved_reason   TEXT NOT NULL DEFAULT '',
    venue          TEXT NOT NULL,
    amount         INTEGER NOT NULL,
    status         TEXT NOT NULL DEFAULT 'scheduled'
                   CHECK (status IN ('scheduled', 'open', 'closed')),
    created_at     TEXT NOT NULL,
    UNIQUE (barangay_code, period)
);

CREATE TABLE IF NOT EXISTS claims (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    beneficiary_id       INTEGER NOT NULL REFERENCES beneficiaries(id),
    schedule_id          INTEGER NOT NULL REFERENCES payout_schedules(id),
    period               TEXT NOT NULL,
    amount               INTEGER NOT NULL,
    claimed_at           TEXT NOT NULL,
    claimant_type        TEXT NOT NULL CHECK (claimant_type IN ('self', 'representative')),
    method               TEXT NOT NULL DEFAULT 'cash' CHECK (method IN ('cash', 'ewallet', 'bank')),
    reference_no         TEXT NOT NULL DEFAULT '',
    representative_name  TEXT NOT NULL DEFAULT '',
    released_by          INTEGER REFERENCES users(id) ON DELETE SET NULL,
    remarks              TEXT NOT NULL DEFAULT '',
    -- the database itself refuses a second claim for the same period
    UNIQUE (beneficiary_id, period)
);
CREATE INDEX IF NOT EXISTS idx_claims_schedule ON claims(schedule_id);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source        TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',  -- running | done | failed
    records_in    INTEGER NOT NULL DEFAULT 0,
    records_out   INTEGER NOT NULL DEFAULT 0,
    rejected      INTEGER NOT NULL DEFAULT 0,
    triggered_by  TEXT NOT NULL DEFAULT 'cli'
);

CREATE TABLE IF NOT EXISTS pipeline_stage_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    stage_order  INTEGER NOT NULL,
    stage_name   TEXT NOT NULL,
    status       TEXT NOT NULL,                  -- done | failed | skipped
    records_in   INTEGER NOT NULL DEFAULT 0,
    records_out  INTEGER NOT NULL DEFAULT 0,
    errors       INTEGER NOT NULL DEFAULT 0,
    duration_ms  REAL NOT NULL DEFAULT 0,
    message      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS pipeline_rejects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    stage       TEXT NOT NULL,
    row_number  INTEGER NOT NULL,
    osca_id     TEXT NOT NULL DEFAULT '',
    reason      TEXT NOT NULL
);

-- In-app messages. Each senior or barangay official has one conversation
-- (thread) with the MSWDO office; any staff member can read and reply.
CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    body            TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    created_at      TEXT NOT NULL,
    read_by_staff   INTEGER NOT NULL DEFAULT 0,
    read_by_user    INTEGER NOT NULL DEFAULT 0,
    emailed         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_user_id, created_at);
