-- Parsed contracts, projected from register_contract ledger entries. A rebuild stages, compares and republishes
-- both tables with the rest of the projection, so they always match the ledger.
CREATE TABLE projection_contract (
    contract_key text PRIMARY KEY,
    provider_id text NOT NULL,
    contract_type text NOT NULL,
    contract_id text NOT NULL,
    contract_version text NOT NULL,
    media_type text NOT NULL,
    digest text NOT NULL,
    position bigint NOT NULL UNIQUE,
    receipt_id uuid NOT NULL,
    received_at timestamptz NOT NULL,
    parsed jsonb NOT NULL
);
CREATE UNIQUE INDEX projection_contract_identity
    ON projection_contract (provider_id, contract_type, contract_id, contract_version);

-- One row for each OpenLineage identity an adapter derived for a contract dataset. M8 joins observations here.
CREATE TABLE projection_contract_dataset (
    contract_key text NOT NULL,
    dataset_name text NOT NULL,
    server text,
    namespace text NOT NULL,
    name text NOT NULL
);
CREATE INDEX projection_contract_dataset_identity ON projection_contract_dataset (namespace, name);
CREATE INDEX projection_contract_dataset_contract ON projection_contract_dataset (contract_key);
