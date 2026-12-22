-- M14: the consumer and transfer registers, and the graph's filtered reads, list a provider's, a consumer's or a
-- dataset's edges. Each index leads with its subject and the observation's strength, so confirmed and inferred edges
-- are each read in edge order without visiting the other's observations. They change no table, so no rebuild is
-- needed. A rebuild stages its tables with every index, so it maintains these too.
CREATE INDEX graph_observation_provider_edge ON graph_observation (provider_id, strength, edge_key);
CREATE INDEX graph_observation_consumer_edge ON graph_observation (consumer_id, strength, edge_key);
CREATE INDEX graph_observation_dataset_edge ON graph_observation (dataset_namespace, dataset_name, strength, edge_key);
