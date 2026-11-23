ALTER TABLE receipt ADD COLUMN revision_id text;

CREATE TABLE agreement_revision_state (
    agreement_id text NOT NULL,
    revision_id text NOT NULL,
    position bigint NOT NULL REFERENCES receipt (position),
    data jsonb NOT NULL,
    PRIMARY KEY (agreement_id, revision_id, position)
);

CREATE TABLE contract_supersession (
    contract_key text PRIMARY KEY,
    position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    data jsonb NOT NULL
);

CREATE TABLE issued_report (
    id uuid PRIMARY KEY,
    series_key text NOT NULL,
    checkpoint bigint NOT NULL,
    issued_at timestamptz NOT NULL,
    issued_by text NOT NULL,
    data jsonb NOT NULL,
    UNIQUE (series_key, checkpoint)
);

CREATE TABLE finding_revision (
    id uuid PRIMARY KEY,
    report_id uuid NOT NULL REFERENCES issued_report (id),
    finding_key text NOT NULL,
    status text NOT NULL CHECK (status IN ('issued', 'withdrawn')),
    supersedes_id uuid REFERENCES finding_revision (id),
    fingerprint text NOT NULL,
    data jsonb NOT NULL,
    UNIQUE (report_id, finding_key)
);

CREATE TABLE report_finding (
    report_id uuid NOT NULL REFERENCES issued_report (id),
    finding_key text NOT NULL,
    finding_id uuid NOT NULL REFERENCES finding_revision (id),
    PRIMARY KEY (report_id, finding_key)
);
