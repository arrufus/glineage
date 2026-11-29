"""M7 step 2: contract registration, its digest, provider authority, retries and conflicts (AC-16).

These tests register documents in the GLINEAGE-TEST format. The ODCS adapter arrives in step 4 and passes the same
interface tests, so the registration rules here apply to it unchanged.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest

from conftest import CONFORMANCE
from glineage.projection import project_batch, rebuild_projection
from test_api_and_conformance import _component_validator
from test_m1_service import REGISTRY, Harness, authentication, endpoint, headers
from test_m2_service import command


pytestmark = pytest.mark.integration
FIXTURES = CONFORMANCE / "contracts" / "glineage-test"
DOCUMENT = FIXTURES.joinpath("customer-contract.json").read_bytes().decode("utf-8")
PARSED = json.loads(FIXTURES.joinpath("customer-contract.parsed.json").read_text(encoding="utf-8"))
PROVIDER = "store://crm"


def digest(text):
    return "sha256:" + sha256(text.encode("utf-8")).hexdigest()


def revised(**changes):
    """The customer contract with some top-level fields changed, as a new document."""
    return json.dumps({**json.loads(DOCUMENT), **changes}, indent=2) + "\n"


def registration(document=DOCUMENT, **changes):
    return {"providerId": PROVIDER, "type": "GLINEAGE-TEST", "id": "crm-customer", "version": "2.1.0",
            "mediaType": "application/json", "document": document, **changes}


def post(service, data, actor="steward", command_id=None):
    # ASCII escapes let a test send text, such as a lone surrogate, that has no UTF-8 encoding.
    body = json.dumps(command("register_contract", data, command_id), ensure_ascii=True).encode("ascii")
    return service.client.post(REGISTRY, content=body, headers={**headers(actor), "Content-Type": "application/json"})


def ledger(service):
    with psycopg.connect(service.dsn, row_factory=dict_row) as connection:
        head = connection.execute("SELECT position FROM ledger_head").fetchone()["position"]
        entries = connection.execute(
            "SELECT position, payload FROM ledger_entry WHERE kind = 'register_contract' ORDER BY position").fetchall()
        documents = connection.execute("SELECT * FROM contract_document ORDER BY position").fetchall()
    return head, entries, documents


@pytest.fixture
def service(empty_schema):
    auth = authentication({
        "steward": {"permissions": ["contract:write", "graph:read"], "partyIds": ["crm-team"]},
        "unrelated": {"permissions": ["contract:write"], "partyIds": ["other-team"]},
        "agreements-only": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    })
    harness = Harness(empty_schema, auth, contract_adapters=("GLINEAGE-TEST",))
    with TestClient(harness.app) as client:
        harness.client = client
        harness.register("register_endpoint", endpoint(PROVIDER, partyId="crm-team"))
        harness.advance()
        yield harness


def test_a_registration_stores_the_document_its_digest_and_the_parsed_record(service, openapi_contract):
    sent = command("register_contract", registration(), "crm-customer-2.1.0")
    _component_validator(openapi_contract, "RegistryCommand").validate(sent)
    response = service.request("POST", REGISTRY, "steward", json=sent)
    assert response.status_code == 201, response.text
    receipt = response.json()
    _component_validator(openapi_contract, "Receipt").validate(receipt)
    assert (receipt["resourceId"], receipt["revisionId"]) == ("crm-customer", "2.1.0")

    head, entries, documents = ledger(service)
    [entry] = entries
    payload = entry["payload"]
    assert entry["position"] == receipt["checkpoint"] == head
    assert payload["command"] == sent and payload["command"]["data"]["document"] == DOCUMENT
    assert payload["data"] == {**{key: value for key, value in registration().items() if key != "document"},
                               "digest": digest(DOCUMENT)}
    assert payload["parsed"] == PARSED and payload["authorizedParties"] == ["crm-team"]
    [stored] = documents
    assert {key: stored[key] for key in ("provider_id", "contract_type", "contract_id", "contract_version", "digest")} == {
        "provider_id": PROVIDER, "contract_type": "GLINEAGE-TEST", "contract_id": "crm-customer",
        "contract_version": "2.1.0", "digest": digest(DOCUMENT)}
    with psycopg.connect(service.dsn) as connection:
        # Registry commands keep no raw body, so raw reduction cannot remove a registered document.
        assert connection.execute("SELECT count(*) FROM raw_submission").fetchone() == (0,)


def test_ac16_retry_returns_the_original_receipt_and_changes_are_refused(service, openapi_contract):
    error_schema = _component_validator(openapi_contract, "Error")
    first = post(service, registration(), command_id="crm-customer-2.1.0")
    assert first.status_code == 201, first.text

    retry = post(service, registration(), command_id="crm-customer-2.1.0")
    assert (retry.status_code, retry.json()) == (200, first.json())

    changed = revised(datasets=[])
    conflict = post(service, registration(changed), command_id="crm-customer-2.1.0-edited")
    assert conflict.status_code == 409
    error_schema.validate(conflict.json())
    assert conflict.json()["code"] == "contract_version_conflict"
    assert conflict.json()["registeredDigest"] == digest(DOCUMENT) and conflict.json()["path"] == "/data/document"

    reused = post(service, registration(changed), command_id="crm-customer-2.1.0")
    assert (reused.status_code, reused.json()["code"]) == (409, "command_conflict")

    following = revised(version="2.2.0")
    mismatch = post(service, registration(following, version="2.2.0", digest=digest(DOCUMENT)))
    assert mismatch.status_code == 422
    error_schema.validate(mismatch.json())
    assert mismatch.json()["code"] == "digest_mismatch" and mismatch.json()["path"] == "/data/digest"
    assert (mismatch.json()["declaredDigest"], mismatch.json()["computedDigest"]) == (digest(DOCUMENT), digest(following))

    declared = post(service, registration(following, version="2.2.0", digest=digest(following)))
    assert declared.status_code == 201, declared.text
    head, entries, documents = ledger(service)
    assert [item["contract_version"] for item in documents] == ["2.1.0", "2.2.0"]
    assert [item["position"] for item in entries] == [first.json()["checkpoint"], declared.json()["checkpoint"]] \
        and head == declared.json()["checkpoint"]


def test_the_same_document_under_a_new_command_id_returns_the_original_receipt(service):
    first = post(service, registration(), command_id="build-41")
    again = post(service, registration(digest=digest(DOCUMENT)), command_id="build-42")
    assert first.status_code == 201 and again.status_code == 200
    assert again.json() == first.json()
    head, entries, _ = ledger(service)
    assert head == first.json()["checkpoint"] and len(entries) == 1


@pytest.mark.parametrize("actor,status,code", [
    ("unrelated", 403, "agreement_party_forbidden"),
    ("agreements-only", 403, "forbidden"),
    ("operator", 403, "forbidden"),
    ("reader", 403, "forbidden"),
])
def test_only_the_providers_party_with_contract_write_may_register(service, actor, status, code):
    before = ledger(service)
    response = post(service, registration(), actor=actor)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert ledger(service) == before


def test_a_registration_for_an_unregistered_provider_is_refused(service):
    response = post(service, registration(providerId="store://unknown"))
    assert (response.status_code, response.json()["code"]) == (422, "unknown_endpoint")


@pytest.mark.parametrize("data,code,path,detail", [
    (registration(type="ODCS"), "unsupported_contract_type", "/data/type", {}),
    (registration(FIXTURES.joinpath("property-without-name.json").read_text(encoding="utf-8")),
     "contract_invalid", "/data/document", {"documentPath": "/datasets/0/properties/0"}),
    (registration(FIXTURES.joinpath("unreadable.json").read_text(encoding="utf-8")),
     "contract_unreadable", "/data/document", {}),
    (registration(version="2.2.0"), "contract_identity_mismatch", "/data/version",
     {"documentValue": "2.1.0", "commandValue": "2.2.0"}),
    (registration(id="crm-account"), "contract_identity_mismatch", "/data/id",
     {"documentValue": "crm-customer", "commandValue": "crm-account"}),
    (registration(mediaType="application/yaml"), "contract_unreadable", "/data/mediaType", {}),
], ids=["unknown-type", "invalid", "unreadable", "other-version", "other-contract", "media-type"])
def test_a_document_the_adapter_refuses_is_not_stored(service, openapi_contract, data, code, path, detail):
    before = ledger(service)
    response = post(service, data)
    assert response.status_code == 422, response.text
    body = response.json()
    _component_validator(openapi_contract, "Error").validate(body)
    assert (body["code"], body["path"]) == (code, path) and body["message"]
    assert {key: body[key] for key in detail} == detail
    assert ("documentPath" in body) == ("documentPath" in detail)
    assert ledger(service) == before


@pytest.mark.parametrize("change,path", [
    ({"document": "{\"id\": \"crm\u0000customer\"}"}, "/data/document"),
    ({"document": "\ud800"}, "/data/document"),
    ({"document": ""}, "/data/document"),
    ({"digest": "sha256:" + "A" * 64}, "/data/digest"),
    ({"mediaType": "text/yaml"}, "/data/mediaType"),
    ({"location": "https://contracts.example.com/crm-customer.json"}, "/data/location"),
], ids=["null-character", "lone-surrogate", "empty", "digest-format", "media-type", "location"])
def test_a_command_the_ledger_cannot_store_is_refused(service, change, path):
    before = ledger(service)
    response = post(service, registration(**change))
    assert (response.status_code, response.json()["code"], response.json()["path"]) == (422, "invalid_request", path)
    assert ledger(service) == before


def test_a_registration_over_the_payload_limit_is_refused(service):
    response = post(service, registration("x" * (2 * 1024 * 1024)))
    assert (response.status_code, response.json()["code"]) == (413, "payload_too_large")


def test_a_registration_is_not_readable_as_evidence(service):
    receipt = post(service, registration()).json()
    response = service.request("GET", f"/api/v1/evidence/{receipt['receiptId']}", "reader")
    assert (response.status_code, response.json()["code"]) == (404, "evidence_not_found")


def test_projection_and_rebuild_pass_over_registrations(service):
    receipt = post(service, registration()).json()
    while project_batch(service.store):
        pass
    rebuilt = rebuild_projection(service.store)
    assert rebuilt["checkpoint"] == receipt["checkpoint"] and rebuilt["matchesActive"] is True


def test_concurrent_registrations_of_one_version_keep_one_document(service):
    documents = [DOCUMENT, revised(datasets=[])]
    with ThreadPoolExecutor(max_workers=2) as workers:
        answers = list(workers.map(lambda text: post(service, registration(text)), documents))
    assert sorted(item.status_code for item in answers) == [201, 409]
    winner = next(item for item in answers if item.status_code == 201).json()
    conflict = next(item for item in answers if item.status_code == 409).json()
    _, entries, [stored] = ledger(service)
    assert conflict["registeredDigest"] == stored["digest"] and stored["position"] == winner["checkpoint"]
    assert len(entries) == 1
