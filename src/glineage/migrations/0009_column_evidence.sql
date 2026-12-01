-- M8: observations gain column evidence, and their datasets the receipt of the schema facet they keep.
-- No table changes. The projector rebuilds every observation from the committed prefix when it next runs.
UPDATE projection_checkpoint SET generation = 0;
