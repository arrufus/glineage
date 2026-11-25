from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
import pytest

from glineage.auth import AuthConfig, Authenticator
from glineage.models import Instant, ServiceError


@pytest.fixture(scope="module")
def issuer():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    key.update(kid="issuer-key", alg="RS256", use="sig")
    auth = Authenticator(AuthConfig.model_validate({
        "mode": "jwt", "issuer": "https://issuer.example", "audience": "glineage",
        "jwks": {"keys": [key]},
        "principals": {"producer": {"permissions": ["ingest:write"], "sourceId": "source-1"}},
    }))
    return private, auth


def signed_token(private, changes=None, kid="issuer-key", algorithm="RS256"):
    claims = {"sub": "producer", "iss": "https://issuer.example", "aud": "glineage",
              "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    claims.update(changes or {})
    return jwt.encode(claims, private, algorithm=algorithm, headers={"kid": kid})


def test_enterprise_token_uses_configured_subject_grants(issuer):
    private, auth = issuer
    token = signed_token(private, {"permissions": ["graph:read"], "sourceId": "untrusted-claim"})
    actor = auth.require("bEaReR " + token, "ingest:write")
    assert actor.source_id == "source-1"
    with pytest.raises(ServiceError) as denied:
        auth.require("Bearer " + token, "graph:read")
    assert denied.value.status == 403


@pytest.mark.parametrize("claims,expected", [({"iss": "https://other.example"}, 401), ({"aud": "wrong"}, 401),
                                              ({"exp": 1}, 401), ({"sub": "unknown"}, 403)])
def test_issuer_token_enforces_claims(issuer, claims, expected):
    private, auth = issuer
    with pytest.raises(ServiceError) as denied:
        auth.require("Bearer " + signed_token(private, claims), "ingest:write")
    assert denied.value.status == expected


@pytest.mark.parametrize("failure", ["key", "algorithm", "signature"])
def test_issuer_token_enforces_signing_key_and_algorithm(issuer, failure):
    private, auth = issuer
    if failure == "key":
        token = signed_token(private, kid="unknown-key")
    elif failure == "algorithm":
        token = signed_token("x" * 32, algorithm="HS256")
    else:
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = signed_token(other)
    with pytest.raises(ServiceError) as denied:
        auth.require("Bearer " + token, "ingest:write")
    assert denied.value.status == 401


def test_local_credentials_require_an_explicit_opt_in(tmp_path, monkeypatch):
    from glineage.api import ConfigurationError, from_env

    auth_file = tmp_path / "auth.json"
    auth_file.write_text('{"mode":"development","principals":{"reader":{"permissions":["graph:read"]}},'
                         '"tokens":{"fixture-reader-token-at-least-24":"reader"}}')
    monkeypatch.setenv("GLINEAGE_DSN", "postgresql://example.invalid/test")
    monkeypatch.setenv("GLINEAGE_AUTH_FILE", str(auth_file))
    monkeypatch.delenv("GLINEAGE_ENABLE_DEV_TOKENS", raising=False)
    with pytest.raises(ConfigurationError, match="GLINEAGE_ENABLE_DEV_TOKENS"):
        from_env()


def test_utc_normalization_preserves_precision_and_order():
    first = Instant.parse("1969-12-31T18:59:59.100000001-05:00")
    assert first.isoformat() == "1969-12-31T23:59:59.100000001Z"
    assert first == Instant.parse("1969-12-31T23:59:59.1000000010Z")
    assert first < Instant.parse("1969-12-31T23:59:59.100000002Z") < Instant.parse("1970-01-01T00:00:00Z")
