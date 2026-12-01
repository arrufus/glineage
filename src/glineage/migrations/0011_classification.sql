-- M9: reports read the classification list and dataset overrides as of their checkpoint. Without this index that
-- read would scan the whole ledger.
CREATE INDEX classification_command ON ledger_entry (position)
    WHERE kind IN ('set_classification_scale', 'set_dataset_classification');
