CREATE TABLE receipt (
    id uuid PRIMARY KEY,
    position bigint NOT NULL UNIQUE REFERENCES ledger_entry (position),
    subject text NOT NULL,
    source_id text,
    status_code smallint NOT NULL,
    code text,
    message text,
    error_path text,
    resource_id text
);

CREATE TABLE raw_submission (
    receipt_id uuid PRIMARY KEY REFERENCES receipt (id),
    body bytea NOT NULL
);

CREATE TABLE registry_command (
    command_id text PRIMARY KEY,
    position bigint NOT NULL UNIQUE REFERENCES receipt (position)
);

CREATE TABLE registry_endpoint (
    endpoint_id text PRIMARY KEY,
    data jsonb NOT NULL
);

CREATE TABLE registry_source (
    source_id text PRIMARY KEY,
    data jsonb NOT NULL
);

CREATE TABLE registry_mapping (
    rule_key text NOT NULL,
    entity_kind text NOT NULL,
    namespace text NOT NULL,
    name text NOT NULL,
    endpoint_id text NOT NULL REFERENCES registry_endpoint (endpoint_id),
    position bigint NOT NULL REFERENCES receipt (position),
    PRIMARY KEY (rule_key, position)
);

CREATE TABLE run_identity (
    run_key text PRIMARY KEY,
    mapping_checkpoint bigint NOT NULL,
    source_environment text NOT NULL,
    job_endpoint jsonb NOT NULL
);

CREATE TABLE dataset_identity (
    run_key text NOT NULL REFERENCES run_identity (run_key),
    dataset_key text NOT NULL,
    endpoint jsonb NOT NULL,
    PRIMARY KEY (run_key, dataset_key)
);

CREATE TABLE accepted_event (
    event_key text PRIMARY KEY,
    run_key text NOT NULL REFERENCES run_identity (run_key),
    event_type text NOT NULL,
    event_second bigint NOT NULL,
    event_fraction text COLLATE "C" NOT NULL,
    position bigint NOT NULL UNIQUE REFERENCES receipt (position)
);

CREATE INDEX accepted_event_run_position ON accepted_event (run_key, position);

CREATE TABLE projection_checkpoint (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    position bigint NOT NULL CHECK (position >= 0)
);

INSERT INTO projection_checkpoint (singleton, position) VALUES (true, 0);

CREATE TABLE graph_endpoint (
    endpoint_id text PRIMARY KEY,
    environment text NOT NULL,
    data jsonb NOT NULL
);

CREATE TABLE graph_observation (
    run_key text NOT NULL REFERENCES run_identity (run_key),
    edge_key text NOT NULL,
    provider_id text NOT NULL REFERENCES graph_endpoint (endpoint_id),
    consumer_id text NOT NULL REFERENCES graph_endpoint (endpoint_id),
    dataset_namespace text NOT NULL,
    dataset_name text NOT NULL,
    event_second bigint NOT NULL,
    event_fraction text COLLATE "C" NOT NULL,
    data jsonb NOT NULL,
    PRIMARY KEY (run_key, edge_key)
);

CREATE INDEX graph_observation_event_time ON graph_observation (event_second, event_fraction);
