import json

import pytest

from glineage import cli


@pytest.fixture
def auth_file(tmp_path):
    file = tmp_path / "auth.json"
    file.write_text(json.dumps({
        "mode": "development", "principals": {"provider": {}, "reader": {}},
        "tokens": {"test-provider-token-for-cli-only": "provider", "test-reader-token-for-cli-only": "reader"},
    }))
    return file


def test_cli_selects_explicit_local_principal(auth_file, monkeypatch, capsys):
    monkeypatch.setenv("GLINEAGE_TOKEN", "supplied-for-another-principal")

    def request(url, token, method, path, raw, wait, *, local_auth):
        assert url == "http://127.0.0.1:8000"
        assert token == "test-provider-token-for-cli-only"
        assert method == "GET" and path == "/api/v1/agreements/example"
        assert local_auth is True
        return 200, {"agreementId": "example"}

    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", "http://127.0.0.1:8000", "--auth-file", str(auth_file), "--principal", "provider",
                     "agreement", "show", "example"]) == 0
    assert "test-provider-token" not in capsys.readouterr().out


@pytest.mark.parametrize("base", ["http://localhost:8088", "http://[::1]:8088"])
def test_cli_accepts_named_loopback_hosts_for_local_credentials(base, auth_file, monkeypatch):
    def request(url, token, method, path, raw, wait, *, local_auth):
        assert url == base and token == "test-reader-token-for-cli-only" and local_auth is True
        return 200, {"agreementId": "example"}

    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", base, "--auth-file", str(auth_file), "--principal", "reader",
                     "agreement", "show", "example"]) == 0


def test_cli_preserves_environment_token_for_other_services(monkeypatch):
    monkeypatch.setenv("GLINEAGE_TOKEN", "test-environment-token")

    def request(url, token, method, path, raw, wait, *, local_auth):
        assert url == "https://example.org"
        assert token == "test-environment-token"
        assert not local_auth
        return 200, {"agreementId": "example"}

    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", "https://example.org", "agreement", "show", "example"]) == 0


@pytest.mark.parametrize("flags,message", [
    ([], "Set GLINEAGE_TOKEN"),
    (["--principal", "provider"], "Use --auth-file and --principal together"),
    (["--auth-file", "missing.json", "--principal", "provider"], "only to a loopback URL"),
])
def test_cli_rejects_missing_or_remote_development_credentials(flags, message, monkeypatch, capsys):
    monkeypatch.delenv("GLINEAGE_TOKEN", raising=False)
    assert cli.main(["--url", "https://example.org", *flags, "agreement", "show", "example"]) == 1
    assert message in capsys.readouterr().err


def test_report_display_shows_inactivity_watermark_and_population(capsys):
    cli._show({
        "reportEnd": "2026-11-23T12:00:00Z", "checkpoint": 10,
        "coverage": {"lowEdgeCoverage": True, "endpoints": {"total": 0},
                     "edges": {"total": 2, "instrumented": 1, "silent": 0, "unobserved": 1}},
        "rows": [{"edge": {"providerId": "store://crm", "consumerId": "app://billing",
                           "dataset": {"namespace": "warehouse", "name": "customers"}},
                  "primary": "dormant_agreement",
                  "findingDetails": [{"code": "dormant_agreement", "reason": "Evidence supports inactivity"}],
                  "coverage": {"through": "2026-11-23T11:00:00Z",
                               "pending": {"start": "2026-11-23T11:00:00Z", "end": "2026-11-23T12:00:00Z"}}}],
    })
    output = capsys.readouterr().out
    assert "Endpoints  coverage unavailable" in output
    assert "1/2 instrumented" in output and "low coverage" in output
    assert "Evidence supports inactivity" in output
    assert "Coverage complete through 2026-11-23T11:00:00Z" in output
    assert "Coverage pending from 2026-11-23T11:00:00Z to 2026-11-23T12:00:00Z" in output


AGREEMENT = {"agreementId": "crm-billing", "revisionId": "v1", "activationReceiptId": "b8db7701-1b0e-4bff-8d10-80468e5b51f4"}
CONTRACT = {"type": "ODCS", "id": "crm-customer", "version": "2.1.0"}


def test_report_display_shows_each_check_that_is_not_clean(capsys):
    def schema(status, **fields):
        return {"status": status, "agreement": AGREEMENT, "eventTime": "2026-11-23T11:00:00Z", "contractRef": CONTRACT,
                **fields}

    def attributes(status, **fields):
        return {"status": status, "agreement": AGREEMENT, "eventTime": "2026-11-23T11:30:00Z", **fields}

    cli._show({
        "reportEnd": "2026-11-23T12:00:00Z", "checkpoint": 12,
        "rows": [{"edge": {"providerId": "store://crm", "consumerId": "app://billing",
                           "dataset": {"namespace": "postgres://crm-db:5432", "name": "crm.public.customer"}},
                  "primary": "out_of_scope_attributes",
                  "findingDetails": [{"code": "out_of_scope_attributes", "reason": "An observation shows attributes"}],
                  "schemaChecks": [
                      schema("drift", contract=CONTRACT, missing=[["email"], ["orders", "[]", "total"]],
                             retyped=[{"path": ["customer_id"], "expected": "bigint", "observed": "text"}]),
                      schema("conforms", contract=CONTRACT, added=[["loyalty_tier"]], typeUnchecked=[["address"]]),
                      schema("conforms", contract=CONTRACT, typeUnchecked=[["address"]]),
                      schema("unknown", contractRef={"type": "ODCS", "id": "crm-orders",
                                                     "versionRange": {"min": "1.0.0", "max": "1.9.0"}},
                             reasonCode="contract_not_registered"),
                  ],
                  "attributeChecks": [
                      attributes("out_of_scope", basis="columnLineage", attributes=[{"name": "email"}],
                                 outOfScope=["email", "address.postcode"]),
                      attributes("out_of_scope", basis="inputSchema", attributes=[{"name": "phone"}], outOfScope=["phone"]),
                      attributes("unknown", reasonCode="no_column_evidence"),
                      attributes("permitted", basis="columnLineage", attributes=[{"name": "customer_id"}]),
                  ]}],
    })
    lines = capsys.readouterr().out.splitlines()
    assert lines[-7:] == [
        "  An observation shows attributes",
        "  Schema drift at 2026-11-23T11:00:00Z against ODCS crm-customer 2.1.0: missing email, orders[].total; "
        "customer_id bigint → text",
        "  Schema conforms at 2026-11-23T11:00:00Z against ODCS crm-customer 2.1.0: added loyalty_tier",
        "  Schema unknown at 2026-11-23T11:00:00Z for ODCS crm-orders 1.0.0 to 1.9.0: contract not registered",
        "  Attributes outside the permitted list at 2026-11-23T11:30:00Z: email, address.postcode (from column lineage)",
        "  Attributes outside the permitted list at 2026-11-23T11:30:00Z: phone (from input schema)",
        "  Attributes unknown at 2026-11-23T11:30:00Z: no column evidence",
    ]


REPORT_ID = "b8db7701-1b0e-4bff-8d10-80468e5b51f4"


@pytest.mark.parametrize("arguments,request_line", [
    (["preview"], ("POST", "/api/v1/reports/preview?finding=out_of_scope_attributes")),
    (["show", REPORT_ID], ("GET", f"/api/v1/reports/{REPORT_ID}?finding=out_of_scope_attributes")),
], ids=["preview", "show"])
def test_reports_filter_by_the_out_of_scope_attributes_finding(auth_file, monkeypatch, arguments, request_line):
    sent = []

    def request(url, token, method, target, raw, wait, *, local_auth):
        sent.append((method, target))
        return 200, {"reportEnd": "2026-11-23T12:00:00Z", "checkpoint": 1, "rows": []}

    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", "http://127.0.0.1:8000", "--auth-file", str(auth_file), "--principal", "reader",
                     "report", *arguments, "--finding", "out_of_scope_attributes"]) == 0
    assert sent == [request_line]


def _row(dataset, classification, **fields):
    return {"edge": {"providerId": "store://crm", "consumerId": "app://billing",
                     "dataset": {"namespace": "postgres://crm-db:5432", "name": dataset}},
            "primary": "undeclared_flow", "classification": classification,
            "findingDetails": [{"code": "undeclared_flow", "reason": "No covering agreement"}], **fields}


def test_report_display_shows_each_rows_classification_and_claims_that_do_not_match(capsys):
    def claim(status, label, **checked):
        return {"eventTime": "2026-11-23T11:00:00Z", "runId": "b8db7701-1b0e-4bff-8d10-80468e5b51f4", "label": label,
                "receiptId": "b8db7701-1b0e-4bff-8d10-80468e5b51f4", "status": status, **checked}

    cli._show({"reportEnd": "2026-11-23T12:00:00Z", "checkpoint": 9, "rows": [
        _row("crm.public.orders", {"label": "PII", "rank": 5, "onList": False, "source": "contract"}),
        _row("crm.public.customer", {"label": "confidential", "rank": 3, "onList": True, "source": "override"},
             classificationClaims=[claim("differs", "public", classification="confidential"),
                                   claim("matches", "Confidential", classification="confidential")]),
        _row("crm.public.notes", {"rank": 0, "source": "none"}, classificationClaims=[claim("unverifiable", "internal")]),
        # A report issued before M9 has no classification.
        {key: value for key, value in _row("crm.public.legacy", {}).items() if key != "classification"},
    ]})
    lines = capsys.readouterr().out.splitlines()
    assert lines[1:] == [
        "store://crm → app://billing  postgres://crm-db:5432 / crm.public.orders  undeclared_flow · PII (off the list)",
        "  No covering agreement",
        "store://crm → app://billing  postgres://crm-db:5432 / crm.public.customer  undeclared_flow · confidential",
        "  No covering agreement",
        "  Classification claim at 2026-11-23T11:00:00Z: public, but the dataset is classified confidential",
        "store://crm → app://billing  postgres://crm-db:5432 / crm.public.notes  undeclared_flow · unclassified",
        "  No covering agreement",
        "  Classification claim at 2026-11-23T11:00:00Z: internal, which can't be checked: the dataset is unclassified",
        "store://crm → app://billing  postgres://crm-db:5432 / crm.public.legacy  undeclared_flow",
        "  No covering agreement",
    ]


def test_classification_show_prints_the_classification_its_sources_and_its_overrides(capsys):
    provenance = {"receiptId": "b8db7701-1b0e-4bff-8d10-80468e5b51f4", "checkpoint": 4, "subject": "governance"}
    cli._show({
        "checkpoint": 7, "providerId": "store://crm",
        "dataset": {"namespace": "postgres://crm-db:5432", "name": "crm.public.customer"},
        "classification": {
            "label": "confidential", "rank": 3, "onList": True, "source": "override",
            "override": {"classification": "confidential", "reason": "Emails are hashed", **provenance,
                         "receivedAt": "2026-11-23T10:00:00Z"},
            "contracts": [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0", "receiptId": provenance["receiptId"],
                           "dataset": "customers", "join": "derived", "label": "restricted",
                           "properties": [["email"], ["address", "postcode"]]},
                          {"type": "ODCS", "id": "crm-notes", "version": "1.0.0", "receiptId": provenance["receiptId"],
                           "dataset": "notes", "join": "mapping"}],
        },
        "overrides": [{"classification": "public", "reason": "First look", **provenance, "receivedAt": "2026-11-23T09:00:00Z"},
                      {"classification": None, "reason": "Withdrawn", **provenance, "receivedAt": "2026-11-23T09:30:00Z"}],
        "scale": {"labels": ["public", "internal", "confidential", "restricted"], "reason": "Policy", **provenance,
                  "receivedAt": "2026-11-23T08:00:00Z"},
    })
    assert capsys.readouterr().out.splitlines() == [
        "Classification of postgres://crm-db:5432 / crm.public.customer from store://crm at checkpoint 7",
        "  confidential, rank 3, from the override set by governance: Emails are hashed",
        "  Contract ODCS crm-customer 2.1.0 · customers (derived): restricted on email, address.postcode",
        "  Contract ODCS crm-notes 1.0.0 · notes (mapping): no label",
        "  Override at 2026-11-23T09:00:00Z by governance: public · First look",
        "  Override at 2026-11-23T09:30:00Z by governance: cleared · Withdrawn",
        "  List, lowest first: public, internal, confidential, restricted",
    ]


@pytest.mark.parametrize("arguments,kind", [(["classification", "set"], "set_dataset_classification"),
                                            (["classification", "scale", "set"], "set_classification_scale")])
def test_classification_commands_send_their_command_file(auth_file, tmp_path, monkeypatch, arguments, kind):
    sent = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        sent.append((method, path, json.loads(raw)["kind"]))
        return 201, {"receiptId": "b8db7701-1b0e-4bff-8d10-80468e5b51f4", "checkpoint": 3}

    command = tmp_path / "command.json"
    command.write_text(json.dumps({"version": 1, "commandId": "classify-1", "kind": kind, "data": {}}))
    monkeypatch.setattr(cli, "_call", request)
    base = ["--url", "http://127.0.0.1:8000", "--auth-file", str(auth_file), "--principal", "provider"]
    assert cli.main([*base, *arguments, str(command)]) == 0
    assert sent == [("POST", "/api/v1/registry/commands", kind)]
    other = "set_classification_scale" if kind == "set_dataset_classification" else "set_dataset_classification"
    command.write_text(json.dumps({"version": 1, "commandId": "classify-2", "kind": other, "data": {}}))
    assert cli.main([*base, *arguments, str(command)]) == 1


def test_classification_show_asks_for_one_dataset(auth_file, monkeypatch):
    sent = []

    def request(url, token, method, path, raw, wait, *, local_auth):
        sent.append((method, path))
        return 200, {}

    monkeypatch.setattr(cli, "_call", request)
    assert cli.main(["--url", "http://127.0.0.1:8000", "--auth-file", str(auth_file), "--principal", "reader", "--json",
                     "classification", "show", "--provider", "store://crm", "--namespace", "postgres://crm-db:5432",
                     "--name", "crm.public.customer", "--min-checkpoint", "4"]) == 0
    assert sent == [("GET", "/api/v1/classifications?providerId=store%3A%2F%2Fcrm&namespace=postgres%3A%2F%2Fcrm-db%3A5432"
                            "&name=crm.public.customer&minCheckpoint=4")]
