"""Bearer authentication with locally configured, explicitly scoped grants."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated, Literal

import jwt
from pydantic import Field, StringConstraints, model_validator

from .models import Identifier, InputModel, ServiceError


# Every permission a route checks. A grant naming anything else is a configuration error, not a silent no-op.
Permission = Literal[
    "agreement:write", "classification:write", "contract:write", "coverage:write", "diagnostics:read", "evidence:correct",
    "evidence:retain", "graph:read", "ingest:write", "operator:read", "policy:write", "projection:rebuild", "register:export",
    "registry:write", "report:issue",
]
PERMISSIONS = frozenset(Permission.__args__)


class Grant(InputModel):
    permissions: list[Permission]
    sourceId: Identifier | None = None
    partyIds: list[Identifier] = Field(default_factory=list)


class BrowserSignIn(InputModel):
    """How the browser interface signs people in through an issuer, with the authorization code flow and PKCE."""
    clientId: Identifier
    label: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    scope: Annotated[str, StringConstraints(min_length=1, max_length=1000)] = "openid"
    # Extra authorization request parameters, such as the audience some providers need to issue a token for GLineage.
    parameters: dict[Identifier, Annotated[str, StringConstraints(max_length=2048)]] = Field(default_factory=dict)


class TrustedIssuer(InputModel):
    """One token issuer GLineage trusts, and the grants its subjects and groups carry. Subjects and groups belong to
    their issuer, so a subject from one issuer never takes the grants of the same subject from another."""
    issuer: Identifier
    audience: Identifier
    jwks: dict
    principals: dict[Identifier, Grant] = Field(default_factory=dict)
    groupClaim: Identifier | None = None
    groups: dict[Identifier, Grant] = Field(default_factory=dict)
    signIn: BrowserSignIn | None = None

    @model_validator(mode="after")
    def check_groups(self):
        if self.groups and self.groupClaim is None:
            raise ValueError("Group grants need the groupClaim that names a token's groups")
        if any(grant.sourceId is not None for grant in self.groups.values()):
            raise ValueError("A group grant can't name a source. Bind sources to a client's subject.")
        return self


class AuthConfig(InputModel):
    mode: Literal["development", "jwt"]
    principals: dict[Identifier, Grant] = Field(default_factory=dict)
    tokens: dict[str, Identifier] = Field(default_factory=dict)
    # One issuer, whose subjects are the principals above. The issuers list replaces these with several.
    issuer: Identifier | None = None
    audience: Identifier | None = None
    jwks: dict | None = None
    issuers: list[TrustedIssuer] = Field(default_factory=list)


@dataclass(frozen=True)
class Actor:
    subject: str
    permissions: frozenset[str]
    source_id: str | None
    party_ids: frozenset[str] = frozenset()
    # What a person's token calls them, for display. Subjects from providers are often opaque identifiers.
    name: str | None = None


def _actor(subject, grant):
    return Actor(subject, frozenset(grant.permissions), grant.sourceId, frozenset(grant.partyIds))


def _signing_keys(jwks):
    try:
        keys = jwt.PyJWKSet.from_dict(jwks).keys
    except (jwt.PyJWTError, ValueError, TypeError) as error:
        raise ValueError("Invalid JSON Web Key Set") from error
    result = {}
    for key in keys:
        if key.key_type != "RSA" or key.public_key_use not in ("sig", None) or key.algorithm_name != "RS256":
            continue
        if not key.key_id or key.key_id in result:
            raise ValueError("Issuer signing keys require unique key IDs")
        result[key.key_id] = key
    if not result:
        raise ValueError("JWKS requires an RS256 signing key")
    return result


@dataclass(frozen=True)
class _Issuer:
    audience: str
    keys: dict
    actors: dict
    group_claim: str | None
    groups: dict

    def actor(self, subject, claims):
        """The subject's own grants joined with those of every group it belongs to, or None when it has none."""
        own = self.actors.get(subject)
        value = claims.get(self.group_claim) if self.group_claim else None
        names = [value] if isinstance(value, str) else [item for item in value if isinstance(item, str)] if isinstance(
            value, list) else []
        grants = [self.groups[name] for name in dict.fromkeys(names) if name in self.groups]
        if own is None and not grants:
            return None
        permissions = set(own.permissions if own else ()) | {item for grant in grants for item in grant.permissions}
        parties = set(own.party_ids if own else ()) | {item for grant in grants for item in grant.partyIds}
        name = next((value for value in (claims.get("name"), claims.get("preferred_username"))
                     if isinstance(value, str) and 0 < len(value) <= 200), None)
        return Actor(subject, frozenset(permissions), own.source_id if own else None, frozenset(parties), name)


class Authenticator:
    def __init__(self, config: AuthConfig):
        self.mode = config.mode
        self.actors = {}
        self.tokens: dict[bytes, str] = {}
        self.issuers: dict[str, _Issuer] = {}
        self._local: dict[str, str] = {}
        self.browser_sign_in: list[dict] = []
        legacy = config.issuer is not None or config.audience is not None or config.jwks is not None
        if config.mode == "development":
            if not config.tokens or legacy or config.issuers:
                raise ValueError("Development authentication requires local tokens and no issuer settings")
            self.actors = {subject: _actor(subject, grant) for subject, grant in config.principals.items()}
            for token, subject in sorted(config.tokens.items()):
                if len(token) < 24 or not token.isascii() or any(char.isspace() for char in token):
                    raise ValueError("Local tokens require at least 24 non-whitespace ASCII characters")
                if subject not in self.actors:
                    raise ValueError("Local token refers to an unconfigured principal")
                self.tokens[sha256(token.encode("ascii")).digest()] = subject
                self._local.setdefault(subject, token)
            return
        if config.tokens:
            raise ValueError("Issuer authentication takes no local tokens")
        if legacy and config.issuers:
            raise ValueError("Name one issuer with issuer, audience and jwks, or several in issuers, not both")
        if legacy:
            if not config.issuer or not config.audience or not config.jwks:
                raise ValueError("Issuer authentication requires issuer, audience and JWKS settings")
            trusted = [TrustedIssuer(issuer=config.issuer, audience=config.audience, jwks=config.jwks,
                                     principals=config.principals)]
        else:
            if not config.issuers:
                raise ValueError("Issuer authentication requires issuer, audience and JWKS settings")
            if config.principals:
                raise ValueError("With an issuers list, each issuer names its own principals")
            trusted = config.issuers
        for item in trusted:
            if item.issuer in self.issuers:
                raise ValueError("Each issuer may appear once")
            if item.signIn is not None:
                self.browser_sign_in.append({"issuer": item.issuer, "label": item.signIn.label or item.issuer,
                                             "clientId": item.signIn.clientId, "scope": item.signIn.scope,
                                             "parameters": dict(item.signIn.parameters)})
            self.issuers[item.issuer] = _Issuer(
                item.audience, _signing_keys(item.jwks),
                {subject: _actor(subject, grant) for subject, grant in item.principals.items()},
                item.groupClaim, dict(item.groups),
            )

    def local_principals(self):
        """In development mode, each principal that has a local token, for local sign-in. Empty otherwise."""
        return {subject: self.actors[subject] for subject in sorted(self._local)}

    def local_token(self, subject):
        return self._local.get(subject)

    def authenticate(self, authorization: str | None) -> Actor:
        parts = authorization.split() if authorization else []
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].isascii():
            raise ServiceError(401, "invalid_credentials", "A valid bearer token is required")
        token = parts[1]
        if self.mode == "development":
            subject = self.tokens.get(sha256(token.encode("ascii")).digest())
            if subject is None:
                raise ServiceError(401, "invalid_credentials", "A valid bearer token is required")
            actor = self.actors.get(subject)
        else:
            try:
                # The issuer the token names chooses the keys, audience and grants it is checked against.
                issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
                trust = self.issuers.get(issuer) if isinstance(issuer, str) else None
                if trust is None:
                    raise jwt.InvalidTokenError("Untrusted issuer")
                header = jwt.get_unverified_header(token)
                kid = header.get("kid")
                if not isinstance(kid, str) or kid not in trust.keys:
                    raise jwt.InvalidTokenError("Unknown signing key")
                verified = jwt.decode(
                    token,
                    trust.keys[kid].key,
                    algorithms=["RS256"],
                    audience=trust.audience,
                    issuer=issuer,
                    options={"require": ["sub", "iss", "aud", "exp"]},
                )
                subject = verified["sub"]
            except (jwt.InvalidTokenError, ValueError, OverflowError, TypeError, AttributeError) as error:
                raise ServiceError(401, "invalid_credentials", "A valid bearer token is required") from error
            actor = trust.actor(subject, verified)

        if actor is None:
            raise ServiceError(403, "forbidden", "The principal has no configured grants")
        return actor

    def require(self, authorization: str | None, permission: str) -> Actor:
        actor = self.authenticate(authorization)
        if permission not in actor.permissions:
            raise ServiceError(403, "forbidden", "The principal lacks the required permission")
        return actor
