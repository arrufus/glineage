"""Contract document registration: the command, its digest, and the checks that run before the ledger lock.

The rules are numbered as in docs/m7-contract-registry-plan.md. Rules 1 to 4 depend only on the command, so the API
applies them before Store.register takes the ledger lock. Rules 5 to 8 run under the lock in Store.register.
"""

from hashlib import sha256
from typing import Annotated, Literal

from pydantic import AfterValidator, StringConstraints

from .contract_adapters import AdapterFailure, parse_contract
from .models import Identifier, InputModel, ServiceError, _postgres_text


DIGEST_PATTERN = r"^sha256:[0-9a-f]{64}$"


class ContractRegistration(InputModel):
    providerId: Identifier
    type: Identifier
    id: Identifier
    version: Identifier
    mediaType: Literal["application/json", "application/yaml"]
    # The text must be storable as a JSON string in PostgreSQL, so it may not contain a null character.
    document: Annotated[str, StringConstraints(min_length=1), AfterValidator(_postgres_text)]
    digest: Annotated[str, StringConstraints(pattern=DIGEST_PATTERN)] | None = None


CONTRACT_MODELS = {"register_contract": ContractRegistration}


def digest(document: str) -> str:
    return "sha256:" + sha256(document.encode("utf-8")).hexdigest()


def _refusal(failure: AdapterFailure):
    if failure.code == "contract_identity_mismatch":
        detail = failure.detail
        return ServiceError(422, failure.code, failure.message, path=f"/data/{detail['field']}",
                            documentValue=detail["documentValue"], commandValue=detail["commandValue"])
    if "mediaType" in failure.detail:
        return ServiceError(422, failure.code, failure.message, path="/data/mediaType")
    location = {} if failure.pointer is None else {"documentPath": failure.pointer}
    return ServiceError(422, failure.code, failure.message, path="/data/document", **location)


def prepare(adapters, data):
    """Apply rules 2 to 4. Return the command data to store, without the document, and the parsed record."""
    adapter = adapters.get(data["type"])
    if adapter is None:
        raise ServiceError(422, "unsupported_contract_type", f"No enabled contract adapter handles {data['type']}",
                           path="/data/type")
    computed = digest(data["document"])
    if data.get("digest", computed) != computed:
        raise ServiceError(422, "digest_mismatch", "The declared digest does not match the document", path="/data/digest",
                           declaredDigest=data["digest"], computedDigest=computed)
    result = parse_contract(adapter, data["document"], data["mediaType"], contract_id=data["id"], version=data["version"])
    if isinstance(result, AdapterFailure):
        raise _refusal(result)
    stored = {key: value for key, value in data.items() if key != "document"}
    return {**stored, "digest": computed}, result.document()
