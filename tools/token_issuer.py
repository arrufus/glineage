"""Run a minimal token issuer for an experimental GLineage deployment that has no enterprise issuer.

GLineage verifies RS256 tokens from one issuer against the public keys in its auth file. This tool plays that issuer.

  init DIR      Write a signing key and an auth file, in the shape of examples/pilot-auth.example.json, that trusts it.
  token DIR S   Print a signed token for subject S. The expiry goes to standard error.
  rotate DIR    Replace the signing key and the key in the auth file. Every earlier token stops working once the
                service restarts with the new auth file.
  add-people DIR ISSUER
                Trust an OpenID Connect provider that signs people in to the browser interface, with grants from
                their groups. The auth file moves to its issuers form, and this issuer keeps its own principals.
                Run it again to refresh the provider's keys or groups.

Anyone who can read DIR/signing-key.pem can mint a token for any role. Keep DIR on the machine where you mint tokens,
outside the repository and any synced folder, and copy only DIR/auth.json to the service host.
"""

import argparse
from datetime import datetime, timedelta, timezone
from urllib.request import urlopen
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from jwt.algorithms import RSAAlgorithm

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "pilot-auth.example.json"
REHEARSAL_ISSUER = "https://issuer.rehearsal.invalid/"
REHEARSAL_AUDIENCE = "glineage-rehearsal"
PROVIDER_PARTY = "pilot-provider"
# Each placeholder subject in the example, and the subject this issuer uses for it.
SUBJECTS = {
    "REPLACE with the producer client subject": "pilot-producer",
    "REPLACE with the monitor client subject": "pilot-monitor",
    "REPLACE with the operator subject": "pilot-operator",
    "REPLACE with the provider steward subject": "pilot-steward",
    "REPLACE with the report issuer subject": "pilot-report-issuer",
    "REPLACE with the reader subject": "pilot-reader",
    "REPLACE with the register reviewer subject": "pilot-reviewer",
    "REPLACE with the harvester client subject": "pilot-harvester",
}


class IssuerError(Exception):
    pass


def _paths(directory):
    return directory / "signing-key.pem", directory / "auth.json"


def _key_id(public_key):
    der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return sha256(der).hexdigest()[:16]


def _new_key(path):
    """Write a new private key readable only by its owner, and return its public JWK."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(pem)
    path.chmod(0o600)
    public = key.public_key()
    return {**RSAAlgorithm.to_jwk(public, as_dict=True), "kid": _key_id(public), "use": "sig", "alg": "RS256"}


def _write_auth(path, config):
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    # The service runs as another user inside its container. The file holds only public material.
    path.chmod(0o644)


def init(directory, issuer=REHEARSAL_ISSUER, audience=REHEARSAL_AUDIENCE, provider_party=PROVIDER_PARTY):
    signing_key, auth_file = _paths(directory)
    for existing in (signing_key, auth_file):
        if existing.exists():
            raise IssuerError(f"{existing} already exists. Use rotate to replace the key, or choose another directory")
    directory.mkdir(parents=True, exist_ok=True)
    config = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    principals = {SUBJECTS[placeholder]: grant for placeholder, grant in config["principals"].items()}
    principals["pilot-steward"]["partyIds"] = [provider_party]
    config.update(issuer=issuer, audience=audience, jwks={"keys": [_new_key(signing_key)]}, principals=principals)
    _write_auth(auth_file, config)
    return auth_file


def _own(config, signing_key=None):
    """The part of an auth file that describes this issuer: the file itself in the single-issuer form, or the entry in
    the issuers form that trusts this issuer's key."""
    if "issuers" not in config:
        return config
    if signing_key is not None and signing_key.exists():
        private = serialization.load_pem_private_key(signing_key.read_bytes(), password=None)
        kid = _key_id(private.public_key())
        for entry in config["issuers"]:
            if kid in {key.get("kid") for key in entry["jwks"]["keys"]}:
                return entry
    return config["issuers"][0]


def rotate(directory):
    signing_key, auth_file = _paths(directory)
    if not auth_file.exists():
        raise IssuerError(f"{auth_file} does not exist. Run init first")
    config = json.loads(auth_file.read_text(encoding="utf-8"))
    _own(config, signing_key)["jwks"] = {"keys": [_new_key(signing_key)]}
    _write_auth(auth_file, config)
    return auth_file


def _fetch(url):
    with urlopen(url, timeout=15) as response:  # noqa: S310 - an operator-supplied https or loopback address
        return json.loads(response.read())


def add_people(directory, issuer, audience, client_id, label, groups_file, group_claim="groups", scope="openid",
               parameters=None):
    """Trust a provider that signs people in, with group grants from groups_file, and offer it on the sign-in page."""
    signing_key, auth_file = _paths(directory)
    if not auth_file.exists():
        raise IssuerError(f"{auth_file} does not exist. Run init first")
    config = json.loads(auth_file.read_text(encoding="utf-8"))
    if "issuers" not in config:
        own = {key: config.pop(key) for key in ("issuer", "audience", "jwks", "principals")}
        config["issuers"] = [own]
    discovery = _fetch(issuer.rstrip("/") + "/.well-known/openid-configuration")
    if discovery.get("issuer") != issuer:
        raise IssuerError(f"The provider calls itself {discovery.get('issuer')}, not {issuer}. Give its exact issuer")
    groups = json.loads(Path(groups_file).read_text(encoding="utf-8"))
    people = {
        "issuer": issuer, "audience": audience, "jwks": _fetch(discovery["jwks_uri"]), "principals": {},
        "groupClaim": group_claim, "groups": groups,
        "signIn": {"clientId": client_id, "label": label, "scope": scope, "parameters": parameters or {}},
    }
    if people["issuer"] == _own(config, signing_key)["issuer"]:
        raise IssuerError("The provider can't be this token issuer")
    config["issuers"] = [entry for entry in config["issuers"] if entry["issuer"] != issuer] + [people]
    _write_auth(auth_file, config)
    return auth_file


def token(directory, subject, hours):
    """Return a token for subject and its expiry, signed with the key the auth file trusts."""
    signing_key, auth_file = _paths(directory)
    if not signing_key.exists() or not auth_file.exists():
        raise IssuerError(f"{directory} has no signing key and auth file. Run init first")
    config = _own(json.loads(auth_file.read_text(encoding="utf-8")), signing_key)
    if subject not in config["principals"]:
        raise IssuerError(f"{subject} is not a principal in {auth_file}. Choose one of {', '.join(config['principals'])}")
    private = serialization.load_pem_private_key(signing_key.read_bytes(), password=None)
    kid = _key_id(private.public_key())
    if kid not in {key.get("kid") for key in config["jwks"]["keys"]}:
        raise IssuerError(f"{auth_file} does not trust {signing_key}. Run rotate to make them match")
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=hours)
    claims = {"iss": config["issuer"], "aud": config["audience"], "sub": subject, "iat": now, "exp": expires}
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": kid}), expires


def _hours(value):
    hours = float(value)
    if not 0 < hours <= 24 * 366:
        raise argparse.ArgumentTypeError("must be more than 0 and at most 8784 (one year)")
    return hours


def main(argv=None):
    parser = argparse.ArgumentParser(prog="token_issuer", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    created = actions.add_parser("init", help="Write a signing key and an auth file that trusts it")
    created.add_argument("directory", type=Path)
    created.add_argument("--issuer", default=REHEARSAL_ISSUER, help="Value of iss in every token")
    created.add_argument("--audience", default=REHEARSAL_AUDIENCE, help="Value of aud in every token")
    created.add_argument("--provider-party", default=PROVIDER_PARTY, help="Party the provider steward may act for")
    rotated = actions.add_parser("rotate", help="Replace the signing key and the key in the auth file")
    rotated.add_argument("directory", type=Path)
    minted = actions.add_parser("token", help="Print a token for one subject")
    minted.add_argument("directory", type=Path)
    minted.add_argument("subject")
    minted.add_argument("--hours", type=_hours, default=12, help="Token lifetime in hours (default 12)")
    people = actions.add_parser("add-people", help="Trust a provider that signs people in to the browser interface")
    people.add_argument("directory", type=Path)
    people.add_argument("issuer", help="The provider's issuer, exactly as its tokens carry it in iss")
    people.add_argument("--audience", default="glineage", help="The aud its access tokens carry for GLineage")
    people.add_argument("--client-id", default="glineage-ui", help="The interface's public client at the provider")
    people.add_argument("--label", default="Pilot sign-in", help="The sign-in button's label")
    people.add_argument("--groups", type=Path, default=ROOT / "examples" / "pilot" / "people-groups.json",
                        help="A JSON file of the grants each group carries")
    people.add_argument("--group-claim", default="groups", help="The claim that holds a person's groups")
    people.add_argument("--scope", default="openid", help="The scope the interface asks for")
    people.add_argument("--parameter", action="append", default=[], metavar="NAME=VALUE",
                        help="An extra authorization parameter, such as audience=glineage")
    options = parser.parse_args(argv)
    try:
        if options.action == "init":
            print(init(options.directory, options.issuer, options.audience, options.provider_party))
        elif options.action == "rotate":
            print(rotate(options.directory))
        elif options.action == "add-people":
            parameters = dict(item.split("=", 1) for item in options.parameter)
            print(add_people(options.directory, options.issuer, options.audience, options.client_id, options.label,
                             options.groups, options.group_claim, options.scope, parameters))
        else:
            value, expires = token(options.directory, options.subject, options.hours)
            print(value)
            print(f"Token for {options.subject} expires {expires.isoformat(timespec='seconds')}", file=sys.stderr)
    except (IssuerError, OSError, ValueError, KeyError) as error:  # OSError includes an unreachable provider
        print(f"token_issuer: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
