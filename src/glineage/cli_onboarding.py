"""CLI commands that build registry commands from flags and from discovery's suggestions. Standard library only.

Every command the CLI builds carries an ID derived from its content and its basis, and --save writes it as a command
file before it is sent. Sending a saved file later through the file commands returns the original receipt. The basis
is the checkpoint a suggestion was read at, or the build time of a source registration, because a registration
replaces the binding and the same binding may need sending again after another one replaced it.
"""

from datetime import datetime, timezone
from hashlib import sha256
import json
import sys
from urllib.parse import urlencode


REGISTRY = "/api/v1/registry/commands"
DISCOVERY = "/api/v1/discovery"
ENDPOINT_TYPES = ("application", "data_store", "api", "report", "model", "agent")


def command_id(kind, data, basis=None):
    material = json.dumps({"kind": kind, "data": data, "basis": basis}, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    return f"cli-{kind}-{sha256(material.encode('utf-8')).hexdigest()[:24]}"


def build(kind, data, basis=None):
    return {"version": 1, "commandId": command_id(kind, data, basis), "kind": kind, "data": data}


def encode(command):
    return json.dumps(command, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def save(directory, commands):
    """Write each command as a file, in the order it is sent. Never overwrites a file."""
    if directory is None:
        return []
    directory.mkdir(parents=True, exist_ok=True)
    stamp = _stamp()
    paths = []
    for number, command in enumerate(commands, 1):
        path = directory / f"{stamp}-{number:02d}-{command['commandId']}.json"
        with path.open("x", encoding="utf-8") as handle:
            json.dump(command, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        paths.append(path)
    return paths


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def source_command(args):
    """register_source from flags. Registering a source again replaces its whole binding."""
    if not args.source_id or not args.environment:
        raise ValueError("Give a command file, or --source-id and --environment")
    scopes = [{"namespace": namespace, "name": name} for namespace, name in args.job_scope or []]
    data = {"sourceId": args.source_id, "environment": args.environment, "jobScopes": scopes}
    return build("register_source", data, basis=_now())


def activation_command(args):
    if not args.agreement_id or not args.revision_id:
        raise ValueError("Give a command file, or --agreement-id and --revision-id")
    data = {"agreementId": args.agreement_id, "revisionId": args.revision_id}
    if args.effective_at:
        data["effectiveAt"] = args.effective_at
    return build("activate_agreement", data)


def import_command(args):
    """import_agreements from a document file. The file's extension gives its media type."""
    document = args.file.read_bytes().decode("utf-8")
    media_type = "application/yaml" if args.file.suffix.lower() in (".yaml", ".yml") else "application/json"
    data = {"format": args.format.upper(), "consumerId": args.consumer, "mediaType": media_type, "document": document,
            "digest": "sha256:" + sha256(document.encode("utf-8")).hexdigest()}
    if args.purpose:
        data["purpose"] = args.purpose
    if bool(args.provider) != bool(args.selector):
        raise ValueError("Give --provider and --selector together")
    if args.provider:
        data["providerId"] = args.provider
        data["selectors"] = [{"namespace": namespace, "name": name} for namespace, name in args.selector]
    command = build("import_agreements", data)
    save(args.save, [command])
    return "POST", REGISTRY, encode(command)


def show_import(result):
    # A repeat returns the first import's receipts, so it prints the same.
    version = f" version {result['revisionId']}" if "revisionId" in result else ""
    print(f"Imported {result['resourceId']}{version} · receipt {result['receiptId']} at checkpoint {result['checkpoint']}")
    for item in result["proposals"]:
        print(f"  Proposed {item['resourceId']} revision {item['revisionId']} for {_item(item['item'])}. "
              "It awaits the provider's party")
    for item in result["notProposed"]:
        print(f"  Not proposed: {_item(item['item'])}. {item['reason']}")


def _item(item):
    return f"input port {item['inputPort']}" if "inputPort" in item else f"usage agreement {item['agreement']}"


def file_or_flags(read_file, builder, flags):
    """A prepare function for a command that takes either a command file or flags that build the command."""
    def prepare(args):
        given = [flag for flag in flags if getattr(args, flag, None)]
        if args.file is not None:
            if given or args.save is not None:
                raise ValueError("Give a command file or flags, not both")
            return read_file(args)
        command = builder(args)
        save(args.save, [command])
        return "POST", REGISTRY, encode(command)
    return prepare


def file_only(read_file, flags):
    """A prepare function for a command file, refusing the flags that the command's other form takes."""
    def prepare(args):
        if [flag for flag in flags if getattr(args, flag, None)]:
            raise ValueError("Give a command file or flags, not both")
        return read_file(args)
    return prepare


def _get(path, **params):
    present = {key: value for key, value in params.items() if value is not None}
    return path + ("?" + urlencode(present) if present else "")


def endpoints_request(args):
    return "GET", _get(f"{DISCOVERY}/endpoints", environment=args.environment, split=args.split,
                       minCheckpoint=args.min_checkpoint), None


def scopes_request(args):
    return "GET", _get(f"{DISCOVERY}/scopes", sourceId=args.source, split=args.split,
                       minCheckpoint=args.min_checkpoint), None


def drafts_request(args):
    if args.report and any(value is not None for value in (args.at, args.environment, args.lookback_seconds)):
        raise ValueError("An issued report keeps its own settings. Give --at, --environment and --lookback-seconds "
                         "only with --preview")
    if args.report:
        body = {"reportId": args.report}
    else:
        settings = {"reportEnd": args.at, "environment": args.environment, "lookbackSeconds": args.lookback_seconds}
        body = {"preview": {key: value for key, value in settings.items() if value is not None}}
    if args.draft:
        body["draftIds"] = args.draft
    if args.min_checkpoint is not None:
        body["minCheckpoint"] = args.min_checkpoint
    return "POST", f"{DISCOVERY}/agreements", encode(body)


def _term(name, term, proposal):
    if term["status"] == "left_out":
        reason = term["reasonCode"].replace("_", " ")
        if "minimum" in term:
            counted = term.get("deliveries", term.get("measurements"))
            reason += f" ({counted} of {term['minimum']})"
        return f"{name} left out: {reason}"
    value = proposal.get({"cadence": "cadenceSeconds", "volume": "volumeLimits", "attributes": "permittedAttributes",
                          "contracts": "contractRefs"}[name])
    if name == "cadence":
        line = f"cadence {value} s, the median of {term['gaps']} gaps"
        if outside := term["gapsOutsideTolerance"]:
            gaps = "; ".join(f"{gap['interval']['start']} to {gap['interval']['end']} ({gap['elapsedSeconds']} s)"
                             for gap in outside)
            line += f". Outside the tolerance: {gaps}"
        return line
    if name == "volume":
        return f"volume {value['min']} to {value['max']} {value['unit']} a delivery, from {term['measurements']} measurements"
    if name == "attributes":
        bases = " and ".join("column lineage" if basis == "columnLineage" else "input schemas" for basis in term["bases"])
        incomplete = ". The lineage may not show every attribute" if term.get("lineageIncomplete") else ""
        return f"attributes {', '.join(value)}, from {bases}{incomplete}"
    return "contracts " + ", ".join(f"{item['type']} {item['id']} {item['version']}" for item in value)


def show_drafts(result):
    if result["proposable"]:
        print(f"Drafts for report {result['reportId']} through {result['reportEnd']}, read at checkpoint "
              f"{result['checkpoint']}" + ("" if result["drafts"] else ": no undeclared flows"))
    else:
        print(f"Drafts for a preview through {result['reportEnd']} at checkpoint {result['checkpoint']}"
              + ("" if result["drafts"] else ": no undeclared flows")
              + (". Issue the report to propose them." if result["drafts"] else ""))
    for item in result["drafts"]:
        edge, proposal, terms = item["edge"], item["proposal"], item["terms"]
        observations = "observation" if item["observations"] == 1 else "observations"
        print(f"{item['draftId']}  {edge['providerId']} → {edge['consumerId']}  {edge['dataset']['namespace']} / "
              f"{edge['dataset']['name']}  {item['observations']} {observations}")
        print(f"  {proposal['agreementId']} revision {proposal['revisionId']}, valid from {proposal['validFrom']}")
        for name, key in (("cadence", "cadenceSeconds"), ("volume", "volumeLimits"), ("attributes", "permittedAttributes"),
                          ("contracts", "contractRefs")):
            print(f"  {_term(name, terms[key], proposal)}")
        print("  purpose left out: a person writes it")
        if result["proposable"]:
            print(f"  Propose with: glineage agreement propose --report {result['reportId']} --draft {item['draftId']} "
                  "--purpose TEXT")


def propose(args, call):
    """Read an issued report's draft, add the purpose, and send it as a proposal whose origin cites the draft."""
    if not args.report or not args.draft or not args.purpose:
        raise ValueError("Give a command file, or --report, --draft and --purpose")
    status, result = call("POST", f"{DISCOVERY}/agreements", encode({"reportId": args.report, "draftIds": [args.draft]}))
    if status != 200:
        print(json.dumps(result), file=sys.stderr)
        return 2 if status == 202 else 1
    draft = result["drafts"][0]
    data = {**draft["proposal"], "purpose": args.purpose,
            "origin": {"kind": "evidence", "reportId": args.report, "draftId": args.draft}}
    if args.agreement_id:
        data["agreementId"] = args.agreement_id
    if args.revision_id:
        data["revisionId"] = args.revision_id
    command = build("propose_agreement", data)
    save(args.save, [command])
    return send(call, [command], {}, args.json)


def _span(member):
    if "firstEventTime" not in member:
        return "no observations"
    edges = "edge" if member["edges"] == 1 else "edges"
    observations = "observation" if member["observations"] == 1 else "observations"
    return (f"{member['edges']} {edges}, {member['observations']} {observations}, "
            f"{member['firstEventTime']} to {member['lastEventTime']}")


def show_groups(result):
    print(f"Endpoint groups at checkpoint {result['checkpoint']}" + ("" if result["groups"] else ": none"))
    split = f" --split {result['split']}" if result["split"] else ""
    for group in result["groups"]:
        endpoint = group["endpoint"]
        target = endpoint["endpointId"]
        if group["status"] == "aliases_only":
            detail = f"→ {target}, already mapped; aliases only"
        else:
            where = endpoint.get("environment") or "environment to choose"
            detail = f"→ {target} ({endpoint['endpointType']}, {where})"
        print(f"{group['groupId']}  {group['status']}  {group['entityKind']}  {group['namespace']} / {group['selector']}  "
              f"{detail}")
        for member in group["members"]:
            print(f"  {member['name']}  {member['environment']}  {_span(member)}")
        if group["status"] == "flagged":
            print(f"  {group['reason']['message']} Seen from {', '.join(group['environments'])}.")
            print(f"  Accept with: glineage discover accept {group['groupId']}{split} --party PARTY --environment ENV")
        elif group["status"] == "aliases_only":
            print(f"  Accept with: glineage discover accept {group['groupId']}{split}")
        else:
            print(f"  Accept with: glineage discover accept {group['groupId']}{split} --party PARTY")


def show_scopes(result):
    registration = result["registration"]["data"]
    scopes = ", ".join(f"{scope['namespace']} / {scope['name']}" for scope in registration["jobScopes"]) or "none"
    print(f"Scopes for source {result['sourceId']} at checkpoint {result['checkpoint']}. Registered: {scopes}")
    if not result["suggestions"]:
        print("No refused job is outside the registered scopes.")
    split = f" --split {result['split']}" if result["split"] else ""
    for suggestion in result["suggestions"]:
        print(f"{suggestion['groupId']}  {suggestion['namespace']} / {suggestion['selector']}")
        for job in suggestion["jobs"]:
            runs = "run" if job["refused"] == 1 else "runs"
            print(f"  {job['name']}  {job['refused']} {runs} refused, last at {job['lastRefusedAt']}")
        print(f"  Accept with: glineage discover accept {suggestion['groupId']} --source {result['sourceId']}{split}")


def _find(items, group_id, what, checkpoint):
    found = next((item for item in items if item["groupId"] == group_id), None)
    if found is None:
        raise ValueError(f"No {what} {group_id} at checkpoint {checkpoint}. List them again, with the same --split, "
                         "and accept one that is listed")
    return found


def _endpoint_commands(group, args, basis):
    options = {"--endpoint-id": args.endpoint_id, "--endpoint-type": args.endpoint_type,
               "--environment": args.environment, "--party": args.party, "--existing": args.existing}
    if group["status"] == "aliases_only":
        if given := [flag for flag, value in options.items() if value]:
            raise ValueError(f"Group {group['groupId']} links to {group['endpoint']['endpointId']}, which its rule "
                             f"already names, so it takes no {', '.join(given)}")
        return [build(command["kind"], command["data"], basis) for command in group["commands"]]
    if group["status"] == "flagged" and not args.environment and not args.existing:
        raise ValueError(f"Group {group['groupId']} is flagged: {group['reason']['message']} "
                         "Name it with --environment")
    target = args.endpoint_id or group["endpoint"]["endpointId"]
    commands = []
    if args.existing:
        if not args.endpoint_id or args.party or args.endpoint_type or args.environment:
            raise ValueError("--existing maps the group to the registered endpoint --endpoint-id names, as it is")
    else:
        if not args.party:
            raise ValueError("Name the party that owns the endpoint with --party")
        suggested = group["commands"][0]["data"]
        endpoint = {**suggested, "endpointId": target, "partyId": args.party}
        if args.endpoint_type:
            endpoint["endpointType"] = args.endpoint_type
        if args.environment:
            endpoint["environment"] = args.environment
        commands.append(build("register_endpoint", endpoint, basis))
    for command in group["commands"][1:]:
        data = dict(command["data"])
        data["endpointId" if command["kind"] == "register_mapping" else "toEndpointId"] = target
        commands.append(build(command["kind"], data, basis))
    return commands


def _describe(command, names):
    data = command["data"]
    if command["kind"] == "register_endpoint":
        return f"Registered {data['endpointId']} ({data['endpointType']}, {data['environment']}, party {data['partyId']})"
    if command["kind"] == "register_mapping":
        return f"Mapped {data['entityKind']} names {data['namespace']} / {data['name']} to {data['endpointId']}"
    if command["kind"] == "set_alias":
        name = names.get(data["fromEndpointId"])
        return f"Linked {name or data['fromEndpointId']} to {data['toEndpointId']}"
    if command["kind"] == "propose_agreement":
        return (f"Proposed {data['agreementId']} revision {data['revisionId']}: {data['providerId']} → "
                f"{data['consumerId']}. It awaits the provider's party")
    scopes = ", ".join(f"{scope['namespace']} / {scope['name']}" for scope in data["jobScopes"])
    return f"Registered source {data['sourceId']} with scopes {scopes}"


def send(call, commands, names, as_json):
    """Send commands in order and stop at the first refusal, saying which commands were sent."""
    results = []
    for number, command in enumerate(commands, 1):
        status, body = call("POST", REGISTRY, encode(command))
        results.append({"command": command, "status": status, "result": body})
        if status not in (200, 201):
            if as_json:
                print(json.dumps(results, ensure_ascii=False))
            else:
                print(f"Refused, after {number - 1} of {len(commands)} commands: {_describe(command, names)}")
            print(json.dumps(body), file=sys.stderr)
            return 1
        if not as_json:
            again = " (already sent)" if status == 200 else ""
            print(f"{_describe(command, names)}{again} · receipt {body['receiptId']} at checkpoint {body['checkpoint']}")
    if as_json:
        print(json.dumps(results, ensure_ascii=False))
    return 0


def accept(args, call):
    """Read the suggestions again, build the chosen group's commands at that checkpoint, and send them in order."""
    if args.source:
        path = _get(f"{DISCOVERY}/scopes", sourceId=args.source, split=args.split)
    else:
        path = _get(f"{DISCOVERY}/endpoints", split=args.split)
    status, result = call("GET", path, None)
    if status != 200:
        print(json.dumps(result), file=sys.stderr)
        return 2 if status == 202 else 1
    if args.source:
        if any((args.party, args.endpoint_id, args.endpoint_type, args.environment, args.existing)):
            raise ValueError("A scope suggestion registers the source again. It takes no endpoint options")
        found = _find(result["suggestions"], args.group, "scope suggestion", result["checkpoint"])
        commands = [build(command["kind"], command["data"], result["checkpoint"]) for command in found["commands"]]
        names = {}
    else:
        found = _find(result["groups"], args.group, "endpoint group", result["checkpoint"])
        commands = _endpoint_commands(found, args, result["checkpoint"])
        names = {member["endpointId"]: member["name"] for member in found["members"]}
    save(args.save, commands)
    return send(call, commands, names, args.json)


def add_parsers(groups, path_type):
    """The discover commands. The flag forms of source register and agreement activate are added in cli.py."""
    discover = groups.add_parser("discover", help="Suggest registrations from the evidence GLineage has received")
    actions = discover.add_subparsers(dest="action", required=True)
    endpoints = actions.add_parser("endpoints", help="Group unregistered endpoints, with what would register each group")
    endpoints.add_argument("--environment", help="Only groups seen from a source in this environment")
    endpoints.add_argument("--split", type=int, default=0, help="Divide groups at the next N name segments")
    endpoints.add_argument("--min-checkpoint", type=int)
    endpoints.set_defaults(prepare=endpoints_request)
    scopes = actions.add_parser("scopes", help="Suggest job scopes from the jobs a source was refused for")
    scopes.add_argument("--source", required=True)
    scopes.add_argument("--split", type=int, default=0, help="Divide suggestions at the next N name segments")
    scopes.add_argument("--min-checkpoint", type=int)
    scopes.set_defaults(prepare=scopes_request)
    drafted = actions.add_parser("agreements", help="Draft agreements for a report's undeclared flows")
    which = drafted.add_mutually_exclusive_group(required=True)
    which.add_argument("--report", help="An issued report's ID. Only an issued report's drafts can be proposed.")
    which.add_argument("--preview", action="store_true", help="Draft from a preview with the settings below")
    drafted.add_argument("--at", help="RFC 3339 report end of the preview. Defaults to now.")
    drafted.add_argument("--environment", help="The preview's environment")
    drafted.add_argument("--lookback-seconds", type=int, help="The preview's lookback")
    drafted.add_argument("--draft", action="append", help="Only this draft ID. Repeat for more.")
    drafted.add_argument("--min-checkpoint", type=int)
    drafted.set_defaults(prepare=drafts_request)
    chosen = actions.add_parser("accept", help="Register one endpoint group or scope suggestion")
    chosen.add_argument("group", help="The group ID that discover endpoints or discover scopes printed")
    chosen.add_argument("--source", help="Accept a scope suggestion for this source")
    chosen.add_argument("--split", type=int, default=0, help="The --split the group was listed with")
    chosen.add_argument("--party", help="The party that owns the new endpoint")
    chosen.add_argument("--endpoint-id", help="Use this endpoint ID in place of the suggested one")
    chosen.add_argument("--endpoint-type", choices=ENDPOINT_TYPES, help="Use this endpoint type")
    chosen.add_argument("--environment", help="The endpoint's environment, which a flagged group needs")
    chosen.add_argument("--existing", action="store_true",
                        help="Map the group to the endpoint --endpoint-id names, which is already registered")
    chosen.add_argument("--save", type=path_type, help="Write each command to this folder before sending it")
    chosen.set_defaults(run=accept)
