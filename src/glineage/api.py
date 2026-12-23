"""FastAPI entry point for the evidence, graph and agreement service."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from importlib.resources import files
from math import isfinite
import os
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from psycopg import DataError, OperationalError
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from .agreements import AGREEMENT_MODELS
from .auth import AuthConfig, Authenticator
from .awaiting import DEFAULT_WINDOW_DAYS, MAX_WINDOW_DAYS, awaiting
from .contract_adapters import DEFAULT_ADAPTERS, KNOWN_ADAPTERS, enabled_adapters, parse_adapter_setting
from .adoption import read_adoption
from .classification import CLASSIFICATION_MODELS
from .contract_registry import CONTRACT_MODELS, prepare as prepare_contract
from .checks import CheckRequest, _time, document as check_document, run as run_check
from .contracts import (
    FACET_SCHEMAS, MAX_JSON_DEPTH, OPENLINEAGE_SCHEMA, SCHEMAS, ContractError, parse_json_document, validate_run_event,
)
from .db import migrate
from .discovery import MAX_SPLIT, endpoint_groups, scope_suggestions
from .drafts import DraftRequest, agreement_drafts
from .imports import IMPORT_MODELS, prepare as prepare_import
from .models import (
    CoverageCommand, DatasetName, EventCorrection, Identifier, InputModel, Instant, MAX_CHECKPOINT, Namespace,
    REGISTRY_MODELS, RegistryCommand, ReportRequest, ServiceError,
)
from .operations import ready, status
from .policies import POLICY_MODELS, PolicyCheckRequest, list_policies, report_policies, run_check as check_policy
from .projection import Projector, ProjectorHealth, rebuild_projection, verify_projection_settings
from .query import (
    ProjectionPending, graph_page, list_agreements, list_contracts, list_reports, read_agreement, read_classification,
    read_contract_document, read_diagnostic, read_evidence, read_neighbourhood,
)
from .reconciliation import preview
from .exports import FORMATS, export_consumers, export_transfers
from .impact import MAX_ATTRIBUTES, read_impact
from .registers import read_consumers, read_transfers
from .report_history import finding_history, issue_report, read_report
from .schedules import SCHEDULE_MODELS, Runner, Scheduler, list_runs, list_schedules, newest_report
from .webhooks import Notifier, Sender, list_deliveries, load_targets, queue as webhook_queue
from .storage import Store, utc_now


_DEFAULT_MAX_BYTES = 2 * 1024 * 1024
# A check's body holds up to 50 commands. Each, as it would be sent, keeps the event limit.
_CHECK_BODY_FACTOR = 8
_WRITE_PERMISSIONS = ("registry:write", "agreement:write", "contract:write", "classification:write", "policy:write",
                      "report:issue")
_DEFAULT_POOL_SIZE = 10
_INGEST_MESSAGES = {
    "malformed_event": "Malformed OpenLineage run event",
    "unsupported_value": "Run event exceeds the supported nesting depth or time precision",
}
_QUERY_MINIMUM = Annotated[int | None, Query(alias="minCheckpoint", ge=0, le=MAX_CHECKPOINT)]
_ENVIRONMENT = Annotated[Identifier | None, Query()]
_PROVIDER = Annotated[Identifier, Query(alias="providerId")]
_DATASET_NAMESPACE = Annotated[str, Query(alias="namespace", max_length=2048)]
# The built browser interface. CI and the image build it from ui/. A source checkout has none until it is built.
_INTERFACE = Path(str(files("glineage").joinpath("ui")))
_NOT_BUILT = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>GLineage interface not built</title>
<h1>The browser interface isn't built</h1>
<p>This installation doesn't include the GLineage browser interface. Packaged releases and the quickstart image include
it. In a source checkout, build it from <code>ui/</code> first. The API works without it.</p>
</html>
"""


def _interface_headers(auth):
    """Headers for every interface response. Scripts, styles and connections come only from GLineage's own origin,
    and connections also reach the issuers that sign people in. Nothing may frame the interface."""
    origins = sorted({f"{parts.scheme}://{parts.netloc}" for parts in map(urlsplit, auth.issuers)
                      if parts.scheme in ("http", "https") and parts.netloc})
    policy = "; ".join([
        "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'",
        " ".join(["connect-src 'self'", *origins]), "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
    ])
    return {"Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Cross-Origin-Opener-Policy": "same-origin"}


_LOOPBACK = ("127.0.0.1", "localhost", "::1")


class LocalSignIn(InputModel):
    subject: Identifier
_CURSOR = Annotated[str | None, Query(min_length=1, max_length=512)]
_TIME = Annotated[str | None, Query(max_length=64)]
AgreementStatus = Literal["proposed", "scheduled", "active", "suspended", "terminated", "expired", "superseded"]
_DATASET_NAME = Annotated[str, Query(alias="name", min_length=1, max_length=2048)]
_TYPE = Annotated[Identifier, Query(alias="type")]
_ID = Annotated[Identifier, Query(alias="id")]
_VERSION = Annotated[Identifier, Query(alias="version")]
Finding = Literal[
    "claim_mismatch", "expired_but_flowing", "undeclared_flow", "out_of_scope_attributes", "drift", "version_lag",
    "dormant_agreement", "unverified_agreement", "governed_flow",
]


def _pointer(loc):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in loc)


def _validation_error(error, prefix=()):
    issue = error.errors(include_input=False, include_context=False)[0]
    return ServiceError(422, "invalid_request", "Request does not match the interface contract", path=_pointer((*prefix, *issue["loc"])))


def _command_permission(kind):
    if kind in AGREEMENT_MODELS or kind in IMPORT_MODELS:
        return "agreement:write"
    if kind in CONTRACT_MODELS:
        return "contract:write"
    if kind in CLASSIFICATION_MODELS:
        return "classification:write"
    if kind in POLICY_MODELS:
        return "policy:write"
    if kind in SCHEDULE_MODELS:
        # Each run issues a report on the schedule's behalf.
        return "report:issue"
    return "registry:write"


async def _body(request: Request, limit: int) -> bytes:
    length = request.headers.get("content-length")
    if length and length.isascii() and length.isdecimal():
        digits = length.lstrip("0")
        if len(digits) > len(str(limit)) or (digits and int(digits) > limit):
            raise ServiceError(413, "payload_too_large", "Submission exceeds the configured payload limit")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise ServiceError(413, "payload_too_large", "Submission exceeds the configured payload limit")
        body.extend(chunk)
    return bytes(body)


def _json(raw: bytes, max_depth=MAX_JSON_DEPTH):
    try:
        return parse_json_document(raw, max_depth=max_depth)
    except ContractError as error:
        if error.code == "unsupported_value":
            raise ServiceError(422, error.code, str(error)) from error
        raise ServiceError(422, "invalid_request", "Expected a UTF-8 JSON document") from error


def _ingest(store, actor, raw):
    event = None
    try:
        # Depth is checked with the rest of the event so that a rejection can still name its run.
        event = parse_json_document(raw, max_depth=None)
        validate_run_event(event)
    except ContractError as error:
        malformed = error.code == "malformed_event"
        message = _INGEST_MESSAGES.get(error.code, "OpenLineage schema or facet is unsupported or invalid")
        diagnostic = ServiceError(400 if malformed else 422, error.code, message, path=_pointer(error.path))
        return store.reject(actor, diagnostic, raw, event)
    return store.ingest(actor, event, raw)


def create_app(
    dsn: str,
    auth: Authenticator,
    *,
    default_environment="production",
    max_event_bytes=_DEFAULT_MAX_BYTES,
    transit_window=86_400,
    heartbeat_seconds=86_400,
    cadence_tolerance=0.2,
    volume_tolerance=0,
    low_coverage_threshold=0.8,
    clock=utc_now,
    run_projector=True,
    run_scheduler=None,
    webhooks=None,
    pool_size=_DEFAULT_POOL_SIZE,
    contract_adapters=DEFAULT_ADAPTERS,
    interface_root=None,
) -> FastAPI:
    environment_default = TypeAdapter(Identifier).validate_python(default_environment)
    if max_event_bytes <= 0:
        raise ValueError("Payload limit must be positive")
    if pool_size < 2:
        raise ValueError("The connection pool needs at least two connections")
    adapters = enabled_adapters(contract_adapters)
    store = Store(dsn, clock=clock, transit_window=transit_window, heartbeat_seconds=heartbeat_seconds,
                  cadence_tolerance=cadence_tolerance, volume_tolerance=volume_tolerance,
                  low_coverage_threshold=low_coverage_threshold)

    projector_health = ProjectorHealth(enabled=run_projector)
    # Workers that project also run schedules and send their webhooks, unless told otherwise.
    run_scheduler = run_projector if run_scheduler is None else run_scheduler
    targets = webhooks or {}

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(migrate, dsn)
        await run_in_threadpool(store.open_pool, pool_size)
        projector = scheduler = notifier = None
        try:
            await run_in_threadpool(verify_projection_settings, store)
            # Projection runs beside the API. Startup never waits for a rebuild or fails on one batch;
            # readiness reports both.
            projector = Projector(store, projector_health) if run_projector else None
            if projector:
                projector.start()
            if run_scheduler:
                scheduler = Scheduler(Runner(store, environment_default, queue=webhook_queue(targets, store.clock)))
                notifier = Notifier(Sender(store, targets))
                scheduler.start()
                notifier.start()
            yield
        finally:
            if notifier:
                await run_in_threadpool(notifier.close)
            if scheduler:
                await run_in_threadpool(scheduler.close)
            if projector:
                await run_in_threadpool(projector.close)
            await run_in_threadpool(store.close_pool)

    app = FastAPI(title="GLineage", lifespan=lifespan, openapi_url=None, redirect_slashes=False)
    # Contract registration reads the enabled adapters from here.
    app.state.contract_adapters = adapters

    def actor_for(request, permission):
        return auth.require(request.headers.get("authorization"), permission)

    @app.exception_handler(ServiceError)
    async def service_error(_request, error):
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
        return JSONResponse(error.body(), status_code=error.status, headers=headers)

    @app.exception_handler(ProjectionPending)
    async def pending(_request, error):
        return JSONResponse(error.body, status_code=202, headers={"Retry-After": "1"})

    @app.exception_handler(RequestValidationError)
    async def validation_failed(_request, error):
        issue = error.errors()[0]
        return JSONResponse(
            {"code": "invalid_request", "message": "Request does not match the interface contract", "path": _pointer(issue["loc"])},
            status_code=422,
        )

    @app.exception_handler(OperationalError)
    async def storage_unavailable(_request, _error):
        return JSONResponse(
            {"code": "storage_unavailable", "message": "PostgreSQL is temporarily unavailable"},
            status_code=503,
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(Exception)
    async def internal_error(_request, _error):
        # Keep unexpected failures inside the error contract. The server still logs the exception.
        return JSONResponse({"code": "internal_error", "message": "The service could not complete the request"},
                            status_code=500)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def readiness():
        if problem := ready(store, projector_health):
            return JSONResponse(problem, status_code=503, headers={"Retry-After": "1"})
        return {"status": "ready"}

    @app.get("/api/v1/operator/status")
    def service_metrics(request: Request):
        actor_for(request, "operator:read")
        return status(store, projector_health)

    def schema(document):
        return Response(document.read_bytes(), media_type="application/schema+json",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})

    def facet_schema(resource):
        return lambda: schema(resource)

    # Every accepted facet schema version stays readable from the service, whatever host publishes its identity.
    for version in FACET_SCHEMAS:
        app.get(f"/spec/facets/{version}/GLineageFacets.json")(facet_schema(SCHEMAS.joinpath(f"GLineageFacets-{version}.json")))

    @app.get(urlsplit(OPENLINEAGE_SCHEMA["$id"]).path)
    def event_schema():
        return schema(SCHEMAS.joinpath("vendor", "OpenLineage-2-0-2.json"))

    @app.get("/")
    def service_status():
        return {"service": app.title, **health()}

    @app.post("/api/v1/lineage")
    async def ingest(request: Request):
        actor = actor_for(request, "ingest:write")
        if actor.source_id is None:
            raise ServiceError(403, "source_unbound", "The producer grant has no source binding")
        try:
            raw = await _body(request, max_event_bytes)
        except ServiceError as error:
            status, result = await run_in_threadpool(store.reject, actor, error, None)
        else:
            status, result = await run_in_threadpool(_ingest, store, actor, raw)
        return JSONResponse(result, status_code=status)

    @app.post("/api/v1/coverage/commands")
    async def coverage(request: Request):
        actor = actor_for(request, "coverage:write")
        if actor.source_id is None:
            raise ServiceError(403, "source_unbound", "The monitor grant has no source binding")
        raw = await _body(request, max_event_bytes)
        try:
            data = CoverageCommand.model_validate(_json(raw)).model_dump(exclude_none=True)
        except ValidationError as error:
            raise _validation_error(error) from error
        try:
            status, result = await run_in_threadpool(store.record_coverage, actor, data, raw.decode("utf-8"))
        except DataError as error:
            raise ServiceError(422, "invalid_request", "Command contains values outside the storage format") from error
        return JSONResponse(result, status_code=status)

    def prepare_command(actor, raw):
        """Validate a registry command's bytes and prepare its data, as both sending and checking it do."""
        document = _json(raw)
        try:
            command = RegistryCommand.model_validate(document)
        except ValidationError as error:
            raise _validation_error(error) from error
        if type(document["version"]) is not int:
            raise ServiceError(422, "invalid_request", "Registry version must be an integer", path="/version")
        if _command_permission(command.kind) not in actor.permissions:
            raise ServiceError(403, "forbidden", "The principal lacks the required command permission")
        model = (AGREEMENT_MODELS.get(command.kind) or REGISTRY_MODELS.get(command.kind) or CONTRACT_MODELS.get(command.kind)
                 or CLASSIFICATION_MODELS.get(command.kind) or IMPORT_MODELS.get(command.kind)
                 or POLICY_MODELS.get(command.kind) or SCHEDULE_MODELS.get(command.kind))
        if model is None:
            raise ServiceError(422, "unsupported_command", "Registry command is unavailable in this milestone", path="/kind")
        try:
            data = model.model_validate(command.data).model_dump(exclude_none=True)
        except ValidationError as error:
            raise _validation_error(error, ("data",)) from error
        parsed = None
        # Digest and parsing depend only on the command, so they run before the ledger lock.
        if command.kind in CONTRACT_MODELS:
            data, parsed = prepare_contract(adapters, data)
        if command.kind in IMPORT_MODELS:
            data, parsed = prepare_import(data)
        return document, data, raw.decode("utf-8"), parsed

    def registry_writer(request):
        actor = auth.authenticate(request.headers.get("authorization"))
        if not actor.permissions.intersection(_WRITE_PERMISSIONS):
            raise ServiceError(403, "forbidden", "The principal lacks a registry write permission")
        return actor

    @app.post("/api/v1/registry/commands")
    async def register(request: Request):
        actor = registry_writer(request)
        raw = await _body(request, max_event_bytes)
        document, data, original_json, parsed = await run_in_threadpool(prepare_command, actor, raw)
        try:
            status, result = await run_in_threadpool(store.register, actor, document, data, original_json, parsed)
        except DataError as error:
            raise ServiceError(422, "invalid_request", "Command contains values outside the storage format") from error
        return JSONResponse(result, status_code=status)

    @app.post("/api/v1/registry/checks")
    async def check_commands(request: Request):
        """Check commands as sending them would, without recording them. A refusal is an outcome, not an error."""
        actor = registry_writer(request)
        raw = await _body(request, max_event_bytes * _CHECK_BODY_FACTOR)
        try:
            # A command sits three levels below the request, and is checked at the depth sending it allows.
            body = CheckRequest.model_validate(_json(raw, max_depth=MAX_JSON_DEPTH + 3))
            documents = []
            for index, item in enumerate(body.commands):
                try:
                    documents.append(check_document(item))
                except ValidationError as error:
                    raise _validation_error(error, ("commands", index)) from error
        except ValidationError as error:
            raise _validation_error(error) from error
        return await run_in_threadpool(run_check, store, actor, documents, body.reportId, prepare_command,
                                       max_event_bytes)

    @app.get("/api/v1/endpoints")
    @app.get("/api/v1/projection-diagnostics")
    def graph(
        request: Request,
        environment: _ENVIRONMENT = None,
        minimum: _QUERY_MINIMUM = None,
        cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    ):
        actor_for(request, "graph:read")
        collection = request.url.path.rsplit("/", 1)[-1]
        return graph_page(store, collection, environment or environment_default, minimum, cursor)

    @app.get("/api/v1/edges")
    @app.get("/api/v1/observations")
    def filtered_graph(
        request: Request,
        environment: _ENVIRONMENT = None,
        provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
        consumer_id: Annotated[Identifier | None, Query(alias="consumerId")] = None,
        namespace: Annotated[Namespace | None, Query(alias="namespace")] = None,
        name: Annotated[DatasetName | None, Query(alias="name")] = None,
        contract_provider_id: Annotated[Identifier | None, Query(alias="contractProviderId")] = None,
        contract_type: Annotated[Identifier | None, Query(alias="contractType")] = None,
        contract_id: Annotated[Identifier | None, Query(alias="contractId")] = None,
        minimum: _QUERY_MINIMUM = None,
        cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    ):
        actor_for(request, "graph:read")
        collection = request.url.path.rsplit("/", 1)[-1]
        filters = {"providerId": provider_id, "consumerId": consumer_id, "namespace": namespace, "name": name,
                   "contractProviderId": contract_provider_id, "contractType": contract_type, "contractId": contract_id}
        return graph_page(store, collection, environment or environment_default, minimum, cursor, filters)

    @app.get("/api/v1/discovery/endpoints")
    def discover_endpoints(request: Request, environment: _ENVIRONMENT = None,
                           split: Annotated[int, Query(ge=0, le=MAX_SPLIT)] = 0, minimum: _QUERY_MINIMUM = None):
        actor_for(request, "graph:read")
        return endpoint_groups(store, environment, split, minimum)

    @app.get("/api/v1/discovery/scopes")
    def discover_scopes(request: Request, source_id: Annotated[Identifier, Query(alias="sourceId")],
                        split: Annotated[int, Query(ge=0, le=MAX_SPLIT)] = 0, minimum: _QUERY_MINIMUM = None):
        # Refusals are diagnostics, which only operators read.
        actor_for(request, "diagnostics:read")
        return scope_suggestions(store, source_id, split, minimum)

    @app.get("/api/v1/contracts")
    def contracts(
        request: Request,
        provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
        contract_type: Annotated[Identifier | None, Query(alias="type")] = None,
        contract_id: Annotated[Identifier | None, Query(alias="id")] = None,
        version: Annotated[Identifier | None, Query(alias="version")] = None,
        minimum: _QUERY_MINIMUM = None,
        cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    ):
        actor_for(request, "graph:read")
        filters = {"providerId": provider_id, "type": contract_type, "id": contract_id, "version": version}
        return list_contracts(store, filters, minimum, cursor)

    interface = Path(interface_root) if interface_root is not None else _INTERFACE
    interface_headers = _interface_headers(auth)

    @app.middleware("http")
    async def protect_interface(request: Request, call_next):
        response = await call_next(request)
        # Every interface response, including errors, carries the policy that keeps the page's scripts its own.
        if request.url.path == "/ui" or request.url.path.startswith("/ui/"):
            response.headers.update(interface_headers)
        return response

    @app.get("/ui", include_in_schema=False)
    def interface_root_page():
        return RedirectResponse("/ui/", status_code=307)

    @app.get("/ui/{path:path}", include_in_schema=False)
    def interface_page(path: str):
        index = interface / "index.html"
        if not index.is_file():
            return HTMLResponse(_NOT_BUILT, status_code=404)
        parts = PurePosixPath(path).parts
        if any(part in (".", "..") or part.startswith(".") for part in parts):
            return HTMLResponse("Not found", status_code=404)
        target = interface.joinpath(*parts) if parts else index
        if parts and target.is_file():
            # Built assets carry a content hash in their names, so they never change under one name.
            cache = "public, max-age=31536000, immutable" if parts[0] == "assets" else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        if parts and "." in parts[-1]:
            return HTMLResponse("Not found", status_code=404)
        # Any other path is a route inside the interface, which the page itself resolves.
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/v1/sign-in")
    def sign_in_options(request: Request):
        # Read before anyone signs in, so it names only what a browser needs to start signing in.
        local = auth.mode == "development" and request.url.hostname in _LOOPBACK
        return {"issuers": auth.browser_sign_in, "localSignIn": local}

    def local_sign_in(request):
        if auth.mode != "development":
            raise ServiceError(404, "local_sign_in_unavailable", "Local sign-in needs a service with development tokens")
        # The address the browser used, not the peer: inside a container, requests arrive from its network. A loopback
        # name also refuses pages that reach the service through a name of their own.
        if request.url.hostname not in _LOOPBACK:
            raise ServiceError(403, "local_sign_in_refused",
                               "Local sign-in works only when the service is addressed as 127.0.0.1, localhost or ::1")

    @app.get("/api/v1/local-sign-in")
    def local_principals(request: Request):
        local_sign_in(request)
        return {"principals": [{"subject": subject, "permissions": sorted(actor.permissions),
                                "partyIds": sorted(actor.party_ids)} for subject, actor in auth.local_principals().items()]}

    @app.post("/api/v1/local-sign-in")
    async def local_token(request: Request):
        local_sign_in(request)
        try:
            chosen = LocalSignIn.model_validate(_json(await _body(request, 4096)))
        except ValidationError as error:
            raise _validation_error(error) from error
        token = auth.local_token(chosen.subject)
        if token is None:
            raise ServiceError(404, "principal_not_found", "No local principal has that subject", path="/subject")
        return {"subject": chosen.subject, "token": token}

    @app.get("/api/v1/session")
    def session(request: Request):
        # Any signed-in principal may learn its own grants, so the interface can show what they allow.
        actor = auth.authenticate(request.headers.get("authorization"))
        result = {"subject": actor.subject, "permissions": sorted(actor.permissions), "partyIds": sorted(actor.party_ids),
                  "developmentSignIn": auth.mode == "development"}
        if actor.source_id is not None:
            result["sourceId"] = actor.source_id
        if actor.name is not None:
            result["name"] = actor.name
        return result

    @app.get("/api/v1/reports")
    def reports(request: Request, environment: _ENVIRONMENT = None,
                report_end: Annotated[str | None, Query(alias="reportEnd", max_length=64)] = None,
                minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        return list_reports(store, environment, report_end, minimum, cursor)

    @app.get("/api/v1/agreements")
    def agreements(request: Request, at: _TIME = None,
                   provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
                   consumer_id: Annotated[Identifier | None, Query(alias="consumerId")] = None,
                   status: AgreementStatus | None = None, minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        return list_agreements(store, at, provider_id, consumer_id, status, minimum, cursor)

    @app.get("/api/v1/neighbourhood")
    def neighbourhood(request: Request, endpoint_id: Annotated[Identifier, Query(alias="endpointId")],
                      minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        return read_neighbourhood(store, endpoint_id, minimum, cursor)

    @app.get("/api/v1/consumers")
    def consumers(request: Request,
                  namespace: Annotated[Namespace | None, Query(alias="namespace")] = None,
                  name: Annotated[DatasetName | None, Query(alias="name")] = None,
                  provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
                  endpoint_id: Annotated[Identifier | None, Query(alias="endpointId")] = None,
                  role: Literal["provider", "consumer"] | None = None,
                  contract_type: Annotated[Identifier | None, Query(alias="type")] = None,
                  contract_id: Annotated[Identifier | None, Query(alias="id")] = None,
                  at: _TIME = None, since: _TIME = None, minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        subject = {"namespace": namespace, "name": name, "providerId": provider_id, "endpointId": endpoint_id,
                   "role": role, "type": contract_type, "id": contract_id}
        return read_consumers(store, subject, at, since, minimum, cursor)

    def _export(file):
        name, media_type, body = file
        return Response(body, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                              "Cache-Control": "no-store"})

    @app.get("/api/v1/exports/consumers")
    def consumer_export(request: Request, file_format: Annotated[Literal[FORMATS], Query(alias="format")],
                        namespace: Annotated[Namespace | None, Query(alias="namespace")] = None,
                        name: Annotated[DatasetName | None, Query(alias="name")] = None,
                        provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
                        endpoint_id: Annotated[Identifier | None, Query(alias="endpointId")] = None,
                        role: Literal["provider", "consumer"] | None = None,
                        contract_type: Annotated[Identifier | None, Query(alias="type")] = None,
                        contract_id: Annotated[Identifier | None, Query(alias="id")] = None,
                        at: _TIME = None, since: _TIME = None, minimum: _QUERY_MINIMUM = None):
        # A file that holds a whole register is a different act from reading a page, so it has its own grant.
        actor_for(request, "register:export")
        subject = {"namespace": namespace, "name": name, "providerId": provider_id, "endpointId": endpoint_id,
                   "role": role, "type": contract_type, "id": contract_id}
        return _export(export_consumers(store, subject, file_format, _time(store.clock()), at, since, minimum))

    @app.get("/api/v1/exports/transfers")
    def transfer_export(request: Request, file_format: Annotated[Literal[FORMATS], Query(alias="format")],
                        direction: Literal["inbound", "outbound"] | None = None, at: _TIME = None, since: _TIME = None,
                        minimum: _QUERY_MINIMUM = None):
        actor_for(request, "register:export")
        return _export(export_transfers(store, direction, file_format, _time(store.clock()), at, since, minimum))

    @app.get("/api/v1/transfers")
    def transfers(request: Request, direction: Literal["inbound", "outbound"] | None = None, at: _TIME = None,
                  since: _TIME = None, minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        return read_transfers(store, direction, at, since, minimum, cursor)

    @app.get("/api/v1/impact")
    def impact(request: Request, provider_id: Annotated[Identifier | None, Query(alias="providerId")] = None,
               namespace: Annotated[Namespace | None, Query(alias="namespace")] = None,
               name: Annotated[DatasetName | None, Query(alias="name")] = None,
               attribute: Annotated[list[Identifier] | None, Query(alias="attribute", max_length=MAX_ATTRIBUTES)] = None,
               contract_type: Annotated[Identifier | None, Query(alias="type")] = None,
               contract_id: Annotated[Identifier | None, Query(alias="id")] = None,
               from_version: Annotated[Identifier | None, Query(alias="fromVersion")] = None,
               to_version: Annotated[Identifier | None, Query(alias="toVersion")] = None,
               at: _TIME = None, since: _TIME = None, minimum: _QUERY_MINIMUM = None, cursor: _CURSOR = None):
        actor_for(request, "graph:read")
        change = {"providerId": provider_id, "namespace": namespace, "name": name, "attribute": attribute,
                  "type": contract_type, "id": contract_id, "fromVersion": from_version, "toVersion": to_version}
        return read_impact(store, change, at, since, minimum, cursor)

    @app.get("/api/v1/contracts/adoption")
    def adoption(request: Request, provider_id: _PROVIDER, contract_type: _TYPE, contract_id: _ID,
                 at: Annotated[str | None, Query(max_length=64)] = None,
                 since: Annotated[str | None, Query(max_length=64)] = None, minimum: _QUERY_MINIMUM = None):
        actor_for(request, "graph:read")
        return read_adoption(store, provider_id, contract_type, contract_id, at, since, minimum)

    @app.get("/api/v1/classifications")
    def classification(request: Request, provider_id: _PROVIDER, namespace: _DATASET_NAMESPACE, name: _DATASET_NAME,
                       minimum: _QUERY_MINIMUM = None):
        actor_for(request, "graph:read")
        return read_classification(store, provider_id, namespace, name, minimum)

    @app.get("/api/v1/operator/contract-documents")
    def contract_document(request: Request, provider_id: _PROVIDER, contract_type: _TYPE, contract_id: _ID,
                          version: _VERSION):
        # Documents may hold sensitive terms, so only operators read them. Readers see the parsed record.
        actor_for(request, "diagnostics:read")
        return read_contract_document(store, provider_id, contract_type, contract_id, version)

    @app.get("/api/v1/awaiting")
    def awaiting_parties(request: Request,
                         party_ids: Annotated[list[Identifier], Query(alias="partyId", min_length=1, max_length=50)],
                         lapsing_within: Annotated[int, Query(alias="lapsingWithin", ge=1, le=MAX_WINDOW_DAYS)] =
                         DEFAULT_WINDOW_DAYS,
                         minimum: _QUERY_MINIMUM = None):
        actor_for(request, "graph:read")
        return awaiting(store, party_ids, lapsing_within, minimum)

    @app.get("/api/v1/agreements/{agreement_id:path}")
    def agreement_history(request: Request, agreement_id: str, minimum: _QUERY_MINIMUM = None):
        actor_for(request, "graph:read")
        return read_agreement(store, agreement_id, minimum)

    @app.get("/api/v1/evidence/{receipt_id}")
    def evidence(request: Request, receipt_id: UUID):
        actor_for(request, "graph:read")
        return Response(read_evidence(store, receipt_id), media_type="application/json")

    @app.get("/api/v1/operator/diagnostics/{receipt_id}")
    def diagnostic(request: Request, receipt_id: UUID):
        actor_for(request, "diagnostics:read")
        return read_diagnostic(store, receipt_id)

    @app.post("/api/v1/operator/event-corrections")
    async def correct(request: Request):
        actor = actor_for(request, "evidence:correct")
        raw = await _body(request, max_event_bytes)
        document = _json(raw)
        try:
            command = EventCorrection.model_validate(document)
        except ValidationError as error:
            raise _validation_error(error) from error
        if command.action == "replace":
            try:
                validate_run_event(document["replacement"])
            except ContractError as error:
                raise ServiceError(422, error.code, "Replacement is not a supported run event",
                                   path=_pointer(("replacement", *error.path))) from error
        try:
            status, result = await run_in_threadpool(store.correct, actor, document, raw.decode("utf-8"))
        except DataError as error:
            raise ServiceError(422, "invalid_request", "Correction contains values outside the storage format") from error
        return JSONResponse(result, status_code=status)

    @app.post("/api/v1/operator/projection/rebuild")
    def rebuild(request: Request):
        actor_for(request, "projection:rebuild")
        return rebuild_projection(store)

    @app.post("/api/v1/operator/evidence/reduce-raw")
    def reduce_raw(request: Request, before: str):
        actor_for(request, "evidence:retain")
        try:
            instant = Instant.parse(before)
            cutoff = datetime.fromisoformat(instant.isoformat())
            # Receipt times have microsecond precision. Round the strict upper bound up.
            if len(instant.fraction) > 6:
                cutoff += timedelta(microseconds=1)
        except (ValueError, OverflowError) as error:
            raise ServiceError(422, "invalid_request", "Raw retention cutoff must be a UTC instant with an offset",
                               path="/before") from error
        return store.reduce_raw(cutoff)

    async def report_request(request):
        document = _json(await _body(request, max_event_bytes))
        try:
            return ReportRequest.model_validate(document)
        except ValidationError as error:
            raise _validation_error(error) from error

    @app.post("/api/v1/discovery/agreements")
    async def discover_agreements(request: Request):
        actor_for(request, "graph:read")
        document = _json(await _body(request, max_event_bytes))
        try:
            draft_request = DraftRequest.model_validate(document)
        except ValidationError as error:
            raise _validation_error(error) from error
        return await run_in_threadpool(agreement_drafts, store, draft_request, environment_default)

    @app.post("/api/v1/reports/preview")
    async def preview_report(request: Request, finding: Finding | None = None):
        actor_for(request, "graph:read")
        return await run_in_threadpool(preview, store, await report_request(request), environment_default, finding)

    @app.post("/api/v1/reports")
    async def issue(request: Request):
        actor = actor_for(request, "report:issue")
        status, result = await run_in_threadpool(issue_report, store, actor, await report_request(request), environment_default)
        return JSONResponse(result, status_code=status)

    @app.get("/api/v1/reports/{report_id}")
    def issued(request: Request, report_id: UUID, finding: Finding | None = None):
        actor_for(request, "graph:read")
        return read_report(store, report_id, finding)

    @app.get("/api/v1/policies")
    def policies(request: Request, policy_id: Annotated[Identifier | None, Query(alias="policyId")] = None,
                 version: Annotated[int | None, Query(alias="policyVersion", ge=1, le=2**31 - 1)] = None,
                 environment: _ENVIRONMENT = None):
        actor_for(request, "graph:read")
        if version is not None and policy_id is None:
            raise ServiceError(422, "invalid_request", "A policy version needs a policy ID", path="/policyVersion")
        return list_policies(store, policy_id, version, environment)

    @app.post("/api/v1/policy-checks")
    async def policy_check(request: Request):
        """Check a policy against a report. A failing policy is a result, not an error, and nothing is recorded."""
        actor_for(request, "graph:read")
        try:
            body = PolicyCheckRequest.model_validate(_json(await _body(request, max_event_bytes)))
        except ValidationError as error:
            raise _validation_error(error) from error
        return await run_in_threadpool(check_policy, store, body, environment_default, newest_report)

    @app.get("/api/v1/reports/{report_id}/policies")
    def policies_of_report(request: Request, report_id: UUID):
        """A scheduled report's stored policy results, or for any other report the applicable policies' results now."""
        actor_for(request, "graph:read")
        return report_policies(store, str(report_id))

    @app.get("/api/v1/operator/deliveries")
    def deliveries(request: Request, status: Literal["pending", "delivered", "failed", "gone"] | None = None,
                   schedule_id: Annotated[Identifier | None, Query(alias="scheduleId")] = None, cursor: _CURSOR = None):
        actor_for(request, "operator:read")
        return list_deliveries(store, status, schedule_id, cursor)

    @app.get("/api/v1/schedules")
    def schedules(request: Request):
        actor_for(request, "graph:read")
        return list_schedules(store)

    @app.get("/api/v1/schedules/{schedule_id}/runs")
    def schedule_runs(request: Request, schedule_id: Identifier, cursor: _TIME = None):
        actor_for(request, "graph:read")
        before = None
        if cursor is not None:
            try:
                before = datetime.fromisoformat(Instant.parse(cursor).isoformat())
            except (ValueError, OverflowError):
                raise ServiceError(422, "invalid_cursor", "The cursor is not a run time", path="/cursor") from None
        return list_runs(store, schedule_id, before)

    @app.get("/api/v1/findings/{finding_id}")
    def finding(request: Request, finding_id: UUID):
        actor_for(request, "graph:read")
        return finding_history(store, finding_id)

    return app


class ConfigurationError(SystemExit):
    """Stop startup with a one-line message instead of a traceback."""

    def __init__(self, message):
        super().__init__(f"glineage: {message}")


def _setting(name, default, parse, valid, expected):
    raw = os.environ.get(name, default)
    try:
        value = parse(raw.strip())
    except ValueError:
        value = None
    if value is None or not valid(value):
        raise ConfigurationError(f"{name} must be {expected}, not {raw!r}")
    return value


def from_env() -> FastAPI:
    dsn = os.environ.get("GLINEAGE_DSN")
    auth_file = os.environ.get("GLINEAGE_AUTH_FILE")
    if not dsn or not auth_file:
        raise ConfigurationError("Set GLINEAGE_DSN and GLINEAGE_AUTH_FILE before starting the service")
    try:
        config = AuthConfig.model_validate_json(Path(auth_file).read_bytes())
        auth = Authenticator(config)
    except OSError as error:
        raise ConfigurationError(f"Cannot read GLINEAGE_AUTH_FILE: {error.strerror or error}") from None
    except ValidationError as error:
        issue = error.errors(include_input=False)[0]
        location = ".".join(str(part) for part in issue["loc"])
        raise ConfigurationError(f"Invalid authentication configuration at {location or 'the top level'}: {issue['msg']}") from None
    except ValueError as error:
        raise ConfigurationError(f"Invalid authentication configuration: {error}") from None
    if config.mode == "development" and os.environ.get("GLINEAGE_ENABLE_DEV_TOKENS") != "1":
        raise ConfigurationError("Local development tokens require GLINEAGE_ENABLE_DEV_TOKENS=1")
    positive, ratio = "a positive integer", "a number from 0 to 1"
    settings = {
        "max_event_bytes": _setting("GLINEAGE_MAX_EVENT_BYTES", str(_DEFAULT_MAX_BYTES), int, lambda v: v > 0, positive),
        "transit_window": _setting("GLINEAGE_TRANSIT_WINDOW_SECONDS", "86400", int, lambda v: 0 < v < 2**63, positive),
        "heartbeat_seconds": _setting("GLINEAGE_HEARTBEAT_SECONDS", "86400", int, lambda v: v > 0, positive),
        "cadence_tolerance": _setting("GLINEAGE_CADENCE_TOLERANCE", "0.2", float, lambda v: isfinite(v) and v >= 0,
                                      "a finite, nonnegative number"),
        "volume_tolerance": _setting("GLINEAGE_VOLUME_TOLERANCE", "0", int, lambda v: v >= 0, "a nonnegative integer"),
        "low_coverage_threshold": _setting("GLINEAGE_LOW_COVERAGE_THRESHOLD", "0.8", float, lambda v: 0 <= v <= 1, ratio),
        "pool_size": _setting("GLINEAGE_DB_POOL_SIZE", str(_DEFAULT_POOL_SIZE), int, lambda v: v >= 2, "an integer of at least 2"),
        "contract_adapters": _setting(
            "GLINEAGE_CONTRACT_ADAPTERS", ",".join(DEFAULT_ADAPTERS), parse_adapter_setting, lambda v: True,
            "a comma-separated list of contract types, each named once, from " + ", ".join(sorted(KNOWN_ADAPTERS)),
        ),
    }
    webhooks_file = os.environ.get("GLINEAGE_WEBHOOKS_FILE")
    if webhooks_file:
        try:
            settings["webhooks"] = load_targets(webhooks_file)
        except ValueError as error:
            raise ConfigurationError(f"GLINEAGE_WEBHOOKS_FILE: {error}") from None
    try:
        environment = TypeAdapter(Identifier).validate_python(os.environ.get("GLINEAGE_DEFAULT_ENVIRONMENT", "production"))
    except ValidationError:
        raise ConfigurationError("GLINEAGE_DEFAULT_ENVIRONMENT must be a nonempty identifier") from None
    return create_app(dsn, auth, default_environment=environment, **settings)
