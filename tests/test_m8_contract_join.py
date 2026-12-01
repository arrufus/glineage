"""M8 step 2: joining each observation to the contract dataset that describes it, or to the reason it can't be joined."""

import json

from fastapi.testclient import TestClient
import psycopg
import pytest

from glineage.agreements import load_revisions, project_revision
from glineage.aliases import load_aliases
from glineage.contract_join import load_catalog
from glineage.models import Instant
from glineage.query import _snapshot
from glineage.reconciliation import _authority
from test_m1_service import Harness, authentication, endpoint
from test_m2_service import CUSTOMER, NAMESPACE, PROVIDER, declare, flow, proposal, submit, transition
from test_m7_projection import PRINCIPALS, _configure
from test_m7_registration import digest, post, registration


pytestmark = pytest.mark.integration
OBSERVED = (NAMESPACE, CUSTOMER)
ELSEWHERE = ("postgres://crm-db:5432", "crm.public.customers")
ADAPTER = {"name": "glineage-test", "version": "1.0.0"}
AT = "2026-11-23T11:00:00Z"


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS), contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        _configure(harness)
        harness.advance()
        yield harness


def contract_dataset(name, identity=None):
    item = {"name": name, "properties": [{"name": "customer_id", "physicalType": "bigint"}]}
    if identity:
        item["openLineage"] = {"namespace": identity[0], "name": identity[1]}
    return item


def register(service, version, *datasets):
    """Register a GLINEAGE-TEST version of crm-customer and return its digest and receipt ID."""
    document = json.dumps({"format": "glineage-test-contract/1", "id": "crm-customer", "version": version,
                           "datasets": list(datasets)}, indent=2) + "\n"
    response = post(service, registration(document, version=version), actor="provider")
    assert response.status_code == 201, response.text
    return digest(document), response.json()["receiptId"]


def reference(datasets=None, **constraint):
    item = {"type": "GLINEAGE-TEST", "id": "crm-customer", **(constraint or {"version": "2.1.0"})}
    return item if datasets is None else {**item, "datasets": datasets}


def mapped(contract_dataset_name, identity=OBSERVED):
    return {"contractDataset": contract_dataset_name, "namespace": identity[0], "name": identity[1]}


def joins(service):
    """Each confirmed observation's joins for the references on its covering revision, read as a report reads them."""
    service.advance()
    with _snapshot(service.store, None) as (cursor, checkpoint):
        aliases = load_aliases(cursor, checkpoint)
        revisions = [project_revision(revision, aliases) for revision in load_revisions(cursor, checkpoint)]
        catalog = load_catalog(cursor, aliases, revisions)
        rows = cursor.execute("SELECT * FROM graph_observation WHERE strength = 'confirmed' ORDER BY event_second").fetchall()
    result = []
    for row in rows:
        matching = [revision for revision in revisions if revision.endpoints == (row["provider_id"], row["consumer_id"])
                    and revision.matches(row["dataset_namespace"], row["dataset_name"])]
        covering, _ = _authority(matching, Instant(row["event_second"], row["event_fraction"]))
        result.append(catalog.joins(covering, row["dataset_namespace"], row["dataset_name"]))
    return result


def only_join(service):
    observation, = joins(service)
    (_, join), = observation
    # Every observation resolves to contract datasets or to a reason, never to neither or both.
    assert bool(join.candidates) != bool(join.reason)
    return join


def candidates(join):
    return [(item.contract.version, item.dataset["name"], item.join) for item in join.candidates]


def test_a_mapping_joins_ahead_of_derived_identities_and_names_the_version_and_adapter(service, airflow_events):
    # Both datasets derive the observed identity, which alone would be ambiguous. The mapping decides.
    registered, receipt = register(service, "2.1.0", contract_dataset("customers", OBSERVED),
                                   contract_dataset("clients", OBSERVED))
    declare(service, contractRefs=[reference([mapped("clients")])])
    flow(service, airflow_events, AT)

    join = only_join(service)
    assert candidates(join) == [("2.1.0", "clients", "mapping")]
    assert join.candidates[0].document() == {
        "type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0", "digest": registered, "receiptId": receipt,
        "adapter": ADAPTER, "dataset": "clients", "join": "mapping",
    }


def test_a_range_joins_each_covered_version_that_defines_the_dataset_highest_first(service, airflow_events):
    register(service, "2.0.0", contract_dataset("customers", OBSERVED))
    register(service, "2.1.0", contract_dataset("customers", ELSEWHERE))
    register(service, "3.0.0", contract_dataset("customers", OBSERVED))
    declare(service, contractRefs=[reference(versionRange={"min": "2.0.0", "max": "2.9.0"})])
    flow(service, airflow_events, AT)
    assert candidates(only_join(service)) == [("2.0.0", "customers", "derived")]

    # A contract version describes the same document whenever it was registered, so a later version applies.
    register(service, "2.2.0", contract_dataset("customers", OBSERVED))
    assert candidates(only_join(service)) == [("2.2.0", "customers", "derived"), ("2.0.0", "customers", "derived")]


def test_an_unregistered_version_is_contract_not_registered(service, airflow_events):
    register(service, "2.0.0", contract_dataset("customers", OBSERVED))
    declare(service, contractRefs=[reference()])
    flow(service, airflow_events, AT)
    join = only_join(service)
    assert (join.reason, join.detail) == ("contract_not_registered", {})

    register(service, "2.1.0", contract_dataset("customers", OBSERVED))
    assert candidates(only_join(service)) == [("2.1.0", "customers", "derived")]


def test_a_dataset_no_mapping_or_derived_identity_names_is_not_joined(service, airflow_events):
    register(service, "2.1.0", contract_dataset("customers", ELSEWHERE), contract_dataset("accounts"))
    declare(service, contractRefs=[reference()])
    flow(service, airflow_events, AT)
    join = only_join(service)
    assert (join.reason, join.detail) == ("dataset_not_joined", {})


def test_a_mapping_to_a_dataset_the_registered_version_lacks_is_not_joined(service, airflow_events):
    # Proposed before any version was registered, so the proposal could not check the mapped name.
    declare(service, contractRefs=[reference([mapped("customers")])])
    register(service, "2.1.0", contract_dataset("accounts", OBSERVED))
    flow(service, airflow_events, AT)
    join = only_join(service)
    assert (join.reason, join.detail) == ("dataset_not_joined", {"contractDataset": "customers"})


def test_two_contract_datasets_deriving_the_identity_are_ambiguous_in_any_covered_version(service, airflow_events):
    register(service, "2.0.0", contract_dataset("customers", OBSERVED), contract_dataset("clients", OBSERVED))
    register(service, "2.1.0", contract_dataset("customers", OBSERVED))
    declare(service, contractRefs=[reference(versionRange={"min": "2.0.0", "max": "2.1.0"})])
    flow(service, airflow_events, AT)
    join = only_join(service)
    assert (join.reason, join.detail) == ("join_ambiguous", {
        "versions": [{"version": "2.0.0", "contractDatasets": ["clients", "customers"]}],
    })


def test_a_declared_digest_must_name_a_registered_document(service, airflow_events):
    stale = "sha256:" + "0" * 64
    older, _ = register(service, "2.0.0", contract_dataset("customers", OBSERVED))
    current, _ = register(service, "2.1.0", contract_dataset("customers", OBSERVED))
    declare(service, "pinned", contractRefs=[reference(digest=stale, version="2.1.0")])
    flow(service, airflow_events, AT)
    join = only_join(service)
    assert (join.reason, join.detail) == ("contract_digest_mismatch", {
        "declaredDigest": stale, "registered": [{"version": "2.1.0", "digest": current}],
    })

    # Under a range, a digest selects the one covered version with that document.
    submit(service, "propose_agreement", proposal("pinned", "v2", contractRefs=[
        reference(digest=older, versionRange={"min": "2.0.0", "max": "2.1.0"}),
    ]))
    submit(service, "amend_agreement", transition("pinned", "v2", "2026-11-23T10:30:00Z",
                                                  expectedPredecessorRevisionId="v1"))
    assert candidates(only_join(service)) == [("2.0.0", "customers", "derived")]


def test_each_reference_joins_independently_and_an_agreement_without_references_has_none(service, airflow_events):
    register(service, "2.1.0", contract_dataset("customers", OBSERVED))
    declare(service, contractRefs=[reference(), {"type": "GLINEAGE-TEST", "id": "crm-orders", "version": "1.0.0"}])
    flow(service, airflow_events, AT)
    observation, = joins(service)
    assert [(item["id"], join.reason, candidates(join)) for item, join in observation] == [
        ("crm-customer", None, [("2.1.0", "customers", "derived")]),
        ("crm-orders", "contract_not_registered", []),
    ]


def test_an_agreement_without_references_has_no_joins(service, airflow_events):
    declare(service)
    flow(service, airflow_events, AT)
    assert joins(service) == [[]]


def test_contracts_follow_their_provider_through_an_alias(service, airflow_events):
    register(service, "2.1.0", contract_dataset("customers", OBSERVED))
    declare(service, contractRefs=[reference()])
    flow(service, airflow_events, AT)
    service.register("register_endpoint", endpoint("store://crm-warehouse", partyId="crm-team"))
    service.register("set_alias", {"fromEndpointId": PROVIDER, "toEndpointId": "store://crm-warehouse"})
    assert candidates(only_join(service)) == [("2.1.0", "customers", "derived")]
    # The contract stays registered under its original provider, which the alias now resolves.
    with psycopg.connect(service.dsn) as connection:
        assert connection.execute("SELECT provider_id FROM graph_observation").fetchall() == [("store://crm-warehouse",)]
        assert connection.execute("SELECT provider_id FROM projection_contract").fetchall() == [(PROVIDER,)]
