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
