"""`glineage registry send`: send command files of any kind, or check them without recording them. Standard library
only.

A folder of command files can hold every kind, from `--save` and from the browser, so CI needn't know which command
each file needs. Files are read and checked locally before any is sent, and a folder's files are sent in name order,
which is the order `--save` wrote them in. Sending stops at the first refusal. `--check` sends the files to the check
route instead, which records nothing, so CI can check a pull request's files before they are merged.
"""

import json
import sys

from .commands import encode


REGISTRY = "/api/v1/registry/commands"
CHECKS = "/api/v1/registry/checks"
MAX_CHECKED = 50


def command_files(paths):
    """The files named, and each folder's .json files in name order."""
    files = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted((item for item in path.iterdir() if item.suffix == ".json" and item.is_file()),
                                key=lambda item: item.name))
        elif path.is_file():
            files.append(path)
        else:
            raise ValueError(f"No command file or folder at {path}")
    if not files:
        raise ValueError("The folders named hold no .json command files")
    return files


def read(path):
    """A command file's bytes and document, checked as the file commands check them."""
    raw = path.read_bytes()
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError(f"{path} is not a UTF-8 JSON command file") from None
    if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 1:
        raise ValueError(f"{path} is not a version 1 registry command file")
    if not isinstance(document.get("commandId"), str) or not document["commandId"].strip():
        raise ValueError(f"{path} needs a stable commandId")
    if not isinstance(document.get("kind"), str) or not isinstance(document.get("data"), dict):
        raise ValueError(f"{path} needs a kind and a data object")
    if document["kind"] == "register_contract" and "document" not in document["data"]:
        raise ValueError(f"{path} leaves its contract document out. Send it with: glineage contract register "
                         f"{path} --document FILE")
    return raw, document


def send_files(args, call):
    files = command_files(args.paths)
    commands = [(path, *read(path)) for path in files]
    if args.check:
        return _check(call, commands, args.json)
    results = []
    for number, (path, raw, document) in enumerate(commands, 1):
        status, body = call("POST", REGISTRY, raw)
        results.append({"file": str(path), "commandId": document["commandId"], "kind": document["kind"],
                        "status": status, "result": body})
        if status not in (200, 201):
            if args.json:
                print(json.dumps(results, ensure_ascii=False))
            else:
                print(f"Refused, after {number - 1} of {len(commands)} files: {path.name}")
            print(json.dumps(body), file=sys.stderr)
            return 2 if status == 202 else 1
        if not args.json:
            again = " (already sent)" if status == 200 else ""
            print(f"{path.name}: {document['kind']}{again} · receipt {body['receiptId']} at checkpoint {body['checkpoint']}")
    if args.json:
        print(json.dumps(results, ensure_ascii=False))
    return 0


def _check(call, commands, as_json):
    if len(commands) > MAX_CHECKED:
        raise ValueError(f"--check takes at most {MAX_CHECKED} files at once, because each is checked as if the ones "
                         f"before it were accepted. These are {len(commands)}")
    status, result = call("POST", CHECKS, encode({"commands": [document for _, _, document in commands]}))
    if status != 200:
        print(json.dumps(result), file=sys.stderr)
        return 1
    for (path, _, _), outcome in zip(commands, result["outcomes"], strict=True):
        outcome["file"] = str(path)
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(f"Checked {len(commands)} files after ledger position {result['ledgerHead']}. Nothing was recorded.")
        for (path, _, document), outcome in zip(commands, result["outcomes"], strict=True):
            print(f"{path.name}: {_outcome(document, outcome)}")
    return 0 if all(outcome["outcome"] in ("accepted", "already_recorded") for outcome in result["outcomes"]) else 1


def _outcome(document, outcome):
    kind = document["kind"]
    if outcome["outcome"] == "accepted":
        effect = outcome.get("effect")
        return f"{kind} would be accepted" + (f" · {_effect(effect)}" if effect else "")
    if outcome["outcome"] == "already_recorded":
        receipt = outcome["receipt"]
        return f"{kind} was already sent · receipt {receipt['receiptId']} at checkpoint {receipt['checkpoint']}"
    if outcome["outcome"] == "refused":
        refusal = outcome["refusal"]
        return f"{kind} would be refused · {refusal['status']} {refusal['code']}: {refusal['message']}"
    return f"{kind} not checked, after the refusal"


def _effect(effect):
    parts = []
    if "revision" in effect:
        parts.append(f"revision {effect['revision']['revisionId']} {effect['revision']['status']}")
    for closure in effect.get("closes", []):
        parts.append(f"closes {closure['revisionId']} as {closure['status']} at {closure['effectiveAt']}")
    if "pinnedBy" in effect:
        parts.append(f"{len(effect['pinnedBy'])} revisions pin the version")
    if "override" in effect:
        parts.append(f"classification {effect['override']['before'] or 'none'} → {effect['override']['after'] or 'none'}")
    if "endpointCount" in effect or "endpoints" in effect:
        parts.append(f"resolves {effect.get('endpointCount', len(effect['endpoints']))} unregistered endpoints")
    if "admitCount" in effect:
        parts.append(f"admits {effect['admitCount']} refused jobs")
    if "edgeCount" in effect:
        parts.append(f"{effect['edgeCount']} edges")
    return ", ".join(parts)


def add_parsers(groups, path_type):
    registry = groups.add_parser("registry", help="Send or check registry command files of any kind")
    actions = registry.add_subparsers(dest="action", required=True)
    sent = actions.add_parser("send", help="Send command files, or folders of them in name order, stopping at a refusal")
    sent.add_argument("paths", type=path_type, nargs="+", metavar="FILE_OR_FOLDER")
    sent.add_argument("--check", action="store_true",
                      help="Check the files as one sequence without recording them. Exits 1 if any would be refused.")
    sent.set_defaults(run=send_files)
