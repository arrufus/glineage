CREATE TABLE event_correction (
    position bigint PRIMARY KEY REFERENCES receipt (position),
    original_position bigint NOT NULL REFERENCES accepted_event (position),
    superseded_position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    event_key text
);

CREATE INDEX event_correction_original ON event_correction (original_position, position DESC);
CREATE INDEX event_correction_key ON event_correction (event_key) WHERE event_key IS NOT NULL;

CREATE TABLE endpoint_alias (
    from_id text PRIMARY KEY,
    to_id text NOT NULL REFERENCES registry_endpoint (endpoint_id),
    position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    CHECK (from_id <> to_id)
);

ALTER TABLE graph_observation ADD COLUMN delivery_key text NOT NULL DEFAULT '';
ALTER TABLE graph_observation ADD COLUMN strength text NOT NULL DEFAULT 'confirmed'
    CHECK (strength IN ('confirmed', 'inferred'));
ALTER TABLE graph_observation DROP CONSTRAINT graph_observation_pkey;
ALTER TABLE graph_observation ADD PRIMARY KEY (run_key, edge_key, delivery_key, strength);

ALTER TABLE projection_checkpoint ADD COLUMN generation bigint NOT NULL DEFAULT 0;
ALTER TABLE projection_checkpoint ADD COLUMN transit_window_seconds bigint CHECK (transit_window_seconds > 0);

CREATE TABLE projection_diagnostic (
    diagnostic_key text PRIMARY KEY,
    run_key text NOT NULL REFERENCES run_identity (run_key),
    environments text[] NOT NULL,
    data jsonb NOT NULL
);

CREATE INDEX projection_diagnostic_run ON projection_diagnostic (run_key);

CREATE TABLE projection_gap (
    position bigint PRIMARY KEY REFERENCES receipt (position),
    data jsonb NOT NULL
);
