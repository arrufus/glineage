-- Committed ingest counters, maintained under the ledger head lock.
ALTER TABLE ledger_head ADD COLUMN accepted_events bigint NOT NULL DEFAULT 0 CHECK (accepted_events >= 0);
ALTER TABLE ledger_head ADD COLUMN rejected_submissions bigint NOT NULL DEFAULT 0 CHECK (rejected_submissions >= 0);
UPDATE ledger_head SET
    accepted_events = (SELECT count(*) FROM ledger_entry WHERE kind = 'run_event'),
    rejected_submissions = (SELECT count(*) FROM ledger_entry WHERE kind = 'diagnostic');

-- Operators end or amend a monitoring scope's effective period by appending a new end.
CREATE TABLE coverage_scope_end (
    scope_id text NOT NULL REFERENCES coverage_scope (scope_id),
    position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    effective_to text NOT NULL,
    PRIMARY KEY (scope_id, position)
);

-- Checkpoint, gap and repair evidence per scope, without scanning heartbeats.
CREATE INDEX coverage_evidence_scope ON ledger_entry ((payload ->> 'scopeId'), position)
    WHERE kind = 'coverage_command' AND payload ->> 'kind' <> 'heartbeat';

-- Transit passages each run touches, so a batch re-derives only the runs it can affect.
CREATE TABLE projection_transit_leg (
    run_key text NOT NULL REFERENCES run_identity (run_key),
    passage_key text NOT NULL,
    role text NOT NULL CHECK (role IN ('in', 'out')),
    bridge boolean NOT NULL,
    first_second bigint NOT NULL,
    first_fraction text COLLATE "C" NOT NULL,
    last_second bigint NOT NULL,
    last_fraction text COLLATE "C" NOT NULL,
    delivery_keys text[] NOT NULL,
    PRIMARY KEY (run_key, passage_key, role)
);

CREATE INDEX transit_leg_passage ON projection_transit_leg (passage_key, role, last_second, last_fraction);
CREATE INDEX transit_leg_delivery ON projection_transit_leg USING gin (delivery_keys);

-- Qualifying liveness signals per monitoring scope, read by receipt time.
CREATE TABLE projection_scope_signal (
    scope_id text NOT NULL REFERENCES coverage_scope (scope_id),
    position bigint NOT NULL REFERENCES receipt (position),
    heartbeat boolean NOT NULL,
    received_second bigint NOT NULL,
    received_fraction text COLLATE "C" NOT NULL,
    signal_second bigint NOT NULL,
    signal_fraction text COLLATE "C" NOT NULL,
    receipt_id uuid NOT NULL,
    PRIMARY KEY (scope_id, position)
);

CREATE INDEX scope_signal_latest ON projection_scope_signal (scope_id, received_second DESC, received_fraction DESC);

-- The latest confirmed observation on an edge before a report window.
CREATE INDEX graph_observation_edge_time ON graph_observation (edge_key, event_second DESC, event_fraction DESC)
    WHERE strength = 'confirmed';

-- Populate the new projections from the committed prefix.
UPDATE projection_checkpoint SET generation = 0;
