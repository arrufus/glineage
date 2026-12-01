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
