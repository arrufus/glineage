"""`glineage consumers`, `glineage impact` and `glineage transfers`: M14's registers and impact analysis. Standard
library only."""

from pathlib import Path
import sys
from urllib.parse import urlencode


CONSUMERS = "/api/v1/consumers"
IMPACT = "/api/v1/impact"
TRANSFERS = "/api/v1/transfers"
EXPORTS = "/api/v1/exports"


def _query(path, params):
    present = [(key, value) for key, value in params if value is not None]
    return "GET", path + ("?" + urlencode(present) if present else ""), None


def _period(args):
    return [("at", args.at), ("since", args.since), ("minCheckpoint", args.min_checkpoint)]


def _export(args, path, register, params):
    """A register's page, or with --export its whole file. An export takes no cursor."""
    if args.export is None:
        return _query(path, [*params, ("cursor", args.cursor)])
    if args.cursor is not None:
        raise ValueError("An export holds the whole register, so it takes no --cursor")
    return _query(f"{EXPORTS}/{register}", [("format", args.export), *params])


def consumers_request(args):
    return _export(args, CONSUMERS, "consumers", [
        ("namespace", args.namespace), ("name", args.name), ("providerId", args.provider),
        ("endpointId", args.endpoint), ("role", args.role), ("type", args.contract_type), ("id", args.contract_id),
        *_period(args)])


def impact_request(args):
    return _query(IMPACT, [
        ("providerId", args.provider), ("namespace", args.namespace), ("name", args.name),
        *(("attribute", name) for name in args.attribute or []), ("type", args.contract_type), ("id", args.contract_id),
        ("fromVersion", args.from_version), ("toVersion", args.to_version), *_period(args), ("cursor", args.cursor)])


def transfers_request(args):
    return _export(args, TRANSFERS, "transfers", [("direction", args.direction), *_period(args)])


def save(body, args):
    """Write an export's bytes to --output, or to standard output without it."""
    if args.output in (None, "-"):
        sys.stdout.write(body.decode("utf-8"))
        return 0
    Path(args.output).write_bytes(body)
    print(f"Wrote {len(body)} bytes to {args.output}")
    return 0


def _add_export(command):
    command.add_argument("--export", choices=("csv", "json"), help="Write the whole register as a file. Needs the "
                                                                   "register:export grant.")
    command.add_argument("--output", help="With --export, the file to write. Defaults to standard output.")


def _add_period(command):
    command.add_argument("--at", help="RFC 3339 time to read. Defaults to now.")
    command.add_argument("--since", help="RFC 3339 start of the period measured. Defaults to seven days before --at.")
    command.add_argument("--min-checkpoint", type=int)


def add_parsers(groups):
    consumers = groups.add_parser("consumers", help="List who reads a dataset, what an endpoint provides or consumes, "
                                                    "or who reads a contract's datasets, with terms and evidence")
    consumers.add_argument("--namespace", help="With --name, a dataset")
    consumers.add_argument("--name", help="With --namespace, a dataset")
    consumers.add_argument("--provider", help="A contract's provider, or only this provider of a dataset")
    consumers.add_argument("--endpoint", help="With --role, an endpoint")
    consumers.add_argument("--role", choices=("provider", "consumer"), help="What the endpoint is on each edge")
    consumers.add_argument("--type", dest="contract_type", help="With --provider and --id, a contract")
    consumers.add_argument("--id", dest="contract_id", help="With --provider and --type, a contract")
    _add_period(consumers)
    consumers.add_argument("--cursor")
    _add_export(consumers)
    consumers.set_defaults(prepare=consumers_request)

    impact = groups.add_parser("impact", help="Show who a change to a provider's dataset or contract would break")
    impact.add_argument("--provider", required=True, help="The provider whose data changes")
    impact.add_argument("--namespace", help="With --name and --attribute, the dataset whose attributes change")
    impact.add_argument("--name", help="With --namespace and --attribute, the dataset whose attributes change")
    impact.add_argument("--attribute", action="append", help="A changed attribute. Repeat for more.")
    impact.add_argument("--type", dest="contract_type", help="With --id, --from and --to, a contract change")
    impact.add_argument("--id", dest="contract_id", help="With --type, --from and --to, a contract change")
    impact.add_argument("--from", dest="from_version", help="The registered version consumers read now")
    impact.add_argument("--to", dest="to_version", help="The registered version to release")
    _add_period(impact)
    impact.add_argument("--cursor")
    impact.set_defaults(prepare=impact_request)

    transfers = groups.add_parser("transfers", help="List the data that crosses the enterprise's boundary, with the "
                                                    "authority for each transfer")
    transfers.add_argument("--direction", choices=("inbound", "outbound"))
    _add_period(transfers)
    transfers.add_argument("--cursor")
    _add_export(transfers)
    transfers.set_defaults(prepare=transfers_request)


def _subject(subject):
    if subject["kind"] == "dataset":
        dataset = subject["dataset"]
        named = f"{dataset['namespace']} / {dataset['name']}"
        return named + (f" from {subject['providerId']}" if "providerId" in subject else "")
    if subject["kind"] == "endpoint":
        return f"{subject['endpointId']} as {subject['role']}"
    return f"{subject['providerId']}'s contract {subject['type']} {subject['id']}"


def _pin(pin):
    version = pin.get("version") or f"{pin['versionRange']['min']} to {pin['versionRange']['max']}"
    return f"{pin['type']} {pin['id']} {version} {pin['status'].replace('_', ' ')}"


def _agreement(agreement):
    return f"agreement {agreement['agreementId']} {agreement['status']}" if agreement else "no agreement"


def _label(classification):
    return classification.get("label", "unclassified")


def show_consumers(result):
    print(f"Consumers of {_subject(result['subject'])} at {result['at']} (checkpoint {result['checkpoint']}): "
          f"{result['count']} edges, measured from {result['since']}")
    for row in result["items"]:
        edge, movement = row["edge"], row["movement"]
        moved = (f"last moved {movement['lastEventTime']}, {movement['observations']} observations in the period"
                 if "lastEventTime" in movement else "no movement")
        print(f"{edge['providerId']} → {edge['consumerId']}  {edge['dataset']['namespace']} / {edge['dataset']['name']}"
              f"  {row['evidence']} · {_agreement(row['agreement'])} · {moved} · {_label(row['classification'])} · "
              f"{row['coverage']['level']}")
        if row["contractPins"]:
            print("  Pins " + "; ".join(_pin(pin) for pin in row["contractPins"]))
        attributes = row["attributes"]
        counts = attributes["observations"]
        if attributes["read"]:
            print("  Reads " + ", ".join(item["name"] for item in attributes["read"]))
        without = counts["noColumnEvidence"] + counts["lineageOmitsDataset"]
        if without:
            print(f"  {without} of {counts['total']} observations have no column evidence")
        if transit := row.get("transitEndpointIds"):
            print("  Through " + ", ".join(transit))
        for item in row.get("pendingProposals", []):
            print(f"  Awaits its provider: {item['agreementId']} revision {item['revisionId']}")
    if result.get("inferred"):
        print(f"Inferred, not counted as consumers: {len(result['inferred'])}")
        for item in result["inferred"]:
            edge = item["edge"]
            print(f"  {edge['providerId']} → {edge['consumerId']}  {edge['dataset']['namespace']} / "
                  f"{edge['dataset']['name']}  {item['observations']} in the period, last {item['lastEventTime']}")
    if "cursor" in result:
        print(f"More with --cursor {result['cursor']}")


def _change(change):
    if change["kind"] == "attributes":
        dataset = change["dataset"]
        return f"{', '.join(change['attributes'])} of {dataset['namespace']} / {dataset['name']}"
    return f"{change['type']} {change['id']} from {change['fromVersion']} to {change['toVersion']}"


def show_impact(result):
    counts = result["counts"]
    print(f"Impact of {_change(result['change'])} from {result['change']['providerId']} at {result['at']} "
          f"(checkpoint {result['checkpoint']}): {counts['affected']} affected, {counts['unknown']} unknown, "
          f"{counts['unaffected']} unaffected, {counts['inferred']} inferred")
    for entry in result["change"].get("datasets", []):
        breaking, listed = entry["breaking"], entry["listed"]
        parts = [f"drops {', '.join('.'.join(path) for path in breaking['dropped'])}" if "dropped" in breaking else "",
                 f"retypes {', '.join('.'.join(item['path']) for item in breaking['retyped'])}"
                 if "retyped" in breaking else "",
                 f"adds {', '.join('.'.join(path) for path in listed['added'])}" if "added" in listed else ""]
        print(f"  {entry['contractDataset']}: " + ("; ".join(part for part in parts if part) or "no breaking change"))
    for item in result["consumers"]:
        edge = item["edge"]
        line = f"{edge['consumerId']}  {edge['dataset']['namespace']} / {edge['dataset']['name']}  {item['status']}"
        if item["status"] == "affected":
            line += " · reads " + ", ".join(f"{entry['attribute']} ({entry['permission'].replace('_', ' ')})"
                                            for entry in item["affectedAttributes"])
        elif item["status"] == "unknown":
            line += " · " + item["reasonCode"].replace("_", " ")
            if names := item.get("unmatchedNames"):
                line += ": " + ", ".join(names)
        if "pin" in item:
            line += " · pin " + item["pin"]["admits"].replace("_", " ")
        print(line)
    for item in result.get("inferred", []):
        print(f"{item['edge']['consumerId']}  inferred, unknown")
    if "cursor" in result:
        print(f"More with --cursor {result['cursor']}")


def _reference(pin):
    version = pin.get("version") or f"{pin['versionRange']['min']} to {pin['versionRange']['max']}"
    if pin["status"] == "by_reference":
        return f"{pin['type']} {pin['id']} {version} by reference" + (f" at {pin['location']}" if "location" in pin else "")
    return f"{pin['type']} {pin['id']} {version} {pin['status']}"


def show_transfers(result):
    title = f"{result['direction'].title()} transfers" if "direction" in result else "External transfers"
    print(f"{title} at {result['at']} (checkpoint {result['checkpoint']}): {result['count']}, measured from "
          f"{result['since']}")
    for item in result["items"]:
        counterparty, edge, agreement = item["counterparty"], item["edge"], item["authority"]["agreement"]
        towards = "to" if item["direction"] == "outbound" else "from"
        authority = (f"agreement {agreement['agreementId']} {agreement['status']}, {agreement['purpose']}"
                     if agreement else "no agreement")
        finding = item["finding"]
        found = (f"{finding['primary'] or 'no finding'} in report {finding['report']['reportId']} through "
                 f"{finding['report']['reportEnd']}" if finding["report"] else "no issued report")
        print(f"{item['direction']} {towards} {counterparty['name']} ({counterparty['type']}) via "
              f"{item['boundary']['endpointId']}  {item['internal']['endpointId']} · {edge['dataset']['namespace']} / "
              f"{edge['dataset']['name']}  {_label(item['classification'])} · {authority} · last moved "
              f"{item['movement']['lastEventTime']} · {found}")
        if references := item["authority"]["contractReferences"]:
            print("  Cites " + "; ".join(_reference(pin) for pin in references))
    if "cursor" in result:
        print(f"More with --cursor {result['cursor']}")


def show(result):
    """Print a register or an impact analysis, or return False for anything else."""
    if isinstance(result, dict) and "subject" in result and "count" in result and "items" in result:
        show_consumers(result)
        return True
    if isinstance(result, dict) and "change" in result and "counts" in result and "consumers" in result:
        show_impact(result)
        return True
    if isinstance(result, dict) and "items" in result and "count" in result and "since" in result and all(
            "counterparty" in item for item in result["items"]):
        show_transfers(result)
        return True
    return False
