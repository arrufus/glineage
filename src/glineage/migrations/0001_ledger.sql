CREATE TABLE ledger_head (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    position bigint NOT NULL CHECK (position >= 0)
);

INSERT INTO ledger_head (singleton, position) VALUES (true, 0);

CREATE TABLE ledger_entry (
    position bigint PRIMARY KEY CHECK (position > 0),
    kind text NOT NULL CHECK (kind <> ''),
    received_at timestamptz NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object')
);
