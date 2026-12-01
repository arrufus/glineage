-- M8: reports read each source's registration as of their checkpoint, to learn whether its input schemas show only
-- the columns a job read. Without this index that read would scan the whole ledger.
CREATE INDEX source_registration ON ledger_entry ((payload #>> '{data,sourceId}'), position)
    WHERE kind = 'register_source';
