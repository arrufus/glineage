"""Command-line client for the GLineage HTTP API."""

import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import cli_backfill, cli_onboarding as onboarding, cli_policies, cli_registers, cli_registry
from .harvest import cli as cli_harvest


_REGISTRY = "/api/v1/registry/commands"
_REPORTS = "/api/v1/reports"
_OPERATOR = "/api/v1/operator"
_COVERAGE = "/api/v1/coverage/commands"
_CONTRACTS = "/api/v1/contracts"
_MEDIA_TYPES = {".json": "application/json", ".yaml": "application/yaml", ".yml": "application/yaml"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _command_file(args):
    raw = args.file.read_bytes()
    document = json.loads(raw.decode("utf-8"))
    if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 1:
        raise ValueError("Expected a version 1 registry command file")
    if document.get("kind") != args.kind:
        raise ValueError(f"This command expects a file with kind {args.kind}")
    if not isinstance(document.get("commandId"), str) or not document["commandId"].strip():
        raise ValueError("A registry command file requires a stable commandId")
    return "POST", _REGISTRY, raw


def _contract_file(args):
    """Add a contract document to its registration command, so CI can keep the two files apart."""
    document = json.loads(args.file.read_bytes().decode("utf-8"))
    if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 1:
        raise ValueError("Expected a version 1 registry command file")
    if document.get("kind") != "register_contract":
        raise ValueError("This command expects a file with kind register_contract")
    if not isinstance(document.get("commandId"), str) or not document["commandId"].strip():
        raise ValueError("A registry command file requires a stable commandId")
    data = document.get("data")
    if not isinstance(data, dict):
        raise ValueError("A contract command file needs a data object")
    if "document" in data or "mediaType" in data:
        raise ValueError("Leave document and mediaType out of the command file. The CLI adds them from --document")
    media_type = _MEDIA_TYPES.get(args.document.suffix.lower())
    if media_type is None:
        raise ValueError("Name a contract document ending in .json, .yaml or .yml")
    try:
        # Exact bytes: newline translation would change the document and its digest.
        text = args.document.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("The contract document is not UTF-8 text") from None
    command = {**document, "data": {**data, "mediaType": media_type, "document": text}}
    # Sorted, compact JSON: the same two files always send the same bytes, so a repeat returns the original receipt.
    return "POST", _REGISTRY, json.dumps(command, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _contract_query(args, path):
    params = {
        key: value for key, value in {
            "providerId": args.provider, "type": args.contract_type, "id": args.contract_id,
            "version": args.contract_version, "minCheckpoint": getattr(args, "min_checkpoint", None),
            "cursor": getattr(args, "cursor", None),
        }.items() if value is not None
    }
    return "GET", path + ("?" + urlencode(params) if params else ""), None


def _query(path, **params):
    present = {key: value for key, value in params.items() if value is not None}
    return "GET", path + ("?" + urlencode(present) if present else ""), None


def _awaiting_query(args):
    params = [("partyId", party) for party in args.party]
    params += [(key, value) for key, value in (("lapsingWithin", args.lapsing_within),
                                               ("minCheckpoint", args.min_checkpoint)) if value is not None]
    return "GET", "/api/v1/awaiting?" + urlencode(params), None


def _show_awaiting(result):
    print(f"Awaiting {', '.join(result['partyIds'])} at {result['at']} (checkpoint {result['checkpoint']})")
    sections = (("To activate", "toActivate", "proposed {proposedAt} by {proposedBy} for {proposalPartyIds}"),
                ("Awaiting the provider", "awaitingProvider", "proposed {proposedAt}, awaits {providerPartyId}"),
                (f"Lapsing within {result['lapsingWithin']} days", "lapsing", "ends {endsAt}, {reason}"))
    for title, key, detail in sections:
        print(f"{title}: {len(result[key]) or 'none'}")
        for item in result[key]:
            fields = {**item, "proposalPartyIds": ", ".join(item["proposalPartyIds"])}
            print(f"  {item['agreementId']} revision {item['revisionId']}  {item['providerId']} → {item['consumerId']}  "
                  + detail.format(**fields))


def _show_list(result):
    """Print a report, agreement or neighbourhood listing, or return False for anything else."""
    items = result.get("items") if isinstance(result, dict) else None
    if isinstance(result, dict) and "endpoint" in result and "edges" in result:
        endpoint = result["endpoint"]
        print(f"{endpoint['endpointId']} ({endpoint['environment']}) at checkpoint {result['checkpoint']}")
        for edge in result["edges"]:
            other, arrow = (edge["consumerId"], "→") if edge["direction"] == "outgoing" else (edge["providerId"], "←")
            print(f"  {arrow} {other}  {edge['dataset']['namespace']} / {edge['dataset']['name']}")
    elif isinstance(items, list) and items and all("reportId" in item and "findingCounts" in item for item in items):
        print(f"Issued reports at checkpoint {result['checkpoint']}")
        for item in items:
            counts = item["findingCounts"]
            primary = ", ".join(f"{count} {code}" for code, count in counts["byPrimary"].items() if count)
            print(f"{item['reportId']}  {item['environment']} through {item['reportEnd']}  {item['ruleVersion']}  "
                  f"issued {item['issuedAt']} by {item['issuedBy']}  {primary or 'no findings'}")
    elif isinstance(items, list) and items and all("agreementId" in item and "status" in item for item in items):
        print(f"Agreements at {result['at']} (checkpoint {result['checkpoint']})")
        for item in items:
            print(f"{item['agreementId']}  {item['providerId']} → {item['consumerId']}  {item['status']}  "
                  f"revision {item['revision']['revisionId']} of {item['revisions']}")
    else:
        return False
    if isinstance(result, dict) and "cursor" in result:
        print(f"More with --cursor {result['cursor']}")
    return True


def _classification_query(args):
    params = {"providerId": args.provider, "namespace": args.namespace, "name": args.name}
    if args.min_checkpoint is not None:
        params["minCheckpoint"] = args.min_checkpoint
    return "GET", "/api/v1/classifications?" + urlencode(params), None


def _label(classification):
    """A classification in a few words: its label, and whether the list holds it."""
    if "label" not in classification:
        return "unclassified"
    return classification["label"] + ("" if classification["onList"] else " (off the list)")


def _claim_line(claim):
    """One line for a claim that doesn't match the classification, or None for one that does."""
    if claim["status"] == "differs":
        return (f"Classification claim at {claim['eventTime']}: {claim['label']}, "
                f"but the dataset is classified {claim['classification']}")
    if claim["status"] == "unverifiable":
        return f"Classification claim at {claim['eventTime']}: {claim['label']}, which can't be checked: the dataset is unclassified"
    return None


def _show_classification(result):
    dataset = result["dataset"]
    classification = result["classification"]
    print(f"Classification of {dataset['namespace']} / {dataset['name']} from {result['providerId']} "
          f"at checkpoint {result['checkpoint']}")
    line = f"  {_label(classification)}"
    if "label" in classification:
        line += f", rank {classification['rank']}, from the {classification['source']}"
    if override := classification.get("override"):
        line += f" set by {override['subject']}: {override['reason']}"
    print(line)
    for item in classification.get("contracts", []):
        given = item.get("label", "no label")
        paths = ", ".join(_path(path) for path in item.get("properties", []))
        print(f"  Contract {item['type']} {item['id']} {item['version']} · {item['dataset']} ({item['join']}): {given}"
              + (f" on {paths}" if paths else ""))
    for item in result["overrides"]:
        print(f"  Override at {item['receivedAt']} by {item['subject']}: {item['classification'] or 'cleared'} · {item['reason']}")
    if scale := result.get("scale"):
        print(f"  List, lowest first: {', '.join(scale['labels'])}")


def _adoption_query(args):
    params = {
        key: value for key, value in {
            "providerId": args.provider, "type": args.contract_type, "id": args.contract_id, "at": args.at,
            "since": args.since, "minCheckpoint": args.min_checkpoint,
        }.items() if value is not None
    }
    return "GET", f"{_CONTRACTS}/adoption?" + urlencode(params), None


def _pins(pins):
    return ", ".join(pin["version"] if "version" in pin else f"{pin['versionRange']['min']} to {pin['versionRange']['max']}"
                     for pin in pins)


def _show_adoption(result):
    contract = result["contract"]
    print(f"Adoption of {contract['type']} {contract['id']} from {contract['providerId']} at {result['at']} "
          f"(checkpoint {result['checkpoint']})")
    registered = ", ".join(result["registeredVersions"]) or "none"
    superseded = ", ".join(f"{item['version']} from {item['effectiveAt']}" for item in result["supersededVersions"])
    print(f"Registered {registered}" + (f" · superseded {superseded}" if superseded else ""))
    for item in result["consumers"]:
        agreement = item["agreement"]
        movement = item["movement"]
        seen = f"{movement['observations']} observations"
        if "latestEventTime" in movement:
            seen += f", latest {movement['latestEventTime']}"
        if movement["claimedVersions"]:
            seen += f", claimed {', '.join(movement['claimedVersions'])}"
        lag = " · version lag" if item["versionLag"] else ""
        print(f"  {item['consumerId']}  {agreement['agreementId']} {agreement['revisionId']}  pins {_pins([item['pin']])}  "
              f"{item['status']}{lag} · {seen}")
    print(f"Changes since {result['since']}" + ("" if result["changes"] else ": none"))
    for item in result["changes"]:
        if item["change"] == "superseded":
            print(f"  {item['at']}  {item['version']} superseded")
        elif item["change"] == "amended":
            print(f"  {item['at']}  {item['consumerId']} moved from {_pins(item['previous']['pins'])} "
                  f"to {_pins(item['pins'])} ({item['agreement']['agreementId']} {item['agreement']['revisionId']})")
        else:
            print(f"  {item['at']}  {item['consumerId']} {item['change']} pinning {_pins(item['pins'])} "
                  f"({item['agreement']['agreementId']} {item['agreement']['revisionId']})")


def _report_request(args):
    payload = {
        key: value for key, value in {
            "reportEnd": args.at, "environment": args.environment,
            "lookbackSeconds": args.lookback_seconds, "minCheckpoint": args.min_checkpoint,
        }.items() if value is not None
    }
    path = _REPORTS if args.action == "issue" else f"{_REPORTS}/preview"
    if args.finding:
        path += "?" + urlencode({"finding": args.finding})
    return "POST", path, json.dumps(payload).encode("utf-8")


def _coverage_file(args):
    raw = args.file.read_bytes()
    document = json.loads(raw.decode("utf-8"))
    if not isinstance(document, dict) or document.get("kind") != args.action:
        raise ValueError(f"This command expects a file with kind {args.action}")
    if not isinstance(document.get("commandId"), str) or not document["commandId"].strip():
        raise ValueError("A coverage command file requires a stable commandId")
    return "POST", _COVERAGE, raw


# The filters `graph edges` and `graph observations` take, by flag and query parameter.
_GRAPH_FILTERS = (("--provider", "providerId", "Only edges from this provider"),
                  ("--consumer", "consumerId", "Only edges to this consumer"),
                  ("--namespace", "namespace", "With --name, only edges for this dataset"),
                  ("--name", "name", "With --namespace, only edges for this dataset"),
                  ("--contract-provider", "contractProviderId",
                   "With --contract-type and --contract-id, only edges for datasets the contract describes"),
                  ("--contract-type", "contractType", None), ("--contract-id", "contractId", None))


def _graph_request(args):
    filters = {name: getattr(args, flag[2:].replace("-", "_"), None) for flag, name, _ in _GRAPH_FILTERS}
    params = {
        key: value for key, value in {
            "environment": args.environment, **filters, "minCheckpoint": args.min_checkpoint, "cursor": args.cursor,
        }.items() if value is not None
    }
    return "GET", args.path + ("?" + urlencode(params) if params else ""), None


def _get_request(args):
    path = args.prefix + quote(args.id, safe="")
    query = {
        key: value for key, value in {
            "minCheckpoint": getattr(args, "min_checkpoint", None), "finding": getattr(args, "finding", None),
        }.items() if value is not None
    }
    if query:
        path += "?" + urlencode(query)
    return "GET", path, None


def _parser():
    parser = argparse.ArgumentParser(prog="glineage", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('glineage')}")
    parser.add_argument("--url", default=os.environ.get("GLINEAGE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--auth-file", type=Path, help="Read a token from a local development auth file")
    parser.add_argument("--principal", help="Select a principal from the development auth file")
    parser.add_argument("--json", action="store_true", help="Write machine-readable JSON")
    parser.add_argument("--wait", type=float, default=10, help="Seconds to wait for a pending checkpoint")
    groups = parser.add_subparsers(dest="group", required=True)
    endpoint = groups.add_parser("endpoint").add_subparsers(dest="action", required=True)
    source = groups.add_parser("source").add_subparsers(dest="action", required=True)
    agreement = groups.add_parser("agreement").add_subparsers(dest="action", required=True)
    report = groups.add_parser("report").add_subparsers(dest="action", required=True)
    finding = groups.add_parser("finding").add_subparsers(dest="action", required=True)
    evidence = groups.add_parser("evidence").add_subparsers(dest="action", required=True)
    graph = groups.add_parser("graph").add_subparsers(dest="action", required=True)
    operator = groups.add_parser("operator").add_subparsers(dest="action", required=True)
    coverage = groups.add_parser("coverage").add_subparsers(dest="action", required=True)
    contract = groups.add_parser("contract").add_subparsers(dest="action", required=True)
    classification = groups.add_parser("classification").add_subparsers(dest="action", required=True)
    session = groups.add_parser("session").add_subparsers(dest="action", required=True)
    session.add_parser("show", help="Show the signed-in principal and its grants").set_defaults(
        prepare=lambda args: ("GET", "/api/v1/session", None))
    scale = classification.add_parser("scale", help="Set the classification list").add_subparsers(dest="scale_action",
                                                                                                  required=True)

    for group, action, kind in (
        (endpoint, "register", "register_endpoint"), (endpoint, "alias", "set_alias"), (endpoint, "map", "register_mapping"),
        (coverage, "register", "register_scope"), (coverage, "close", "close_scope"),
        (agreement, "amend", "amend_agreement"), (agreement, "suspend", "suspend_agreement"),
        (agreement, "terminate", "terminate_agreement"), (agreement, "supersede", "supersede_contract_version"),
        (classification, "set", "set_dataset_classification"), (scale, "set", "set_classification_scale"),
    ):
        command = group.add_parser(action)
        command.add_argument("file", type=Path)
        command.set_defaults(kind=kind, prepare=_command_file)

    # Commands that take a command file, or flags that build one.
    registered = source.add_parser("register", help="Register a source from a command file, or from flags")
    registered.add_argument("file", type=Path, nargs="?")
    registered.add_argument("--source-id")
    registered.add_argument("--environment")
    registered.add_argument("--job-scope", nargs=2, action="append", metavar=("NAMESPACE", "NAME"),
                            help="A job scope. Repeat for more. Registering a source again replaces its binding.")
    registered.add_argument("--save", type=Path, help="Write the command to this folder before sending it")
    registered.set_defaults(kind="register_source", prepare=onboarding.file_or_flags(
        _command_file, onboarding.source_command, ("source_id", "environment", "job_scope")))
    activated = agreement.add_parser("activate", help="Activate a revision from a command file, or from flags")
    activated.add_argument("file", type=Path, nargs="?")
    activated.add_argument("--agreement-id")
    activated.add_argument("--revision-id")
    activated.add_argument("--effective-at", help="RFC 3339 time the activation takes effect. Defaults to receipt.")
    activated.add_argument("--save", type=Path, help="Write the command to this folder before sending it")
    activated.set_defaults(kind="activate_agreement", prepare=onboarding.file_or_flags(
        _command_file, onboarding.activation_command, ("agreement_id", "revision_id", "effective_at")))
    proposed = agreement.add_parser("propose", help="Propose a revision from a command file, or from a report's draft")
    proposed.add_argument("file", type=Path, nargs="?")
    proposed.add_argument("--report", help="The issued report whose draft to propose")
    proposed.add_argument("--draft", help="The draft ID that discover agreements printed")
    proposed.add_argument("--purpose", help="Why the consumer receives the data. The draft never says.")
    proposed.add_argument("--agreement-id", help="Use this agreement ID in place of the drafted one")
    proposed.add_argument("--revision-id", help="Use this revision ID in place of the drafted one")
    proposed.add_argument("--save", type=Path, help="Write the command to this folder before sending it")
    proposed.set_defaults(kind="propose_agreement", flags_run=onboarding.propose, prepare=onboarding.file_only(
        _command_file, ("report", "draft", "purpose", "agreement_id", "revision_id", "save")))
    imported = agreement.add_parser("import", help="Propose agreements from a usage agreement or a data product document")
    imported.add_argument("file", type=Path, help="A DUAS or ODPS document: .json, .yaml or .yml")
    imported.add_argument("--format", required=True, choices=("duas", "odps"))
    imported.add_argument("--consumer", required=True, help="The consumer endpoint the agreements are for")
    imported.add_argument("--purpose", help="The purpose for items whose document gives none")
    imported.add_argument("--provider", help="With --selector, the provider of a usage agreement that cites no contract")
    imported.add_argument("--selector", nargs=2, action="append", metavar=("NAMESPACE", "NAME"),
                          help="A dataset the usage agreement covers. Repeat for more.")
    imported.add_argument("--save", type=Path, help="Write the command to this folder before sending it")
    imported.set_defaults(prepare=onboarding.import_command)
    onboarding.add_parsers(groups, Path)
    cli_backfill.add_parsers(groups)
    cli_harvest.add_parsers(groups, Path)
    cli_registry.add_parsers(groups, Path)
    cli_registers.add_parsers(groups)
    cli_policies.add_parsers(groups, Path, operator)

    register = contract.add_parser("register", help="Register a contract version from a command file and its document")
    register.add_argument("file", type=Path, help="A register_contract command file without document and mediaType")
    register.add_argument("--document", required=True, type=Path, help="The contract document: .json, .yaml or .yml")
    register.set_defaults(prepare=_contract_file)
    listed = contract.add_parser("show", help="List registered contract versions with their parsed records")
    for flag, dest in (("--provider", "provider"), ("--type", "contract_type"), ("--id", "contract_id"),
                       ("--version", "contract_version")):
        listed.add_argument(flag, dest=dest)
    listed.add_argument("--min-checkpoint", type=int)
    listed.add_argument("--cursor")
    listed.set_defaults(prepare=lambda args: _contract_query(args, _CONTRACTS))
    shown = classification.add_parser("show", help="Show a dataset's classification, its sources and its overrides")
    for flag, dest in (("--provider", "provider"), ("--namespace", "namespace"), ("--name", "name")):
        shown.add_argument(flag, dest=dest, required=True)
    shown.add_argument("--min-checkpoint", type=int)
    shown.set_defaults(prepare=_classification_query)
    adoption = contract.add_parser("adoption", help="Show which consumers pin which versions of one contract")
    for flag, dest in (("--provider", "provider"), ("--type", "contract_type"), ("--id", "contract_id")):
        adoption.add_argument(flag, dest=dest, required=True)
    adoption.add_argument("--at", help="RFC 3339 time to show. Defaults to now.")
    adoption.add_argument("--since", help="RFC 3339 start of the period of changes. Defaults to seven days before --at.")
    adoption.add_argument("--min-checkpoint", type=int)
    adoption.set_defaults(prepare=_adoption_query)
    stored = operator.add_parser("contract-document", help="Print one registered contract document as registered")
    for flag, dest in (("--provider", "provider"), ("--type", "contract_type"), ("--id", "contract_id"),
                       ("--version", "contract_version")):
        stored.add_argument(flag, dest=dest, required=True)
    stored.set_defaults(prepare=lambda args: _contract_query(args, f"{_OPERATOR}/contract-documents"))

    for action in ("heartbeat", "checkpoint", "gap", "repair"):
        command = coverage.add_parser(action)
        command.add_argument("file", type=Path)
        command.set_defaults(prepare=_coverage_file)

    correction = evidence.add_parser("correct")
    correction.add_argument("file", type=Path)
    correction.set_defaults(prepare=lambda args: ("POST", f"{_OPERATOR}/event-corrections", args.file.read_bytes()))
    operator.add_parser("rebuild").set_defaults(prepare=lambda args: ("POST", f"{_OPERATOR}/projection/rebuild", None))
    operator.add_parser("status").set_defaults(prepare=lambda args: ("GET", f"{_OPERATOR}/status", None))
    diagnostic = operator.add_parser("diagnostic")
    diagnostic.add_argument("id")
    diagnostic.set_defaults(prefix=f"{_OPERATOR}/diagnostics/", prepare=_get_request)
    reduce_raw = operator.add_parser("reduce-raw")
    reduce_raw.add_argument("--before", required=True, help="Remove raw bytes received strictly before this RFC 3339 instant")
    reduce_raw.set_defaults(
        prepare=lambda args: ("POST", f"{_OPERATOR}/evidence/reduce-raw?" + urlencode({"before": args.before}), None)
    )

    neighbourhood = graph.add_parser("neighbourhood", help="Show one endpoint and the confirmed edges into and out of it")
    neighbourhood.add_argument("endpoint")
    neighbourhood.add_argument("--min-checkpoint", type=int)
    neighbourhood.add_argument("--cursor")
    neighbourhood.set_defaults(prepare=lambda args: _query("/api/v1/neighbourhood", endpointId=args.endpoint,
                                                           minCheckpoint=args.min_checkpoint, cursor=args.cursor))
    reports = report.add_parser("list", help="List issued reports, newest first")
    reports.add_argument("--environment")
    reports.add_argument("--at", help="Only reports with this RFC 3339 report end")
    reports.add_argument("--min-checkpoint", type=int)
    reports.add_argument("--cursor")
    reports.set_defaults(prepare=lambda args: _query(_REPORTS, environment=args.environment, reportEnd=args.at,
                                                     minCheckpoint=args.min_checkpoint, cursor=args.cursor))
    agreements = agreement.add_parser("list", help="List agreements with their status at a time")
    agreements.add_argument("--at", help="RFC 3339 time for each agreement's status. Defaults to now.")
    agreements.add_argument("--provider")
    agreements.add_argument("--consumer")
    agreements.add_argument("--status")
    agreements.add_argument("--min-checkpoint", type=int)
    agreements.add_argument("--cursor")
    agreements.set_defaults(prepare=lambda args: _query(
        "/api/v1/agreements", at=args.at, providerId=args.provider, consumerId=args.consumer, status=args.status,
        minCheckpoint=args.min_checkpoint, cursor=args.cursor))
    waiting = agreement.add_parser("awaiting", help="What awaits parties: revisions to activate, their own proposals, "
                                                    "and revisions that lapse soon")
    waiting.add_argument("--party", action="append", required=True, help="A party ID. Repeat for more.")
    waiting.add_argument("--lapsing-within", type=int, help="Days ahead to list lapsing revisions, 1 to 366. Default 30.")
    waiting.add_argument("--min-checkpoint", type=int)
    waiting.set_defaults(prepare=_awaiting_query)

    for action in ("endpoints", "edges", "observations", "diagnostics"):
        command = graph.add_parser(action)
        command.add_argument("--environment")
        command.add_argument("--min-checkpoint", type=int)
        command.add_argument("--cursor")
        if action in ("edges", "observations"):
            for flag, _, description in _GRAPH_FILTERS:
                command.add_argument(flag, help=description)
        name = "projection-diagnostics" if action == "diagnostics" else action
        command.set_defaults(path=f"/api/v1/{name}", prepare=_graph_request)

    for action in ("preview", "issue"):
        command = report.add_parser(action)
        command.add_argument("--at", help="RFC 3339 report end")
        command.add_argument("--environment")
        command.add_argument("--lookback-seconds", type=int)
        command.add_argument("--min-checkpoint", type=int)
        command.set_defaults(prepare=_report_request, finding=None)
        if action == "preview":
            command.add_argument("--finding")

    for group, prefix in ((agreement, "/api/v1/agreements/"), (report, _REPORTS + "/"),
                          (finding, "/api/v1/findings/"), (evidence, "/api/v1/evidence/"), (coverage, "/api/v1/evidence/")):
        command = group.add_parser("show")
        command.add_argument("id")
        command.set_defaults(prefix=prefix, prepare=_get_request)
        if group is agreement:
            command.add_argument("--min-checkpoint", type=int)
        if group is report:
            command.add_argument("--finding")
    return parser


def _token(args, url):
    if args.auth_file is None and args.principal is None:
        token = os.environ.get("GLINEAGE_TOKEN")
    else:
        if args.auth_file is None or not args.principal:
            raise ValueError("Use --auth-file and --principal together")
        if url.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Development auth files hold local credentials, so they are sent only to a loopback URL "
                             "such as http://127.0.0.1:8000 or http://localhost:8000")
        config = json.loads(args.auth_file.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or config.get("mode") != "development":
            raise ValueError("Expected a development auth file")
        principals = config.get("principals")
        tokens = config.get("tokens")
        if not isinstance(principals, dict) or args.principal not in principals or not isinstance(tokens, dict):
            raise ValueError("The principal is absent from the development auth file")
        matches = [value for value, subject in tokens.items() if subject == args.principal]
        if len(matches) != 1:
            raise ValueError("Choose a principal with exactly one token, or set GLINEAGE_TOKEN explicitly")
        token = matches[0]
    if not token or not token.isascii() or any(char.isspace() for char in token):
        raise ValueError("Set GLINEAGE_TOKEN, or select a local credential with --auth-file and --principal")
    return token


def _file_or_json(response):
    """An export's bytes, or the JSON document of any other answer, such as a pending one."""
    return response.read() if response.status == 200 else json.load(response)


def _call(base_url, token, method, path, raw, wait, *, local_auth=False, read=json.load):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json" if read is json.load else "*/*"}
    if raw is not None:
        headers["Content-Type"] = "application/json"
    request = Request(base_url.rstrip("/") + path, data=raw, headers=headers, method=method)
    opener = build_opener(ProxyHandler({}), _NoRedirect()) if local_auth else build_opener(_NoRedirect())
    deadline = time.monotonic() + wait
    while True:
        try:
            with opener.open(request, timeout=15) as response:
                result = read(response)
                status = response.status
                retry_after = response.headers.get("Retry-After", "1")
        except HTTPError as error:
            with error:
                try:
                    result = json.load(error)
                except (ValueError, UnicodeDecodeError):
                    result = {"code": "http_error", "message": f"HTTP {error.code}"}
            return error.code, result
        if status != 202 or time.monotonic() >= deadline:
            return status, result
        delay = int(retry_after) if retry_after.isascii() and retry_after.isdecimal() and len(retry_after) < 5 else 1
        time.sleep(min(max(delay, 0.05), max(0, deadline - time.monotonic())))


def _path(path):
    """An attribute path as one name: address.city, or tags[] for an array's items."""
    return "".join(segment if segment == "[]" or index == 0 else "." + segment for index, segment in enumerate(path))


def _contract(check):
    contract = check.get("contract")
    if contract:
        return f"{contract['type']} {contract['id']} {contract['version']}"
    reference = check["contractRef"]
    bounds = reference.get("versionRange")
    version = f"{bounds['min']} to {bounds['max']}" if bounds else reference["version"]
    return f"{reference['type']} {reference['id']} {version}"


def _reason(code):
    return code.replace("_", " ")


def _schema_line(check):
    """One line for a schema check that drifted, added attributes or couldn't be made, or None for a clean one."""
    at = check["eventTime"]
    if check["status"] == "unknown":
        return f"Schema unknown at {at} for {_contract(check)}: {_reason(check['reasonCode'])}"
    parts = []
    if missing := check.get("missing"):
        parts.append("missing " + ", ".join(_path(path) for path in missing))
    parts.extend(f"{_path(item['path'])} {item['expected']} → {item['observed']}" for item in check.get("retyped", []))
    if added := check.get("added"):
        parts.append("added " + ", ".join(_path(path) for path in added))
    if not parts:
        return None
    label = "Schema drift" if check["status"] == "drift" else "Schema conforms"
    return f"{label} at {at} against {_contract(check)}: {'; '.join(parts)}"


def _attribute_line(check):
    """One line for an attribute check outside the permitted list or without evidence, or None when permitted."""
    at = check["eventTime"]
    if check["status"] == "out_of_scope":
        basis = "column lineage" if check["basis"] == "columnLineage" else "input schema"
        return f"Attributes outside the permitted list at {at}: {', '.join(check['outOfScope'])} (from {basis})"
    if check["status"] == "unknown":
        return f"Attributes unknown at {at}: {_reason(check['reasonCode'])}"
    return None


def _show(result):
    if _show_list(result) or cli_registers.show(result):
        return
    if isinstance(result, dict) and "groups" in result and "split" in result:
        onboarding.show_groups(result)
        return
    if isinstance(result, dict) and "suggestions" in result and "registration" in result:
        onboarding.show_scopes(result)
        return
    if isinstance(result, dict) and "drafts" in result and "proposable" in result:
        onboarding.show_drafts(result)
        return
    if isinstance(result, dict) and "proposals" in result and "notProposed" in result:
        onboarding.show_import(result)
        return
    if isinstance(result, dict) and "toActivate" in result and "lapsing" in result:
        _show_awaiting(result)
        return
    if isinstance(result, dict) and "subject" in result and "permissions" in result:
        print(f"Signed in as {result['subject']}: {', '.join(result['permissions']) or 'no grants'}")
        if result["partyIds"]:
            print(f"  Acts for {', '.join(result['partyIds'])}")
        return
    if isinstance(result, dict) and "consumers" in result and "changes" in result:
        _show_adoption(result)
        return
    if isinstance(result, dict) and "classification" in result and "overrides" in result:
        _show_classification(result)
        return
    if isinstance(result, dict) and "rows" in result:
        print(f"Report through {result['reportEnd']} at checkpoint {result['checkpoint']}")
        if coverage := result.get("coverage"):
            for label in ("endpoints", "edges"):
                counts = coverage[label]
                total = counts["total"]
                if total:
                    suffix = " · low coverage" if label == "edges" and coverage["lowEdgeCoverage"] else ""
                    # Reports from M16 count harvested coverage. Earlier reports have no such count.
                    harvested = f"{counts['harvested']} harvested · " if counts.get("harvested") else ""
                    print(f"{label.title()}  {counts['instrumented']}/{total} instrumented · {harvested}"
                          f"{counts['silent']} silent · {counts['unobserved']} unobserved{suffix}")
                else:
                    print(f"{label.title()}  coverage unavailable")
        for row in result["rows"]:
            edge = row["edge"]
            dataset = edge["dataset"]
            # Reports from M9 rank rows by classification. Earlier reports have none.
            classified = f" · {_label(row['classification'])}" if "classification" in row else ""
            print(f"{edge['providerId']} → {edge['consumerId']}  {dataset['namespace']} / {dataset['name']}  "
                  f"{row['primary'] or 'no finding'}{classified}")
            detail = next((item for item in row.get("findingDetails", []) if item["code"] == row["primary"]), None)
            if detail or row.get("reason"):
                print(f"  {detail['reason'] if detail else row['reason']}")
            lines = [*map(_schema_line, row.get("schemaChecks", [])), *map(_attribute_line, row.get("attributeChecks", [])),
                     *map(_claim_line, row.get("classificationClaims", []))]
            for line in lines:
                if line:
                    print(f"  {line}")
            for item in row.get("pendingProposals", []):
                origin = item.get("origin")
                drafted = f", drafted from report {origin['reportId']}" if origin and origin["kind"] == "evidence" else ""
                print(f"  Awaits its provider: {item['agreementId']} revision {item['revisionId']}, proposed by "
                      f"{', '.join(item['partyIds'])} at {item['proposedAt']}{drafted}")
            edge_coverage = row.get("coverage", {})
            if through := edge_coverage.get("through"):
                print(f"  Coverage complete through {through}")
            if pending := edge_coverage.get("pending"):
                print(f"  Coverage pending from {pending['start']} to {pending['end']}")
        for item in result.get("agreementFindings", []):
            print(f"Agreement {item['agreement']['agreementId']}  {item['providerId']} → {item['consumerId']}  {item['primary']}")
            print(f"  {item['findingDetails'][0]['reason']}. {item['reason']}.")
        return
    if isinstance(result, dict) and "receiptId" in result:
        revision = f" revision {result['revisionId']}" if "revisionId" in result else ""
        print(f"Receipt {result['receiptId']}{revision} at checkpoint {result['checkpoint']}")
        return
    if isinstance(result, dict) and "reportId" in result:
        print(f"Report {result['reportId']} at checkpoint {result['checkpoint']}")
        return
    if isinstance(result, dict) and "document" in result and "digest" in result:
        # The document exactly as registered, so it can be redirected to a file.
        sys.stdout.write(result["document"])
        return
    items = result.get("items") if isinstance(result, dict) else None
    if isinstance(items, list) and items and all(isinstance(item, dict) and "parsed" in item for item in items):
        print(f"Contracts at checkpoint {result['checkpoint']}")
        for item in result["items"]:
            parsed = item["parsed"]
            print(f"{item['providerId']}  {item['type']} {item['id']} {item['version']}  "
                  f"{parsed['adapter']['name']} {parsed['adapter']['version']} · {parsed['format']['version']} · "
                  f"{len(parsed['datasets'])} datasets  {item['digest']}")
        if "cursor" in result:
            print(f"More with --cursor {result['cursor']}")
        return
    print(json.dumps(result, indent=2, ensure_ascii=False))


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        # A command that needs no service, such as validating policy files.
        if (offline := getattr(args, "offline", None)) is not None:
            return offline(args)
        url = urlsplit(args.url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.query or url.fragment:
            raise ValueError("Expected an HTTP or HTTPS base URL")
        if not 0 <= args.wait < float("inf"):
            raise ValueError("Wait must be finite and nonnegative")
        run = getattr(args, "run", None)
        if run is None and getattr(args, "flags_run", None) and args.file is None:
            run = args.flags_run
        if run is None:
            method, path, raw = args.prepare(args)
        token = _token(args, url)
        if run is not None:
            # A command that makes several calls, such as reading suggestions and then sending what they build.
            def call(method, path, raw=None):
                return _call(args.url, token, method, path, raw, args.wait, local_auth=args.auth_file is not None)
            return run(args, call)
        exporting = getattr(args, "export", None) is not None
        status, result = _call(args.url, token, method, path, raw, args.wait, local_auth=args.auth_file is not None,
                               **({"read": _file_or_json} if exporting else {}))
        if exporting and status == 200:
            return cli_registers.save(result, args)
    except (OSError, URLError, ValueError) as error:
        print(f"glineage: {error}", file=sys.stderr)
        return 1
    if status >= 400 or status == 202 or 300 <= status < 400:
        print(json.dumps(result), file=sys.stderr)
        return 2 if status == 202 else 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        getattr(args, "show", _show)(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
