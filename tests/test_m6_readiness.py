"""M6 pilot readiness: the low-severity M5 review findings L1 to L9 and the transit path bound."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import importlib
import json
import re
import sys
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm
import pytest

from conftest import CONFORMANCE, ROOT
from glineage import api, transit
from glineage.agreements import AGREEMENT_MODELS
from glineage.classification import CLASSIFICATION_MODELS
from glineage.contract_adapters.odcs import OdcsAdapter
from glineage.contract_registry import CONTRACT_MODELS
from glineage.auth import PERMISSIONS, Actor, AuthConfig, Authenticator
from glineage.contracts import (
    COMPATIBLE_FACET_SCHEMA_URL, FACET_SCHEMA_URL, FACET_SCHEMAS, FACET_VERSIONS, SCHEMAS, ContractError, validate_facet,
    validate_run_event,
)
from glineage.models import REGISTRY_MODELS, CoverageCommand, RegistryCommand, ServiceError
from glineage.sdk import endpoint_facet
from test_api_and_conformance import _component_validator
from test_m1_service import Harness, authentication, endpoint, mapping, register_source
from test_m2_service import CONSUMER, ISSUE, NAMESPACE, PROVIDER, command, declare, proposal, submit, transition
from test_m3_service import (
    CUSTOMER, DIAGNOSTICS, configure, configure_transit, data, event, graph, ingest, lineage, output, rebuild,
)
from test_m4_service import clock, record, scope


integration = pytest.mark.integration
REGISTRY = "/api/v1/registry/commands"
PREVIEW = "/api/v1/reports/preview"
LATER = "2026-11-23T12:30:00Z"
FACET_EXAMPLES = json.loads(CONFORMANCE.joinpath("facet-examples.json").read_text(encoding="utf-8"))
PRINCIPALS = {
    "provider": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "issuer": {"permissions": ["report:issue"]},
    "maintainer": {"permissions": ["evidence:correct", "projection:rebuild", "evidence:retain"]},
}


@pytest.fixture
def service(empty_schema):
    harness = Harness(empty_schema, authentication(PRINCIPALS))
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        yield harness


@pytest.fixture
def agreements(service):
    service.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
    service.register("register_endpoint", endpoint(CONSUMER, "application", partyId="billing-team"))
    service.register("register_mapping", mapping("dataset", NAMESPACE, "crm.*", PROVIDER))
    service.advance()
    return service


def refused(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["code"] == code
    return response.json()


def revision(service, agreement_id, revision_id="v1"):
    service.advance()
    response = service.request("GET", f"/api/v1/agreements/{agreement_id}")
    assert response.status_code == 200, response.text
    document = response.json()
    return next(item for item in document["revisions"] if item["revisionId"] == revision_id)


# L1 · Agreement times

@integration
def test_activation_cannot_take_effect_after_its_receipt(agreements):
    service = agreements
    submit(service, "propose_agreement", proposal())
    future = service.request("POST", REGISTRY, "provider", json=command("activate_agreement", transition(at=LATER)))
    assert refused(future, 422, "future_effective_time")["path"] == "/data/effectiveAt"
    submit(service, "activate_agreement", transition())

    submit(service, "propose_agreement", proposal(revision_id="v2"))
    amendment = transition(revision_id="v2", at=LATER, expectedPredecessorRevisionId="v1")
    refused(service.request("POST", REGISTRY, "provider", json=command("amend_agreement", amendment)), 422, "future_effective_time")
    assert revision(service, "agreement", "v2")["status"] == "proposed"


@integration
def test_scheduled_revision_is_reported_and_can_be_cancelled_before_it_starts(agreements, openapi_contract):
    service = agreements
    start = "2026-11-23T13:00:00Z"
    submit(service, "propose_agreement", proposal("later", validFrom=start))
    submit(service, "activate_agreement", {"agreementId": "later", "revisionId": "v1"})
    scheduled = revision(service, "later")
    _component_validator(openapi_contract, "AgreementRevision").validate(scheduled)
    assert scheduled["status"] == "scheduled" and scheduled["effectiveFrom"] == start and "effectiveTo" not in scheduled

    submit(service, "terminate_agreement", {"agreementId": "later", "revisionId": "v1"})
    cancelled = revision(service, "later")
    assert cancelled["status"] == "terminated"
    # Closed before its validity started, the revision was never in effect.
    assert cancelled["effectiveFrom"] == cancelled["effectiveTo"] == start


@integration
def test_closure_cannot_precede_the_revision_activation(agreements):
    service = agreements
    declare(service)
    for kind in ("suspend_agreement", "terminate_agreement"):
        early = service.request("POST", REGISTRY, "provider", json=command(kind, transition(at="2026-11-23T09:59:59Z")))
        refused(early, 422, "invalid_closure_time")
    assert revision(service, "agreement")["status"] == "active"
    submit(service, "suspend_agreement", transition(at="2026-11-23T10:00:00Z"))
    assert revision(service, "agreement")["status"] == "suspended"


# L2 · Future report end

@integration
def test_future_report_end_cannot_be_issued_and_previews_are_provisional(agreements, openapi_contract):
    service = agreements
    declare(service)
    service.advance()
    future = service.request("POST", ISSUE, "issuer", json={"reportEnd": "2026-11-23T12:00:00.000000001Z"})
    assert refused(future, 422, "future_report_end")["path"] == "/reportEnd"
    assert service.request("POST", ISSUE, "issuer", json={"reportEnd": "2026-11-23T12:00:00Z"}).status_code == 201

    forecast = service.request("POST", PREVIEW, json={"reportEnd": LATER}).json()
    _component_validator(openapi_contract, "Report").validate(forecast)
    assert forecast["provisional"] is True
    assert "provisional" not in service.report()
    assert "provisional" not in service.request("POST", PREVIEW, json={}).json()


# L3 · Receipt times follow ledger order

class LiveClockHarness(Harness):
    time = property(lambda _self: datetime.now(timezone.utc), lambda _self, _value: None)


@integration
def test_concurrent_receipt_times_never_run_backwards_against_positions(empty_schema):
    harness = LiveClockHarness(empty_schema)
    with TestClient(harness.app) as client:
        harness.client = client
        register_source(harness)
        actor = Actor("producer", frozenset({"ingest:write"}), "airflow-fixture")

        def send(index):
            update = event(f"2026-11-23T11:{index % 60:02}:00Z", job=f"job-{index}")
            return harness.store.ingest(actor, update, json.dumps(update).encode())

        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = [receipt for status, receipt in pool.map(send, range(48)) if status == 201]
    assert len(receipts) == 48
    ordered = sorted(receipts, key=lambda item: item["checkpoint"])
    times = [datetime.fromisoformat(item["receivedAt"]) for item in ordered]
    assert times == sorted(times)


# L5 · Error responses and startup settings

@integration
def test_unexpected_errors_keep_the_error_contract(service, monkeypatch, openapi_contract):
    def broken(*_args):
        raise RuntimeError("simulated defect")

    monkeypatch.setattr(api, "read_report", broken)
    # Without the context manager the client shares the running service's pool and skips a second lifespan.
    client = TestClient(service.app, raise_server_exceptions=False)
    response = client.get(f"{ISSUE}/{uuid4()}", headers={"Authorization": "Bearer m1-disposable-test-credential-reader"})
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    _component_validator(openapi_contract, "Error").validate(response.json())
    assert response.json()["code"] == "internal_error" and "simulated" not in response.text


@pytest.mark.parametrize("name,value", [
    ("GLINEAGE_MAX_EVENT_BYTES", "2MB"), ("GLINEAGE_TRANSIT_WINDOW_SECONDS", "0"), ("GLINEAGE_HEARTBEAT_SECONDS", "-5"),
    ("GLINEAGE_CADENCE_TOLERANCE", "nan"), ("GLINEAGE_VOLUME_TOLERANCE", "1.5"), ("GLINEAGE_LOW_COVERAGE_THRESHOLD", "80"),
    ("GLINEAGE_DB_POOL_SIZE", "1"), ("GLINEAGE_DEFAULT_ENVIRONMENT", ""),
])
def test_invalid_settings_stop_startup_with_a_named_message(name, value, tmp_path, monkeypatch):
    auth_file = tmp_path / "auth.json"
    auth_file.write_text('{"mode":"development","principals":{"reader":{"permissions":["graph:read"]}},'
                         '"tokens":{"fixture-reader-token-at-least-24":"reader"}}')
    monkeypatch.setenv("GLINEAGE_DSN", "postgresql://example.invalid/test")
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(auth_file))
    monkeypatch.setenv("GLINEAGE_ENABLE_DEV_TOKENS", "1")
    monkeypatch.setenv(name, value)
    with pytest.raises(api.ConfigurationError) as stopped:
        api.from_env()
    assert isinstance(stopped.value, SystemExit) and str(stopped.value).startswith(f"glineage: {name}")


def test_unreadable_or_invalid_auth_file_names_the_problem(tmp_path, monkeypatch):
    monkeypatch.setenv("GLINEAGE_DSN", "postgresql://example.invalid/test")
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(tmp_path / "absent.json"))
    with pytest.raises(api.ConfigurationError, match="Cannot read GLINEAGE_AUTH_FILE"):
        api.from_env()
    typo = tmp_path / "typo.json"
    typo.write_text('{"mode":"development","principals":{"reader":{"permissions":["graph:reads"]}},'
                    '"tokens":{"fixture-reader-token-at-least-24":"reader"}}')
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(typo))
    with pytest.raises(api.ConfigurationError, match="principals.reader.permissions.0"):
        api.from_env()


# L6 · Permission names

def test_unknown_permission_names_are_refused():
    config = {"mode": "development", "principals": {"reader": {"permissions": ["graph:reads"]}},
              "tokens": {"fixture-reader-token-at-least-24": "reader"}}
    with pytest.raises(ValueError, match="graph:read"):
        AuthConfig.model_validate(config)


def test_known_permissions_match_the_routes_and_the_interface_contract(openapi_contract):
    source = ROOT.joinpath("src/glineage/api.py").read_text(encoding="utf-8")
    assert set(re.findall(r'"([a-z]+:[a-z]+)"', source)) == PERMISSIONS
    declared = {operation["x-permission"] for path in openapi_contract["paths"].values()
                for operation in path.values() if isinstance(operation, dict) and "x-permission" in operation}
    assert declared - {"see command permission matrix"} <= PERMISSIONS


# L9 · Repository hygiene

def test_example_development_credentials_fail_validation():
    config = AuthConfig.model_validate_json(ROOT.joinpath("examples/local-auth.json").read_bytes())
    with pytest.raises(ValueError, match="non-whitespace"):
        Authenticator(config)


# Transit path bound

@integration
def test_inferred_transit_paths_are_bounded_reported_and_confirmed_paths_are_kept(service, monkeypatch):
    monkeypatch.setattr(transit, "INFERRED_STEP_LIMIT", 3)
    configure_transit(service)
    pair = lineage((CUSTOMER,))
    for minute in range(5):
        ingest(service, event(f"10:0{minute}", job="relay-a", inputs=[data(CUSTOMER)], outputs=[output("middle", pair=pair)]))
    exact = ingest(service, event("10:05", job="relay-a", inputs=[data(CUSTOMER)],
                                  outputs=[output("middle", delivery="exact-1", pair=pair)]))
    for minute in range(3):
        ingest(service, event(f"10:3{minute}", job="relay-b", inputs=[data("middle")],
                              outputs=[output("final.loose", pair=lineage(("middle",)))]))
    final = ingest(service, event("10:40", job="relay-b", inputs=[data("middle", delivery="exact-1")],
                                  outputs=[output("final.exact", pair=lineage(("middle",)))]))
    service.advance()

    items = graph(service)["items"]
    confirmed = [item for item in items if item["strength"] == "confirmed"]
    assert len(confirmed) == 1 and confirmed[0]["receipts"] == [exact["receiptId"], final["receiptId"]]
    inferred = [item for item in items if item["strength"] == "inferred"]
    assert len(inferred) == 3 and all(len(item["transitPaths"]) <= 3 for item in inferred)

    limits = [item for item in graph(service, DIAGNOSTICS)["items"] if item["code"] == "transit_path_limit"]
    assert len(limits) == 3 and {item["inferredStepLimit"] for item in limits} == {3}
    assert rebuild(service)["matchesActive"] is True
    assert graph(service)["items"] == items


# Facet schema identity and the 0-1-0 transition

PUBLISHED_DIGESTS = {
    # A published schema version never changes. Add a new version instead of editing one.
    "0-1-0": "b23c9671e925e5511b0a7a5e72cc4123806989ea3809e1a30b53bce0045572fd",
    "0-2-0": "086bb0573775a4097b37f7da4cc98ffb0f857ff3be134f360fe8acf68e2261ce",
}
CANONICAL = "https://arrufus.github.io/glineage/spec/facets/0-2-0/GLineageFacets.json"
DRAFT = "https://schemas.glineage.example/spec/facets/0-1-0/GLineageFacets.json"


def test_published_facet_schemas_are_immutable_and_0_2_0_is_what_the_helper_writes():
    # M16 added 0-3-0, which only a read count needs. The helper writes 0-2-0 otherwise.
    assert FACET_VERSIONS == ("0-1-0", "0-2-0", "0-3-0")
    assert COMPATIBLE_FACET_SCHEMA_URL == CANONICAL and FACET_SCHEMAS["0-1-0"]["$id"] == DRAFT
    assert FACET_SCHEMA_URL == CANONICAL.replace("0-2-0", "0-3-0")
    for version, digest in PUBLISHED_DIGESTS.items():
        assert sha256(SCHEMAS.joinpath(f"GLineageFacets-{version}.json").read_bytes()).hexdigest() == digest, version
    # 0-2-0 republishes the 0-1-0 definitions under the canonical identity, without other changes.
    draft = SCHEMAS.joinpath("GLineageFacets-0-1-0.json").read_text(encoding="utf-8")
    current = SCHEMAS.joinpath("GLineageFacets-0-2-0.json").read_text(encoding="utf-8")
    assert draft.replace(DRAFT.rsplit("/", 1)[0], CANONICAL.rsplit("/", 1)[0]).replace("0.1.0 facet", "0.2.0 facet") == current


def _with_identity(value, identity):
    return json.loads(json.dumps(value).replace(CANONICAL, identity))


@pytest.mark.parametrize("identity", [CANONICAL, DRAFT])
def test_both_facet_identities_are_accepted_during_the_transition(identity, airflow_events):
    for example in FACET_EXAMPLES:
        assert example["valid"]["_schemaURL"].startswith(CANONICAL + "#/$defs/")
        validate_facet(example["className"], _with_identity(example["valid"], identity))
        with pytest.raises(ContractError):
            validate_facet(example["className"], _with_identity(example["invalid"], identity))
    event = airflow_events[0]
    example = FACET_EXAMPLES[0]
    event["job"]["facets"][example["key"]] = _with_identity(example["valid"], identity)
    validate_run_event(event)


def test_unknown_facet_versions_are_refused_and_the_helper_emits_the_current_identity(airflow_events):
    example = FACET_EXAMPLES[0]
    unknown = _with_identity(example["valid"], CANONICAL.replace("0-2-0", "0-4-0"))
    with pytest.raises(ContractError) as failed:
        validate_facet(example["className"], unknown)
    # The error names the current version, which is the one a new producer should write.
    assert failed.value.code == "invalid_facet" and FACET_SCHEMA_URL in str(failed.value)
    facet = endpoint_facet("https://example.org/producer", "job", endpoint_id="app://billing",
                           endpoint_type="application", environment="production")
    assert facet["_schemaURL"] == f"{CANONICAL}#/$defs/GlineageEndpointJobFacet"


@integration
def test_draft_identity_events_are_admitted_and_projected(service):
    configure_transit(service)
    claim = _with_identity(next(item["valid"] for item in FACET_EXAMPLES
                                if item["className"] == "GlineageShareInputDatasetFacet"), DRAFT)
    update = event("11:00", inputs=[{"namespace": "warehouse", "name": CUSTOMER, "inputFacets": {"glineage_share": claim}}])
    receipt = ingest(service, update)
    service.advance()
    assert any(receipt["receiptId"] in item["receipts"] for item in graph(service)["items"])


# Monitor attestation after durable receipts

@integration
def test_operator_status_counts_checkpoints_contradicted_by_late_deliveries(empty_schema, openapi_contract):
    auth = authentication({"monitor": {"permissions": ["coverage:write"], "sourceId": "airflow-fixture"},
                           "operations": {"permissions": ["operator:read"]}})
    harness = Harness(empty_schema, auth)
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)
        register_source(harness)
        scope(harness)
        checkpoint = record(harness, "checkpoint", interval=("07:00", "11:00"), at="11:04")

        def monitoring():
            harness.advance()
            status = harness.request("GET", "/api/v1/operator/status", "operations").json()
            _component_validator(openapi_contract, "OperatorStatus").validate(status)
            item, = status["monitoring"]
            return item["invalidations"]

        assert monitoring() == {}
        # The checkpoint attested a complete interval before this delivery had a durable receipt.
        clock(harness, "11:35")
        late = ingest(harness, event("07:15", inputs=[data(CUSTOMER)]))
        assert late["checkpoint"] > checkpoint["checkpoint"]
        assert monitoring() == {"late_delivery": 1}


# Pilot readiness check and workload profiles

def _tool(name):
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    return importlib.import_module(name)


@integration
def test_pilot_check_reads_a_service_and_flags_premature_attestation(empty_schema, tmp_path):
    auth = authentication({"monitor": {"permissions": ["coverage:write"], "sourceId": "airflow-fixture"},
                           "operations": {"permissions": ["operator:read"]}})
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<!doctype html><title>GLineage</title>")
    harness = Harness(empty_schema, auth, interface_root=tmp_path / "ui")
    check_pilot = _tool("check_pilot")
    tokens = {role: f"m1-disposable-test-credential-{actor}"
              for role, actor in (("operator", "operations"), ("reader", "reader"), ("producer", "producer"))}
    with TestClient(harness.app) as client:
        harness.client = client
        configure(harness)
        register_source(harness)
        scope(harness)
        record(harness, "checkpoint", interval=("07:00", "11:00"), at="11:04")
        harness.advance()
        results = {item["check"]: item for item in check_pilot.run_checks(
            client, tokens, ["share", "absent"], ["https://login.pilot.example"])}
        # The test harness runs projection by hand, so the projector reports itself disabled.
        assert results.pop("projector")["detail"]["state"] == "disabled"
        assert not results.pop("scope absent registered")["passed"]
        # This service trusts no provider for people and has set no classification list.
        assert not results.pop("sign-in offers https://login.pilot.example")["passed"]
        assert results.pop("classification list set")["detail"] == "no list, so rows can't rank"
        assert all(item["passed"] for item in results.values()), results
        assert {"schema /spec/facets/0-1-0/GLineageFacets.json", "schema /spec/facets/0-2-0/GLineageFacets.json",
                "reader grants", "producer cannot read the graph", "scope share attests after durable receipts",
                "interface served with its policy", "no local sign-in", "cited contracts registered",
                "contract check coverage"} <= results.keys()
        assert results["contract check coverage"]["detail"]["edgesWithContractChecks"] == 0

        clock(harness, "11:35")
        ingest(harness, event("07:15", inputs=[data(CUSTOMER)]))
        harness.advance()
        late = {item["check"]: item for item in check_pilot.run_checks(client, tokens)}
        attestation = late["scope share attests after durable receipts"]
        assert not attestation["passed"] and attestation["detail"]["invalidations"] == {"late_delivery": 1}


def test_workload_profiles_keep_pilot_targets_unqualified_until_agreed(tmp_path):
    measure = _tool("measure_m5")
    path = CONFORMANCE / "reference-workload.json"
    reference = measure.load_profile(path, "local-reference")
    assert reference["profile"] == "local-reference" and reference["status"] in measure.QUALIFYING_STATUSES
    # The pilot profile is proposed until the pilot owner agrees it, and loading an agreed one requires its date.
    pilot = measure.load_profile(path, "pilot")
    assert pilot["status"] in ("proposed", "agreed")
    for profile in (reference, pilot):
        assert all(type(profile[key]) is int and profile[key] > 0 for key in ("runs", "datasets", "writers", "reportReaders"))
        # measure_m5 checks the four it needs. The page-load and rebuild budgets are optional, and long_ledger checks them.
        required = {"ingestP95Milliseconds", "reportP95Milliseconds", "projectionCatchupSeconds", "transitCatchupSeconds"}
        assert required <= set(profile["budgets"]) <= required | {"pageP95Milliseconds", "pageFirstOpenMilliseconds",
                                                                  "rebuildSeconds"}
    assert pilot["source"]["requiresColumnLineage"] is True
    assert type(pilot["limits"]["maxEventBytes"]) is int and pilot["limits"]["maxEventBytes"] > 0

    document = json.loads(path.read_text(encoding="utf-8"))
    variant = tmp_path / "workload.json"
    document["profiles"]["pilot"]["status"] = "proposed"
    variant.write_text(json.dumps(document))
    assert measure.load_profile(variant, "pilot")["status"] not in measure.QUALIFYING_STATUSES
    document["profiles"]["pilot"]["status"] = "agreed"
    document["profiles"]["pilot"]["decision"]["agreedAt"] = None
    variant.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="when the pilot owner agreed"):
        measure.load_profile(variant, "pilot")
    with pytest.raises(ValueError, match="no workload profile"):
        measure.load_profile(path, "production")


def test_pilot_auth_example_names_every_role_and_fails_closed_until_completed():
    config = AuthConfig.model_validate_json(ROOT.joinpath("examples/pilot-auth.example.json").read_bytes())
    assert config.mode == "jwt"
    granted = {permission for grant in config.principals.values() for permission in grant.permissions}
    assert granted == PERMISSIONS
    with pytest.raises(ValueError, match="JSON Web Key Set|RS256"):
        Authenticator(config)


def test_token_issuer_mints_tokens_its_auth_file_accepts_and_rotation_revokes_them(tmp_path):
    issuer = _tool("token_issuer")

    def authenticator():
        return Authenticator(AuthConfig.model_validate_json((tmp_path / "auth.json").read_bytes()))

    def bearer(subject, hours=1):
        return f"Bearer {issuer.token(tmp_path, subject, hours)[0]}"

    auth_file = issuer.init(tmp_path, "https://glineage.example.com/issuer", "glineage-pilot", "finance")
    config = json.loads(auth_file.read_text(encoding="utf-8"))
    assert "REPLACE" not in auth_file.read_text(encoding="utf-8")
    assert (config["issuer"], config["audience"]) == ("https://glineage.example.com/issuer", "glineage-pilot")
    assert oct((tmp_path / "signing-key.pem").stat().st_mode & 0o777) == "0o600"
    verifier = authenticator()
    for subject in issuer.SUBJECTS.values():
        assert verifier.authenticate(bearer(subject)).subject == subject
    producer = verifier.authenticate(bearer("pilot-producer"))
    assert producer.permissions == {"ingest:write"} and producer.source_id == "pilot-source"
    harvester = verifier.authenticate(bearer("pilot-harvester"))
    assert harvester.permissions == {"ingest:write", "coverage:write"} and harvester.source_id == "pilot-harvest"
    assert verifier.authenticate(bearer("pilot-steward")).party_ids == {"finance"}
    with pytest.raises(ServiceError) as expired:
        verifier.authenticate(bearer("pilot-reader", -1))
    assert expired.value.status == 401
    with pytest.raises(issuer.IssuerError, match="not a principal"):
        issuer.token(tmp_path, "someone-else", 1)

    # A second init would silently revoke every token, so it is refused.
    with pytest.raises(issuer.IssuerError, match="already exists"):
        issuer.init(tmp_path)
    earlier = bearer("pilot-operator")
    issuer.rotate(tmp_path)
    rotated = authenticator()
    assert json.loads(auth_file.read_text(encoding="utf-8"))["issuer"] == "https://glineage.example.com/issuer"
    with pytest.raises(ServiceError) as revoked:
        rotated.authenticate(earlier)
    assert revoked.value.status == 401
    assert rotated.authenticate(bearer("pilot-operator")).subject == "pilot-operator"


def test_pilot_registration_templates_are_valid_and_consistent():
    pilot = ROOT / "examples" / "pilot"
    models = {**REGISTRY_MODELS, **AGREEMENT_MODELS, **CONTRACT_MODELS, **CLASSIFICATION_MODELS}
    commands, endpoints = {}, []
    for path in sorted([*pilot.glob("0*.json"), *pilot.glob("1*.json")]):
        document = json.loads(path.read_text(encoding="utf-8"))
        if document["kind"] == "register_contract":
            # The CLI adds the document and its media type from --document, as the runbook registers it.
            document["data"].update(mediaType="application/yaml",
                                    document=pilot.joinpath("orders-contract.odcs.yaml").read_text(encoding="utf-8"))
        RegistryCommand.model_validate(document)
        commands[document["kind"]] = models[document["kind"]].model_validate(document["data"])
        if document["kind"] == "register_endpoint":
            endpoints.append(commands["register_endpoint"])
    assert list(commands) == ["register_endpoint", "register_mapping", "register_source", "register_scope", "register_contract",
                              "set_classification_scale", "propose_agreement", "activate_agreement"]
    # M11: the agreement cites the registered contract, maps a dataset it defines, and permits attributes it lists.
    provider, consumer = endpoints
    proposal, contract = commands["propose_agreement"], commands["register_contract"]
    assert (proposal.providerId, proposal.consumerId, contract.providerId) == (provider.endpointId, consumer.endpointId,
                                                                               provider.endpointId)
    assert provider.partyId == _tool("token_issuer").PROVIDER_PARTY
    reference, = proposal.contractRefs
    assert (reference.type, reference.id, reference.version) == (contract.type, contract.id, contract.version)
    parsed = OdcsAdapter().parse(pilot.joinpath("orders-contract.odcs.yaml").read_bytes(), "application/yaml")
    (contract_dataset, properties), = [(item.name, {"".join(part.path) for part in item.properties}) for item in parsed.datasets]
    mapping, = reference.datasets
    assert mapping.contractDataset == contract_dataset and set(proposal.permittedAttributes) < properties
    activation = commands["activate_agreement"]
    assert (activation.agreementId, activation.revisionId) == (proposal.agreementId, proposal.revisionId)
    groups = json.loads(pilot.joinpath("people-groups.json").read_text(encoding="utf-8"))
    realm = json.loads(pilot.joinpath("keycloak-realm.json").read_text(encoding="utf-8"))
    assert {group["name"] for group in realm["groups"]} == set(groups)
    assert {group for user in realm["users"] for group in user["groups"]} == set(groups)
    AuthConfig.model_validate({"mode": "jwt", "issuers": [{"issuer": "https://people.example", "audience": "glineage",
                                                           "jwks": {"keys": []}, "groupClaim": "groups", "groups": groups}]})
    source, monitored = commands["register_source"], commands["register_scope"]
    example = json.loads(ROOT.joinpath("examples/pilot-auth.example.json").read_text(encoding="utf-8"))
    # A harvester sends and attests under a source of its own, which a pilot registers when it harvests.
    harvester = example["principals"].pop("REPLACE with the harvester client subject")
    assert harvester == {"permissions": ["ingest:write", "coverage:write"], "sourceId": "pilot-harvest"}
    assert {grant.get("sourceId") for grant in example["principals"].values()} - {None} == {source.sourceId}
    assert monitored.sourceId == source.sourceId
    checkpoint = CoverageCommand.model_validate(json.loads(pilot.joinpath("checkpoint.json").read_text(encoding="utf-8")))
    assert checkpoint.scopeId == monitored.scopeId
    for name in ("sample-event.json", "late-event.json"):
        event = json.loads(pilot.joinpath(name).read_text(encoding="utf-8"))
        validate_run_event(event)
        assert [event["job"]["namespace"]] == [item.namespace for item in source.jobScopes]
        assert [(item["namespace"], item["name"]) for item in event["inputs"]] == [
            (selector.namespace, selector.name) for selector in proposal.selectors]


def test_token_issuer_adds_a_provider_for_people_and_keeps_minting(tmp_path, monkeypatch):
    """M11 step 3: the pilot's auth file trusts a provider that signs people in, beside the pilot's own issuer."""
    issuer = _tool("token_issuer")
    people = "http://127.0.0.1:8080/realms/glineage-pilot"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwks = {"keys": [{**RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "people-1", "use": "sig", "alg": "RS256"}]}
    documents = {f"{people}/.well-known/openid-configuration": {"issuer": people, "jwks_uri": f"{people}/certs"},
                 f"{people}/certs": jwks}
    monkeypatch.setattr(issuer, "_fetch", lambda url: documents[url])

    def authenticator():
        return Authenticator(AuthConfig.model_validate_json((tmp_path / "auth.json").read_bytes()))

    issuer.init(tmp_path, "https://issuer.pilot.example", "glineage-pilot")
    issuer.add_people(tmp_path, people, "glineage", "glineage-ui", "Pilot sign-in",
                      ROOT / "examples" / "pilot" / "people-groups.json")
    config = json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))
    assert [entry["issuer"] for entry in config["issuers"]] == ["https://issuer.pilot.example", people]
    assert "principals" not in config and "issuer" not in config
    verifier = authenticator()
    assert verifier.authenticate(f"Bearer {issuer.token(tmp_path, 'pilot-producer', 1)[0]}").source_id == "pilot-source"
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    person = jwt.encode({"iss": people, "aud": "glineage", "sub": "a-person", "exp": expiry,
                         "groups": ["glineage-report-issuers"]}, key, algorithm="RS256", headers={"kid": "people-1"})
    assert verifier.authenticate(f"Bearer {person}").permissions == {"graph:read", "report:issue"}
    assert verifier.browser_sign_in == [{"issuer": people, "label": "Pilot sign-in", "clientId": "glineage-ui",
                                         "scope": "openid", "parameters": {}}]

    # Rotation and a second run both keep the other issuer as it was.
    earlier = f"Bearer {issuer.token(tmp_path, 'pilot-reader', 1)[0]}"
    issuer.rotate(tmp_path)
    issuer.add_people(tmp_path, people, "glineage", "glineage-ui", "Pilot sign-in",
                      ROOT / "examples" / "pilot" / "people-groups.json")
    rotated = authenticator()
    assert len(json.loads((tmp_path / "auth.json").read_text(encoding="utf-8"))["issuers"]) == 2
    with pytest.raises(ServiceError):
        rotated.authenticate(earlier)
    assert rotated.authenticate(f"Bearer {issuer.token(tmp_path, 'pilot-reader', 1)[0]}").subject == "pilot-reader"
    assert rotated.authenticate(f"Bearer {person}").subject == "a-person"
    documents[f"{people}/.well-known/openid-configuration"] = {"issuer": "http://elsewhere", "jwks_uri": f"{people}/certs"}
    with pytest.raises(issuer.IssuerError, match="calls itself"):
        issuer.add_people(tmp_path, people, "glineage", "glineage-ui", "Pilot sign-in",
                          ROOT / "examples" / "pilot" / "people-groups.json")


def test_pilot_check_names_unregistered_contracts_and_counts_evaluated_checks():
    """M11 step 3: the contract checks read a report preview."""
    check_pilot = _tool("check_pilot")
    agreement = {"agreementId": "orders", "revisionId": "v1", "activationReceiptId": str(uuid4())}
    report = {"classificationScale": {"labels": ["public", "internal"]}, "rows": [
        {"schemaChecks": [{"status": "unknown", "reasonCode": "contract_not_registered", "agreement": agreement,
                           "contractRef": {"type": "ODCS", "id": "orders", "version": "1.0.0"}}]},
        {"schemaChecks": [{"status": "drift", "agreement": agreement, "contractRef": {"type": "ODCS", "id": "crm"}}],
         "attributeChecks": [{"status": "unknown", "reasonCode": "no_column_evidence", "agreement": agreement}]},
        {},
    ]}

    class Response:
        status_code = 200

        def json(self):
            return report

    class Client:
        def post(self, path, headers, json):
            assert (path, json) == ("/api/v1/reports/preview", {"environment": "pilot"})
            return Response()

    results = []

    def check(name, passed, detail):
        results.append((name, passed, detail))
        return passed

    check_pilot._contract_checks(check, Client(), "t", "pilot")
    found = {name: (passed, detail) for name, passed, detail in results}
    assert found["classification list set"] == (True, ["public", "internal"])
    assert found["cited contracts registered"] == (False, ["ODCS orders"])
    assert found["contract check coverage"] == (True, {"edgesWithContractChecks": 2, "schemaEvaluated": 1,
                                                       "attributesEvaluated": 0,
                                                       "unknown": ["contract_not_registered", "no_column_evidence"]})
