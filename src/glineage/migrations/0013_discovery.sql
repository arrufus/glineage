-- M12: scope suggestions read the jobs a source was refused for. Without this index that read would scan the whole
-- ledger.
CREATE INDEX job_out_of_scope_diagnostic ON ledger_entry ((payload ->> 'sourceId'), position)
    WHERE kind = 'diagnostic' AND payload ->> 'code' = 'job_out_of_scope';

-- One row for each imported document, keyed by its format and identity. The import transaction writes it under the
-- ledger lock with the receipts it returned, so a repeat returns them. The document stays in the ledger entry.
CREATE TABLE imported_document (
    import_key text PRIMARY KEY,
    format text NOT NULL,
    identity jsonb NOT NULL,
    digest text NOT NULL CHECK (digest ~ '^sha256:[0-9a-f]{64}$'),
    position bigint NOT NULL UNIQUE REFERENCES receipt (position),
    result jsonb NOT NULL
);
