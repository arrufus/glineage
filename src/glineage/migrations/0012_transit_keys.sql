-- M11: transit legs link by delivery ID where both sides carry one, so a hand-off is no longer derived with every
-- other in its window. Each leg records whether any form it has ever had lacked an ID, and the IDs its run's current
-- deliveries certainly carry. A reader records whether it is settled: whether every ID it has mentioned is certainly
-- carried by an earlier delivery from another run. Until the projector rebuilds the index, every leg counts as lacking
-- an ID, which links by window as before.
ALTER TABLE projection_transit_leg
    ADD COLUMN unkeyed boolean NOT NULL DEFAULT true,
    ADD COLUMN certain_keys text[] NOT NULL DEFAULT '{}',
    ADD COLUMN span numrange,
    ADD COLUMN settled boolean NOT NULL DEFAULT false;
-- A GIN index defers new entries to a pending list that every lookup scans, until a vacuum merges it. Autovacuum
-- never reaches the temporary tables a rebuild stages, so there each lookup would scan every leg the rebuild indexed.
ALTER INDEX transit_leg_delivery SET (fastupdate = off);
-- A leg's event-time span as a range, so a window query is bounded on both sides. An index on one end of the span
-- would scan every later leg, which a rebuild, holding the whole ledger, would do for each one.
UPDATE projection_transit_leg
   SET span = numrange(first_second + ('0.' || first_fraction)::numeric, last_second + ('0.' || last_fraction)::numeric, '[]');
ALTER TABLE projection_transit_leg ALTER COLUMN span SET NOT NULL;
SELECT gin_clean_pending_list('transit_leg_delivery'::regclass);
CREATE INDEX transit_leg_certain ON projection_transit_leg USING gin (certain_keys) WITH (fastupdate = off);
-- Legs a window query can return: every leg for one without an ID, otherwise only those without an ID, and with a
-- reason, the readers that aren't settled.
CREATE INDEX transit_leg_span ON projection_transit_leg USING gist (span);
CREATE INDEX transit_leg_unkeyed ON projection_transit_leg USING gist (span) WHERE unkeyed;
CREATE INDEX transit_leg_unsettled ON projection_transit_leg USING gist (span) WHERE role = 'in' AND NOT settled;
-- The projector rebuilds every derived record from the committed prefix when it next runs.
UPDATE projection_checkpoint SET generation = 0;
