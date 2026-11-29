-- One row for each registered contract version. The registration transaction writes it under the ledger lock, so a
-- version keeps the first document registered for it. The document itself stays in the ledger entry at `position`.
CREATE TABLE contract_document (
    contract_key text PRIMARY KEY,
    provider_id text NOT NULL,
    contract_type text NOT NULL,
    contract_id text NOT NULL,
    contract_version text NOT NULL,
    digest text NOT NULL CHECK (digest ~ '^sha256:[0-9a-f]{64}$'),
    position bigint NOT NULL UNIQUE REFERENCES receipt (position)
);
