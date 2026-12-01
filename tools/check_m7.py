"""Verify M7 contract registration and replay through the installed CLI and HTTP API in a disposable PostgreSQL schema.

The check covers AC-16, the contract part of AC-21 and AC-22, as docs/m7-contract-registry-plan.md describes them.
"""

import argparse
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_m1 import CASE, CONFORMANCE, LINEAGE, build_auth_file, running_service, test_schema
from check_m2 import cli, command_file
from check_m4 import require
from glineage.contract_adapters import contract_formats


REGISTRY = "/api/v1/registry/commands"
CONTRACTS = CONFORMANCE / "contracts"
ODCS_DOCUMENT = CONTRACTS / "odcs" / "customer-contract.odcs.yaml"
ODCS_PARSED = CONTRACTS / "odcs" / "customer-contract.parsed.json"
TEST_DOCUMENT = CONTRACTS / "glineage-test" / "customer-contract.json"
TEST_PARSED = CONTRACTS / "glineage-test" / "customer-contract.parsed.json"
CRM, BILLING = "store://crm", "app://billing"
# What the Airflow fixture reports reading. The ODCS contract's derived identity differs, so the agreement maps it.
OBSERVED = {"namespace": "postgresql://warehouse", "name": "crm.public.customer"}
CASE_PARTY = "conformance-team"
CASE_ENVIRONMENT = "conformance"
AGREEMENT = {
    "agreementId": "crm-billing", "revisionId": "v1", "providerId": CRM, "consumerId": BILLING,
    "purpose": "invoicing", "selectors": [OBSERVED], "validFrom": "2026-11-23T10:00:00Z",
    "contractRefs": [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0",
                      "datasets": [{"contractDataset": "customers", **OBSERVED}]}],
}


def digest(text):
    return "sha256:" + sha256(text.encode("utf-8")).hexdigest()


def text_of(path):
    return path.read_bytes().decode("utf-8")


def parsed_fixture(path):
    return json.loads(path.read_text(encoding="utf-8"))


def contract_command(directory, identifier, **data):
    """A register_contract command file without document and mediaType. The CLI adds both from --document."""
    return command_file(directory, "register_contract",
                        {"providerId": CRM, "id": "crm-customer", "version": "2.1.0", **data}, identifier)


def document_file(directory, name, text):
    path = directory / name
    path.write_bytes(text.encode("utf-8"))
    return str(path)


def post(client, headers, kind, command_id, data):
    return client.post(REGISTRY, headers=headers, json={"version": 1, "kind": kind, "commandId": command_id, "data": data})


def preview(run_cli, report_end, checkpoint):
    return run_cli("reader", "report", "preview", "--at", report_end, "--environment", "production",
                   "--min-checkpoint", str(checkpoint))


# What a registration informs without raising a finding: schema checks from M8, and classification from M9.
INFORMED_ROW = ("schemaChecks", "classification")
INFORMED_REPORT = ("checkpoint", "classificationScale", "offListLabels")


def without_checkpoint(report):
    """A report's content without the checkpoint a registration advances, or what the registration informs."""
    rows = [{key: value for key, value in row.items() if key not in INFORMED_ROW} for row in report["rows"]]
    return {**{key: value for key, value in report.items() if key not in INFORMED_REPORT}, "rows": rows}


def setup(client, headers, run_cli, directory, report_end):
    """Register the fixture's endpoints and source, an agreement that maps the contract's dataset, and the run."""
    for step in json.loads(CASE.read_text())["steps"]:
        if step["op"] == "registry":
            client.post(REGISTRY, json=step["payload"], headers=headers["operator"]).raise_for_status()
    # The mapping is accepted before the contract is registered. It is checked against a version once one exists.
    run_cli("provider", "agreement", "propose", command_file(directory, "propose_agreement", AGREEMENT, "propose-crm-billing"))
    run_cli("provider", "agreement", "activate", command_file(directory, "activate_agreement", {
        "agreementId": "crm-billing", "revisionId": "v1", "effectiveAt": "2026-11-23T10:30:00Z",
    }, "activate-crm-billing"))
    for event in json.loads(CONFORMANCE.joinpath("airflow-run.json").read_text()):
        receipt = client.post(LINEAGE, headers=headers["producer"], json=event).raise_for_status().json()
    issued = run_cli("issuer", "report", "issue", "--at", report_end, "--environment", "production",
                     "--min-checkpoint", str(receipt["checkpoint"]))
    report = run_cli("reader", "report", "show", issued["reportId"])
    require([row["primary"] for row in report["rows"]] == ["governed_flow"],
            "The agreement must govern the fixture's flow before any contract is registered")
    return report, preview(run_cli, report_end, receipt["checkpoint"])


def register_odcs(run_cli, directory):
    """AC-16: register an ODCS version, retry it, and refuse changed content and a digest that does not match."""
    odcs = text_of(ODCS_DOCUMENT)
    command = contract_command(directory, "crm-customer-2.1.0", type="ODCS", digest=digest(odcs))
    receipt = run_cli("provider", "contract", "register", command, "--document", str(ODCS_DOCUMENT))
    require((receipt["resourceId"], receipt["revisionId"]) == ("crm-customer", "2.1.0"),
            "The receipt must name the contract ID and version")
    require(run_cli("provider", "contract", "register", command, "--document", str(ODCS_DOCUMENT)) == receipt,
            "A retry must return the original receipt")
    rebuilt = contract_command(directory, "crm-customer-2.1.0-build-2", type="ODCS")
    require(run_cli("provider", "contract", "register", rebuilt, "--document", str(ODCS_DOCUMENT)) == receipt,
            "The same document under a new command ID must return the original receipt")

    changed = odcs.replace("\ndomain: crm\n", "\ndomain: sales\n")
    require(changed != odcs, "The conformance contract no longer has the line this check edits")
    edited = document_file(directory, "edited.odcs.yaml", changed)
    conflict = run_cli("provider", "contract", "register", contract_command(directory, "crm-customer-2.1.0-edited", type="ODCS"),
                       "--document", edited, succeeds=False)
    require(conflict["code"] == "contract_version_conflict" and conflict["registeredDigest"] == digest(odcs),
            f"Changed content under a registered version must conflict: {conflict}")

    following = changed.replace("\nversion: 2.1.0\n", "\nversion: 2.2.0\n")
    require(following.count("\nversion: 2.2.0\n") == 1, "The conformance contract no longer has the version this check edits")
    next_version = document_file(directory, "next-version.odcs.yaml", following)
    stale = contract_command(directory, "crm-customer-2.2.0", type="ODCS", version="2.2.0", digest=digest(odcs))
    mismatch = run_cli("provider", "contract", "register", stale, "--document", next_version, succeeds=False)
    require(mismatch["code"] == "digest_mismatch"
            and (mismatch["declaredDigest"], mismatch["computedDigest"]) == (digest(odcs), digest(following)),
            f"A declared digest that does not match must be refused with both values: {mismatch}")

    # A refusal stores nothing, so the corrected file can reuse the command ID.
    corrected = contract_command(directory, "crm-customer-2.2.0", type="ODCS", version="2.2.0", digest=digest(following))
    forbidden = run_cli("billing-steward", "contract", "register", corrected, "--document", next_version, succeeds=False)
    require(forbidden["code"] == "agreement_party_forbidden", f"Only the provider's party may register: {forbidden}")
    second = run_cli("provider", "contract", "register", corrected, "--document", next_version)
    require(second["revisionId"] == "2.2.0" and second["checkpoint"] > receipt["checkpoint"],
            "The corrected registration must record a new version")

    page = run_cli("reader", "contract", "show", "--provider", CRM, "--type", "ODCS",
                   "--min-checkpoint", str(second["checkpoint"]))
    versions = {item["version"]: item for item in page["items"]}
    expected = parsed_fixture(ODCS_PARSED)
    require(sorted(versions) == ["2.1.0", "2.2.0"], f"Expected two registered versions, found {sorted(versions)}")
    require(versions["2.1.0"]["parsed"] == expected, "The ODCS adapter parsed the conformance contract differently")
    require(versions["2.2.0"]["parsed"] == {**expected, "contract": {"id": "crm-customer", "version": "2.2.0"}},
            "The new version must parse like the first, under its own version")
    stored = run_cli("maintainer", "operator", "contract-document", "--provider", CRM, "--type", "ODCS",
                     "--id", "crm-customer", "--version", "2.1.0")
    require(stored["document"] == odcs and stored["digest"] == digest(odcs) == versions["2.1.0"]["digest"],
            "The service must return the document exactly as registered")
    return second, versions["2.1.0"]


def check_mapping(run_cli, directory, registered):
    """Compare the contract's derived identities with what producers emit, and check a mapping against the version."""
    observations = run_cli("reader", "graph", "observations")["items"]
    observed = [item["edge"]["dataset"] for item in observations]
    require(observed == [OBSERVED], f"Expected one observation of the fixture's dataset, found {observed}")
    [customers] = [dataset for dataset in registered["parsed"]["datasets"] if dataset["name"] == "customers"]
    derived = [{"namespace": item["namespace"], "name": item["name"]} for item in customers["identities"]]
    require(OBSERVED not in derived, "The fixture should emit a name the contract cannot derive, so a mapping is needed")
    unknown = {**AGREEMENT, "agreementId": "crm-billing-orders", "contractRefs": [{
        "type": "ODCS", "id": "crm-customer", "version": "2.1.0", "datasets": [{"contractDataset": "orders", **OBSERVED}],
    }]}
    refused = run_cli("provider", "agreement", "propose",
                      command_file(directory, "propose_agreement", unknown, "propose-crm-billing-orders"), succeeds=False)
    require(refused["code"] == "unknown_contract_dataset"
            and refused["path"] == "/data/contractRefs/0/datasets/0/contractDataset",
            f"A mapping to a dataset the registered version lacks must be refused: {refused}")
    return derived


def register_test_format(run_cli, directory):
    """AC-22: a document in the test format registers through its own adapter and the same command."""
    text = text_of(TEST_DOCUMENT)
    command = contract_command(directory, "crm-customer-2.1.0-test-format", type="GLINEAGE-TEST", digest=digest(text))
    receipt = run_cli("provider", "contract", "register", command, "--document", str(TEST_DOCUMENT))
    page = run_cli("reader", "contract", "show", "--provider", CRM, "--type", "GLINEAGE-TEST",
                   "--min-checkpoint", str(receipt["checkpoint"]))
    [item] = page["items"]
    require(item["parsed"] == parsed_fixture(TEST_PARSED) and item["mediaType"] == "application/json",
            "The test adapter parsed its conformance contract differently")
    return receipt


def interface_cases(client, headers, run_cli):
    """Send every adapter's interface cases through the service.

    Each valid document registers under a provider of its own, because two cases can share a contract ID and version.
    Each invalid document must be refused with its case's code and JSON pointer. A refusal stores nothing.
    """
    expected, counts, checkpoint = {}, {}, 0
    for folder in sorted(path for path in CONTRACTS.iterdir() if path.is_dir()):
        suite = json.loads(folder.joinpath("cases.json").read_text(encoding="utf-8"))
        contract_type = suite["contractType"]
        parsed = refused = 0
        for case in suite["cases"]:
            provider = f"store://conformance/{folder.name}/{case['id']}"
            data = {"providerId": provider, "type": contract_type, **case["contract"], "mediaType": case["mediaType"],
                    "document": text_of(folder / case["document"])}
            command_id = f"case-{folder.name}-{case['id']}"
            if "parsed" in case["expect"]:
                post(client, headers["operator"], "register_endpoint", f"endpoint-{folder.name}-{case['id']}", {
                    "endpointId": provider, "endpointType": "data_store", "environment": CASE_ENVIRONMENT,
                    "partyId": CASE_PARTY,
                }).raise_for_status()
                response = post(client, headers["conformance"], "register_contract", command_id, data)
                require(response.status_code == 201, f"{contract_type} case {case['id']} was refused: {response.text}")
                checkpoint = response.json()["checkpoint"]
                expected[provider] = parsed_fixture(folder / case["expect"]["parsed"])
                parsed += 1
                if parsed == 1:
                    # Interface rule: the document's own version must equal the command's.
                    other = post(client, headers["conformance"], "register_contract", command_id + "-mismatch",
                                 {**data, "version": "0.0.0-mismatch"})
                    body = other.json()
                    require(other.status_code == 422 and body["code"] == "contract_identity_mismatch"
                            and (body["path"], body["documentValue"]) == ("/data/version", case["contract"]["version"]),
                            f"{contract_type} must refuse a version that differs from the document: {other.text}")
                continue
            failure = case["expect"]["failure"]
            response = post(client, headers["conformance"], "register_contract", command_id, data)
            body = response.json()
            require(response.status_code == 422 and body["code"] == failure["code"] and body["path"] == "/data/document"
                    and body.get("documentPath") == failure["pointer"],
                    f"{contract_type} case {case['id']} expected {failure}, received {response.status_code} {body}")
            refused += 1
        counts[contract_type] = (parsed, refused)

    listing = run_cli("reader", "contract", "show", "--min-checkpoint", str(checkpoint))
    require("cursor" not in listing, "The check expects every registered version on one page")
    received = {item["providerId"]: item["parsed"] for item in listing["items"] if item["providerId"] in expected}
    require(received == expected, "A valid interface case parsed differently through the service")
    adapters = {item["type"]: item["adapter"] for item in contract_formats()}
    for item in listing["items"]:
        require(item["parsed"]["adapter"] == adapters[item["type"]] and item["parsed"]["format"]["type"] == item["type"],
                f"Every parsed record must name the adapter and version that produced it: {item['parsed']['adapter']}")
    return counts


def retained(run_cli):
    """Everything about registered contracts that replay must reproduce: the listing and every document."""
    listing = run_cli("reader", "contract", "show")
    documents = {
        (item["providerId"], item["type"], item["id"], item["version"]): run_cli(
            "maintainer", "operator", "contract-document", "--provider", item["providerId"], "--type", item["type"],
            "--id", item["id"], "--version", item["version"])
        for item in listing["items"]
    }
    return listing, documents


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    report_end = json.loads(CASE.read_text())["steps"][-1]["payload"]["reportEnd"]
    with test_schema(dsn) as schema, TemporaryDirectory(prefix="glineage-m7-") as temp:
        directory = Path(temp)
        auth_file = directory / "auth.json"
        headers = build_auth_file(auth_file, {
            "provider": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
            "billing-steward": {"permissions": ["contract:write"], "partyIds": ["billing-team"]},
            "conformance": {"permissions": ["contract:write"], "partyIds": [CASE_PARTY]},
            "issuer": {"permissions": ["report:issue"]},
            "maintainer": {"permissions": ["diagnostics:read", "evidence:retain", "projection:rebuild"]},
        })
        # The test format is enabled only here and in the conformance suite, never by default.
        server = partial(running_service, schema, auth_file, directory / "uvicorn.log",
                         settings={"GLINEAGE_CONTRACT_ADAPTERS": "ODCS,GLINEAGE-TEST"})

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            issued, baseline = setup(client, headers, run_cli, directory, report_end)

            scene("1. Register an ODCS contract, retry it, and refuse changes (AC-16)")
            latest, registered = register_odcs(run_cli, directory)
            print("   crm-customer 2.1.0   Registered. A retry and a rebuilt CI command returned the same receipt.")
            print("   Edited 2.1.0         Refused: contract_version_conflict. A change needs a new version.")
            print("   2.2.0                Refused for a stale digest and for another party, then registered.")
            after = preview(run_cli, report_end, latest["checkpoint"])
            require(without_checkpoint(after) == without_checkpoint(baseline), "Registering a contract changed a finding")
            require([check["reasonCode"] for row in after["rows"] for check in row["schemaChecks"]] == ["no_schema_evidence"],
                    "The schema check must be unknown for want of a schema once the contract is registered")
            print("   The report's findings are unchanged. Registering a contract raises no finding.")

            scene("2. Join the contract to what producers emit")
            derived = check_mapping(run_cli, directory, registered)
            for identity in derived:
                print(f"   Derived    {identity['namespace']} / {identity['name']}")
            print(f"   Observed   {OBSERVED['namespace']} / {OBSERVED['name']}")
            print("   The agreement maps customers to the observed name. A mapping to an undefined dataset is refused.")

            scene("3. A second format passes the same interface (AC-22)")
            register_test_format(run_cli, directory)
            counts = interface_cases(client, headers, run_cli)
            for contract_type, (parsed, refused) in counts.items():
                print(f"   {contract_type:<14} {parsed} documents parsed as expected, {refused} refused with the expected code")
            print("   Every parsed record names the adapter and version that produced it.")

            scene("4. Parsed contracts survive raw reduction, rebuild and restart (AC-21)")
            listing, documents = retained(run_cli)
            current = preview(run_cli, report_end, listing["checkpoint"])
            require(without_checkpoint(current) == without_checkpoint(baseline), "Contract registrations changed a finding")
            reduced = run_cli("maintainer", "operator", "reduce-raw", "--before", "2099-01-01T00:00:00Z")
            # Only the two run events kept raw bodies. Registry commands, contracts among them, keep none.
            require(reduced["removed"] == 2, f"Raw reduction removed {reduced['removed']} bodies, not the two run events")
            rebuilt = run_cli("maintainer", "operator", "rebuild")
            require(rebuilt["matchesActive"] and rebuilt["checkpoint"] == listing["checkpoint"],
                    "The rebuilt projection differs from the active one")
            require(retained(run_cli) == (listing, documents), "Parsed contracts or documents changed after rebuild")
            require(preview(run_cli, report_end, listing["checkpoint"]) == current, "The report changed after rebuild")

        with server() as (client, _):
            run_cli = partial(cli, client, auth_file)
            require(retained(run_cli) == (listing, documents), "Parsed contracts or documents changed after restart")
            require(preview(run_cli, report_end, listing["checkpoint"]) == current, "The report changed after restart")
            require(run_cli("reader", "report", "show", issued["reportId"]) == issued,
                    "The report issued before any registration changed")
            print(f"   {len(listing['items'])} registered versions and their documents are unchanged at checkpoint "
                  f"{rebuilt['checkpoint']}.")
    print("\nM7 contract check passed. The temporary service, credentials and schema were removed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nCheck stopped.\n")
