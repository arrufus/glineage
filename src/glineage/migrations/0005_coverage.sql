CREATE TABLE coverage_scope (
    scope_id text PRIMARY KEY,
    source_id text NOT NULL REFERENCES registry_source (source_id),
    position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    data jsonb NOT NULL
);

CREATE INDEX coverage_scope_source ON coverage_scope (source_id);
CREATE INDEX coverage_command_scope ON ledger_entry ((payload ->> 'scopeId'), position) WHERE kind = 'coverage_command';

CREATE TABLE projection_coverage_notice (
    position bigint NOT NULL REFERENCES receipt (position),
    scope_id text NOT NULL REFERENCES coverage_scope (scope_id),
    notice_key text NOT NULL,
    data jsonb NOT NULL,
    PRIMARY KEY (position, scope_id, notice_key)
);

CREATE INDEX coverage_notice_scope ON projection_coverage_notice (scope_id, position);

-- Upgrade graph measurements and rebuild notices from the committed prefix.
UPDATE projection_checkpoint SET generation = 0;
