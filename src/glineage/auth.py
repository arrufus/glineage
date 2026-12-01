"""Bearer authentication with locally configured, explicitly scoped grants."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

import jwt
from pydantic import Field

from .models import Identifier, InputModel, ServiceError


# Every permission a route checks. A grant naming anything else is a configuration error, not a silent no-op.
Permission = Literal[
    "agreement:write", "classification:write", "contract:write", "coverage:write", "diagnostics:read", "evidence:correct",
    "evidence:retain", "graph:read", "ingest:write", "operator:read", "projection:rebuild", "registry:write", "report:issue",
]
PERMISSIONS = frozenset(Permission.__args__)


class Grant(InputModel):
    permissions: list[Permission]
    sourceId: Identifier | None = None
    partyIds: list[Identifier] = Field(default_factory=list)


class AuthConfig(InputModel):
    mode: Literal["development", "jwt"]
    principals: dict[Identifier, Grant]
    tokens: dict[str, Identifier] = Field(default_factory=dict)
    issuer: Identifier | None = None
    audience: Identifier | None = None
    jwks: dict | None = None


@dataclass(frozen=True)
class Actor:
    subject: str
    permissions: frozenset[str]
    source_id: str | None
    party_ids: frozenset[str] = frozenset()


class Authenticator:
    def __init__(self, config: AuthConfig):
        self.mode = config.mode
        self.issuer = config.issuer
        self.audience = config.audience
        self.actors = {
            subject: Actor(subject, frozenset(grant.permissions), grant.sourceId, frozenset(grant.partyIds))
            for subject, grant in config.principals.items()
        }
        self.tokens: dict[bytes, str] = {}
        self.keys: dict[str, jwt.PyJWK] = {}
        if config.mode == "development":
            if not config.tokens or config.issuer or config.audience or config.jwks is not None:
                raise ValueError("Development authentication requires local tokens and no issuer settings")
            for token, subject in config.tokens.items():
                if len(token) < 24 or not token.isascii() or any(char.isspace() for char in token):
                    raise ValueError("Local tokens require at least 24 non-whitespace ASCII characters")
                if subject not in self.actors:
                    raise ValueError("Local token refers to an unconfigured principal")
                self.tokens[sha256(token.encode("ascii")).digest()] = subject
        else:
            if not config.issuer or not config.audience or not config.jwks or config.tokens:
                raise ValueError("Issuer authentication requires issuer, audience and JWKS settings")
            try:
                keys = jwt.PyJWKSet.from_dict(config.jwks).keys
            except (jwt.PyJWTError, ValueError, TypeError) as error:
                raise ValueError("Invalid JSON Web Key Set") from error
            for key in keys:
                if key.key_type != "RSA" or key.public_key_use not in ("sig", None) or key.algorithm_name != "RS256":
                    continue
                if not key.key_id or key.key_id in self.keys:
                    raise ValueError("Issuer signing keys require unique key IDs")
                self.keys[key.key_id] = key
            if not self.keys:
                raise ValueError("JWKS requires an RS256 signing key")

    def authenticate(self, authorization: str | None) -> Actor:
        parts = authorization.split() if authorization else []
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].isascii():
            raise ServiceError(401, "invalid_credentials", "A valid bearer token is required")
        token = parts[1]
        if self.mode == "development":
            subject = self.tokens.get(sha256(token.encode("ascii")).digest())
            if subject is None:
                raise ServiceError(401, "invalid_credentials", "A valid bearer token is required")
        else:
            try:
                header = jwt.get_unverified_header(token)
                kid = header.get("kid")
                if not isinstance(kid, str) or kid not in self.keys:
                    raise jwt.InvalidTokenError("Unknown signing key")
                verified = jwt.decode(
                    token,
                    self.keys[kid].key,
                    algorithms=["RS256"],
                    audience=self.audience,
                    issuer=self.issuer,
                    options={"require": ["sub", "iss", "aud", "exp"]},
                )
                subject = verified["sub"]
            except (jwt.InvalidTokenError, ValueError, OverflowError, TypeError) as error:
                raise ServiceError(401, "invalid_credentials", "A valid bearer token is required") from error

        actor = self.actors.get(subject)
        if actor is None:
            raise ServiceError(403, "forbidden", "The principal has no configured grants")
        return actor

    def require(self, authorization: str | None, permission: str) -> Actor:
        actor = self.authenticate(authorization)
        if permission not in actor.permissions:
            raise ServiceError(403, "forbidden", "The principal lacks the required permission")
        return actor
