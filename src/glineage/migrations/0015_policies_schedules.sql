-- M15: policies, schedules and webhook deliveries. Policies and schedules are registry commands that change no
-- projected record. Checks and the scheduler read them from the ledger at a checkpoint, by ID.
CREATE INDEX policy_registration ON ledger_entry ((payload #>> '{data,policyId}'), position)
    WHERE kind = 'register_policy';
CREATE INDEX schedule_registration ON ledger_entry ((payload #>> '{data,scheduleId}'), position)
    WHERE kind IN ('register_schedule', 'close_schedule');

-- A schedule's runs. Like issued reports, they record what the service did, so a projection rebuild keeps them. A run
-- is claimed by inserting its row, and its lease lets another worker take it if the claiming worker stops. An issued
-- run keeps its report's findings, which the next run compares with, so it needn't read that report.
CREATE TABLE schedule_run (
    schedule_id text NOT NULL,
    run_at timestamptz NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    due_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('claimed', 'issued', 'missed', 'failed')),
    recorded_at timestamptz NOT NULL,
    claimed_by text,
    lease_until timestamptz,
    minimum_checkpoint bigint CHECK (minimum_checkpoint >= 0),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    issued_at timestamptz,
    report_id uuid REFERENCES issued_report (id),
    late boolean NOT NULL DEFAULT false,
    delay_seconds double precision,
    result jsonb,
    findings jsonb CHECK (jsonb_typeof(findings) = 'array'),
    error jsonb,
    PRIMARY KEY (schedule_id, run_at),
    CHECK ((status = 'issued') = (report_id IS NOT NULL AND result IS NOT NULL AND findings IS NOT NULL))
);
CREATE INDEX schedule_run_report ON schedule_run (report_id) WHERE report_id IS NOT NULL;
CREATE INDEX schedule_run_unissued ON schedule_run (schedule_id, run_at) WHERE status IN ('missed', 'failed');
CREATE INDEX schedule_run_late ON schedule_run (schedule_id, run_at) WHERE late;

-- A webhook for each target a run's schedule names. A delivery keeps its ID across attempts, records each attempt,
-- and names its target, never its URL or secret, which stay in configuration.
CREATE TABLE webhook_delivery (
    id uuid PRIMARY KEY,
    schedule_id text NOT NULL,
    run_at timestamptz NOT NULL,
    target text NOT NULL,
    body text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending', 'delivered', 'failed', 'gone')),
    created_at timestamptz NOT NULL,
    next_attempt_at timestamptz,
    lease_until timestamptz,
    attempts jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(attempts) = 'array'),
    completed_at timestamptz,
    FOREIGN KEY (schedule_id, run_at) REFERENCES schedule_run (schedule_id, run_at),
    UNIQUE (schedule_id, run_at, target),
    CHECK ((status = 'pending') = (next_attempt_at IS NOT NULL))
);
CREATE INDEX webhook_delivery_due ON webhook_delivery (next_attempt_at) WHERE status = 'pending';
CREATE INDEX webhook_delivery_created ON webhook_delivery (created_at, id);
