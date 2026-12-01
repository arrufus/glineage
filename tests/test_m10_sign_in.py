"""M10 step 2: several trusted issuers, grants from group claims, local sign-in, and serving the interface safely."""

from datetime import datetime, timedelta, timezone
import json

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm
import pytest

from glineage.auth import AuthConfig, Authenticator
from glineage.models import ServiceError
from test_m1_service import Harness, authentication


ALPHA, BETA = "https://login.alpha.example/realms/people", "https://tokens.beta.example"


def signing(kid):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    return key, {"keys": [{**public, "kid": kid, "alg": "RS256", "use": "sig"}]}


ALPHA_KEY, ALPHA_JWKS = signing("alpha-1")
BETA_KEY, BETA_JWKS = signing("beta-1")


def token(key=ALPHA_KEY, kid="alpha-1", issuer=ALPHA, audience="glineage", **claims):
    expiry = datetime.now(timezone.utc) + timedelta(minutes=5)
    return jwt.encode({"iss": issuer, "aud": audience, "exp": expiry, **claims}, key, algorithm="RS256",
                      headers={"kid": kid})


def config(**changes):
    return {"mode": "jwt", "issuers": [
        {"issuer": ALPHA, "audience": "glineage", "jwks": ALPHA_JWKS, "groupClaim": "groups",
         "principals": {"alice": {"permissions": ["report:issue"]}},
         "groups": {"stewards": {"permissions": ["agreement:write", "contract:write"], "partyIds": ["crm-team"]},
                    "readers": {"permissions": ["graph:read"]}}},
        {"issuer": BETA, "audience": "glineage-machines", "jwks": BETA_JWKS,
         "principals": {"pilot-producer": {"permissions": ["ingest:write"], "sourceId": "pilot-source"}}},
    ], **changes}


def authenticator(**changes):
    return Authenticator(AuthConfig.model_validate(config(**changes)))


def actor(auth, value):
    return auth.authenticate(f"Bearer {value}")


def refused(auth, value):
    with pytest.raises(ServiceError) as raised:
        actor(auth, value)
    return raised.value.status, raised.value.code


def test_a_token_is_checked_against_the_issuer_it_names():
    auth = authenticator()
    producer = actor(auth, token(BETA_KEY, "beta-1", BETA, "glineage-machines", sub="pilot-producer"))
    assert (producer.subject, producer.permissions, producer.source_id) == (
        "pilot-producer", frozenset({"ingest:write"}), "pilot-source")
    assert actor(auth, token(sub="alice")).permissions == frozenset({"report:issue"})
    # A token signed with one issuer's key but naming another, with another's audience, or from an unknown issuer.
    assert refused(auth, token(BETA_KEY, "alpha-1", sub="alice")) == (401, "invalid_credentials")
    assert refused(auth, token(issuer=BETA, audience="glineage-machines", sub="pilot-producer")) == (401, "invalid_credentials")
    assert refused(auth, token(audience="glineage-machines", sub="alice")) == (401, "invalid_credentials")
    assert refused(auth, token(issuer="https://elsewhere.example", sub="alice")) == (401, "invalid_credentials")


def test_a_person_is_named_by_their_token_and_a_machine_by_its_subject():
    auth = authenticator()
    named = actor(auth, token(sub="7f3c1e9a-opaque", groups=["readers"], name="Alice Example", preferred_username="alice"))
    assert (named.subject, named.name) == ("7f3c1e9a-opaque", "Alice Example")
    assert actor(auth, token(sub="bob", groups=["readers"], preferred_username="bob.k")).name == "bob.k"
    assert actor(auth, token(sub="dana", groups=["readers"], name=7)).name is None
    machine = actor(auth, token(BETA_KEY, "beta-1", BETA, "glineage-machines", sub="pilot-producer"))
    assert machine.name is None


def test_subjects_belong_to_their_issuer():
    # The people issuer can't grant itself a machine client's grants by naming its subject.
    assert refused(authenticator(), token(sub="pilot-producer")) == (403, "forbidden")


def test_grants_join_across_a_subjects_groups_and_an_unknown_group_is_refused():
    auth = authenticator()
    alice = actor(auth, token(sub="alice", groups=["stewards", "readers", "visitors"]))
    assert alice.permissions == frozenset({"report:issue", "agreement:write", "contract:write", "graph:read"})
    assert (alice.party_ids, alice.source_id) == (frozenset({"crm-team"}), None)
    # A single group may arrive as a string.
    assert actor(auth, token(sub="bob", groups="readers")).permissions == frozenset({"graph:read"})
    for claims in ({"groups": ["visitors"]}, {}, {"groups": 7}):
        assert refused(auth, token(sub="dana", **claims)) == (403, "forbidden")


@pytest.mark.parametrize("changes,message", [
    ({"issuers": [{"issuer": ALPHA, "audience": "glineage", "jwks": ALPHA_JWKS,
                   "groups": {"readers": {"permissions": ["graph:read"]}}}]}, "groupClaim"),
    ({"issuers": [{"issuer": ALPHA, "audience": "glineage", "jwks": ALPHA_JWKS, "groupClaim": "groups",
                   "groups": {"producers": {"permissions": ["ingest:write"], "sourceId": "pilot-source"}}}]}, "source"),
    ({"issuer": ALPHA, "audience": "glineage", "jwks": ALPHA_JWKS}, "not both"),
    ({"issuers": [{"issuer": ALPHA, "audience": "glineage", "jwks": ALPHA_JWKS}] * 2}, "once"),
    ({"principals": {"alice": {"permissions": ["graph:read"]}}}, "its own principals"),
    ({"issuers": [{"issuer": ALPHA, "audience": "glineage", "jwks": {"keys": []}}]}, "JSON Web Key Set"),
], ids=["groups-without-claim", "group-source", "both-forms", "repeated-issuer", "shared-principals", "no-keys"])
def test_issuer_configuration_is_checked(changes, message):
    with pytest.raises(ValueError, match=message):
        authenticator(**changes)


def test_one_issuer_named_by_the_original_fields_still_works():
    auth = Authenticator(AuthConfig.model_validate({
        "mode": "jwt", "issuer": BETA, "audience": "glineage", "jwks": BETA_JWKS,
        "principals": {"pilot-reader": {"permissions": ["graph:read"]}}}))
    assert actor(auth, token(BETA_KEY, "beta-1", BETA, sub="pilot-reader")).permissions == frozenset({"graph:read"})


# Integration: local sign-in and the interface.


LOOPBACK = {"host": "127.0.0.1:8088"}


@pytest.fixture
def interface(tmp_path):
    root = tmp_path / "ui"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>GLineage</title><script src=\"/ui/assets/app.js\"></script>")
    (root / "assets" / "app.js").write_text("console.log('GLineage');")
    (tmp_path / "secret.txt").write_text("not for browsers")
    (root / ".env").write_text("SECRET=1")
    return root


@pytest.fixture
def service(empty_schema, interface):
    harness = Harness(empty_schema, interface_root=interface)
    with TestClient(harness.app) as client:
        harness.client = client
        yield harness


@pytest.mark.integration
def test_local_sign_in_lists_principals_and_gives_the_chosen_ones_token(service):
    listed = service.client.get("/api/v1/local-sign-in", headers=LOOPBACK)
    assert listed.status_code == 200, listed.text
    reader = next(item for item in listed.json()["principals"] if item["subject"] == "reader")
    assert reader == {"subject": "reader", "permissions": ["graph:read"], "partyIds": []}
    signed = service.client.post("/api/v1/local-sign-in", headers=LOOPBACK, json={"subject": "reader"})
    assert signed.status_code == 200, signed.text
    session = service.client.get("/api/v1/session", headers={"Authorization": f"Bearer {signed.json()['token']}"})
    assert session.json()["subject"] == "reader" and session.json()["developmentSignIn"] is True

    for host in ("localhost:8088", "[::1]:8088", "127.0.0.1"):
        assert service.client.get("/api/v1/local-sign-in", headers={"host": host}).status_code == 200, host
    # A page reaching the service through a name of its own, as a rebinding attack would, is refused.
    for host in ("glineage.example.com", "127.0.0.1.nip.io", "testserver"):
        response = service.client.post("/api/v1/local-sign-in", headers={"host": host}, json={"subject": "reader"})
        assert (response.status_code, response.json()["code"]) == (403, "local_sign_in_refused"), host
    unknown = service.client.post("/api/v1/local-sign-in", headers=LOOPBACK, json={"subject": "nobody"})
    assert (unknown.status_code, unknown.json()["code"]) == (404, "principal_not_found")
    malformed = service.client.post("/api/v1/local-sign-in", headers=LOOPBACK, json={"subject": ""})
    assert (malformed.status_code, malformed.json()["code"]) == (422, "invalid_request")


@pytest.mark.integration
def test_local_sign_in_is_unavailable_with_an_issuer(empty_schema, interface):
    harness = Harness(empty_schema, authenticator(), interface_root=interface)
    with TestClient(harness.app) as client:
        response = client.get("/api/v1/local-sign-in", headers=LOOPBACK)
        assert (response.status_code, response.json()["code"]) == (404, "local_sign_in_unavailable")
        policy = client.get("/ui/").headers["content-security-policy"]
        # People sign in through the issuers, so the page may connect to them and to nothing else beyond its origin.
        assert "connect-src 'self' https://login.alpha.example https://tokens.beta.example" in policy


@pytest.mark.integration
def test_the_interface_is_served_with_its_policy_on_every_response(service):
    def get(path, **kwargs):
        response = service.client.get(path, follow_redirects=False, **kwargs)
        policy = response.headers["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self'" in policy and "frame-ancestors 'none'" in policy
        assert (response.headers["x-content-type-options"], response.headers["referrer-policy"]) == ("nosniff", "no-referrer")
        return response

    assert (get("/ui").status_code, get("/ui").headers["location"]) == (307, "/ui/")
    page = get("/ui/")
    assert page.status_code == 200 and "<title>GLineage</title>" in page.text and page.headers["cache-control"] == "no-cache"
    # A route inside the interface is the page itself, which resolves it.
    assert "<title>GLineage</title>" in get("/ui/reports/2026-11-23").text
    asset = get("/ui/assets/app.js")
    assert (asset.status_code, asset.headers["cache-control"]) == (200, "public, max-age=31536000, immutable")
    assert "javascript" in asset.headers["content-type"]
    for path in ("/ui/assets/missing.js", "/ui/%2E%2E/secret.txt", "/ui/.env"):
        assert get(path).status_code == 404, path
    assert "content-security-policy" not in service.client.get("/healthz").headers
    assert service.client.get("/").json() == {"service": "GLineage", "status": "ok"}


@pytest.mark.integration
def test_an_installation_without_the_interface_says_so(empty_schema, tmp_path):
    harness = Harness(empty_schema, interface_root=tmp_path / "missing")
    with TestClient(harness.app) as client:
        response = client.get("/ui/")
        assert response.status_code == 404 and "isn't built" in response.text
        assert "default-src 'none'" in response.headers["content-security-policy"]


def test_browser_sign_in_is_offered_only_for_issuers_configured_for_it():
    changes = config()
    changes["issuers"][0]["signIn"] = {"clientId": "glineage-ui", "label": "Company sign-in",
                                       "parameters": {"audience": "glineage"}}
    auth = Authenticator(AuthConfig.model_validate(changes))
    assert auth.browser_sign_in == [{"issuer": ALPHA, "label": "Company sign-in", "clientId": "glineage-ui",
                                     "scope": "openid", "parameters": {"audience": "glineage"}}]


@pytest.mark.integration
def test_the_sign_in_options_say_what_a_browser_can_use(service):
    assert service.client.get("/api/v1/sign-in", headers=LOOPBACK).json() == {"issuers": [], "localSignIn": True}
    assert service.client.get("/api/v1/sign-in", headers={"host": "glineage.example.com"}).json()["localSignIn"] is False
