"""The CLI's policy commands: validate files offline, register them, list them, and check them against reports.

`policy check` exits 0 when the policy passes and 1 when it fails. It writes the result as JSON, JUnit XML and
Markdown, each when asked. An error also exits 1, and a pending preview 2, and neither writes a result file, so a CI
job can tell an error from a failure by the files it kept.
"""

from importlib.resources import files
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode
from xml.etree import ElementTree

from jsonschema import Draft202012Validator

from .commands import build, encode


_REGISTRY = "/api/v1/registry/commands"
_POLICIES = "/api/v1/policies"
_CHECKS = "/api/v1/policy-checks"
_SCHEDULES = "/api/v1/schedules"
_DELIVERIES = "/api/v1/operator/deliveries"
SCHEMA = json.loads(files("glineage").joinpath("schemas", "Policy-1.json").read_text(encoding="utf-8"))
_VALIDATOR = Draft202012Validator(SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)
_MARKS = {"pass": "pass", "fail": "FAIL", "unknown": "unknown"}


def _pointer(parts):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def problems(document):
    """What keeps a document from being a policy, as (path, message) pairs, by the published schema and the one
    check it can't express: each rule ID appears once."""
    found = sorted(((_pointer(error.absolute_path), error.message) for error in _VALIDATOR.iter_errors(document)))
    if not found:
        rule_ids = [rule["ruleId"] for rule in document["rules"]]
        for index, rule_id in enumerate(rule_ids):
            if rule_id in rule_ids[:index]:
                found.append((f"/rules/{index}/ruleId", f"Rule ID {rule_id!r} appears more than once"))
    return found


def _read_policy(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path} is not a JSON document: {error}") from error


def validate_files(args):
    """Check policy files against the published schema, without the service."""
    results = []
    for path in args.files:
        try:
            found = problems(_read_policy(path))
        except ValueError as error:
            found = [("", str(error))]
        results.append({"file": str(path), "valid": not found,
                        "problems": [{"path": pointer, "message": message} for pointer, message in found]})
    if args.json:
        print(json.dumps(results, ensure_ascii=False))
    else:
        for result in results:
            if result["valid"]:
                print(f"{result['file']}: valid")
            for problem in result["problems"]:
                print(f"{result['file']}: {problem['path'] or '/'}: {problem['message']}")
    return 0 if all(result["valid"] for result in results) else 1


def _register(args):
    document = _read_policy(args.file)
    return "POST", _REGISTRY, encode(build("register_policy", document))


def _show(args):
    if args.version is not None and args.policy_id is None:
        raise ValueError("--version needs a policy ID")
    params = {key: value for key, value in {"policyId": args.policy_id, "policyVersion": args.version,
                                            "environment": args.environment}.items() if value is not None}
    return "GET", _POLICIES + ("?" + urlencode(params) if params else ""), None


def check_request(args):
    if (args.policy_id is None) == (args.file is None):
        raise ValueError("Name a registered policy, or give a policy file with --file")
    if args.version is not None and args.policy_id is None:
        raise ValueError("--version needs a policy ID")
    preview = {key: value for key, value in {
        "reportEnd": args.at, "environment": args.environment, "lookbackSeconds": args.lookback_seconds,
        "minCheckpoint": args.min_checkpoint}.items() if value is not None}
    if preview and not args.preview:
        raise ValueError("--at, --environment, --lookback-seconds and --min-checkpoint describe a --preview")
    body = {"policyId": args.policy_id} if args.policy_id is not None else {"policy": _read_policy(args.file)}
    if args.version is not None:
        body["policyVersion"] = args.version
    if args.report is not None:
        body["reportId"] = args.report
    elif args.schedule is not None:
        body["scheduleId"] = args.schedule
    else:
        body["preview"] = preview
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


# The result, as text, JUnit XML and Markdown

def _edge(edge):
    dataset = edge["dataset"]
    return f"{edge['providerId']} -> {edge['consumerId']}, {dataset['namespace']} {dataset['name']}"


def item_line(item):
    """One row, agreement or pin behind a rule's result, as a line."""
    if "contract" in item:
        contract, agreement = item["contract"], item["agreement"]
        return (f"agreement {agreement['agreementId']} revision {agreement['revisionId']} pins {contract['type']} "
                f"{contract['id']} {contract['version']}, superseded at {item['supersededAt']} "
                f"({item['daysSuperseded']} days)")
    if "edge" not in item:
        agreement = item["agreement"]
        return f"agreement {agreement['agreementId']} revision {agreement['revisionId']}: {', '.join(item['codes'])}"
    parts = [_edge(item["edge"])]
    if "classification" in item:
        parts.append(f"classified {item['classification']}")
    if item.get("codes"):
        parts.append(", ".join(item["codes"]))
    elif item["coverage"]["level"] != "instrumented":
        reason = item["coverage"].get("reasonCode")
        parts.append(f"coverage {item['coverage']['level']}" + (f" ({reason})" if reason else ""))
    return ": ".join([parts[0], "; ".join(parts[1:])]) if len(parts) > 1 else parts[0]


def _more(rule):
    hidden = rule["itemCount"] - len(rule["items"])
    return [f"and {hidden} more"] if hidden else []


def _heading(result):
    policy, report = result["policy"], result["report"]
    which = f"report {report['reportId']}" if "reportId" in report else "a preview"
    return (f"Policy {policy['policyId']} version {policy['policyVersion']}: {result['outcome']}",
            f"{which} at {report['reportEnd']}, checkpoint {report['checkpoint']}, environment {report['environment']}")


def show_result(result):
    for line in _heading(result):
        print(line)
    for rule in result["rules"]:
        print(f"  {_MARKS[rule['result']]:<8} {rule['ruleId']}: {rule['reason']}")
        for line in [*map(item_line, rule["items"]), *_more(rule)]:
            print(f"             {line}")


def junit(result):
    """One test suite for the policy and one test case for each rule. A failed rule is a failure. An unknown rule is a
    failure of type unknown when the policy counts unknown as a failure, and skipped when it counts it as a pass."""
    policy, report = result["policy"], result["report"]
    counts = result["counts"]
    unknown_fails = policy["unknown"] == "fail"
    failures = counts["fail"] + (counts["unknown"] if unknown_fails else 0)
    skipped = 0 if unknown_fails else counts["unknown"]
    tests = str(len(result["rules"]))
    name = f"{policy['policyId']} version {policy['policyVersion']}"
    root = ElementTree.Element("testsuites", name="glineage policy check", tests=tests, failures=str(failures),
                               errors="0", skipped=str(skipped))
    suite = ElementTree.SubElement(root, "testsuite", name=name, tests=tests, failures=str(failures), errors="0",
                                   skipped=str(skipped))
    properties = ElementTree.SubElement(suite, "properties")
    for key, value in [("policyId", policy["policyId"]), ("policyVersion", policy["policyVersion"]),
                       ("title", policy["title"]), ("outcome", result["outcome"]), *sorted(report.items())]:
        ElementTree.SubElement(properties, "property", name=key, value=str(value))
    for rule in result["rules"]:
        case = ElementTree.SubElement(suite, "testcase", classname=policy["policyId"], name=rule["ruleId"])
        detail = "\n".join([rule["reason"], *map(item_line, rule["items"]), *_more(rule)])
        if rule["result"] == "fail" or rule["result"] == "unknown" and unknown_fails:
            failure = ElementTree.SubElement(case, "failure", type=rule["result"], message=rule["reason"])
            failure.text = detail
        elif rule["result"] == "unknown":
            ElementTree.SubElement(case, "skipped", message=rule["reason"])
        ElementTree.SubElement(case, "system-out").text = detail
    ElementTree.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(root, encoding="utf-8") + b"\n"


def _md(text):
    """Text that Markdown shows as written: each ASCII punctuation mark escaped, and lines joined."""
    return "".join("\\" + char if char.isascii() and not char.isalnum() and not char.isspace() else char
                   for char in " ".join(str(text).split()))


def markdown(result):
    """A summary to append to a CI job's summary, such as GitHub's $GITHUB_STEP_SUMMARY."""
    policy = result["policy"]
    heading, about = _heading(result)
    lines = [f"### {_md(heading)}", "", f"{_md(policy['title'])}", "", _md(about[0].upper() + about[1:]), "",
             "| Rule | Kind | Result | Reason |", "| --- | --- | --- | --- |"]
    for rule in result["rules"]:
        mark = f"**{rule['result']}**" if rule["result"] != "pass" else "pass"
        lines.append(f"| {_md(rule['ruleId'])} | {_md(rule['kind'])} | {mark} | {_md(rule['reason'])} |")
    for rule in result["rules"]:
        if rule["items"]:
            lines += ["", f"**{_md(rule['ruleId'])}**", ""]
            lines += [f"- {_md(line)}" for line in [*map(item_line, rule["items"]), *_more(rule)]]
    return "\n".join(lines) + "\n\n"


def _write(path, data):
    """Write a whole file, or none: a result file is either complete or absent."""
    path = Path(path)
    with NamedTemporaryFile("wb", dir=path.parent or ".", prefix=f".{path.name}.", delete=False) as temporary:
        temporary.write(data)
    os.replace(temporary.name, path)


def check(args, call):
    status, result = call("POST", _CHECKS, check_request(args))
    if status != 200:
        print(json.dumps(result), file=sys.stderr)
        return 2 if status == 202 else 1
    outputs = []
    if args.json_output:
        outputs.append((args.json_output, (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")))
    if args.junit:
        outputs.append((args.junit, junit(result)))
    for path, data in outputs:
        _write(path, data)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as summary:
            summary.write(markdown(result))
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        show_result(result)
    return 0 if result["outcome"] == "pass" else 1


def show_policies(result):
    for item in result["items"]:
        document, registration = item["document"], item["registration"]
        versions = ", ".join(map(str, item["versions"]))
        environments = ", ".join(document.get("environments", ["every environment"]))
        print(f"{document['policyId']} version {document['policyVersion']} (versions {versions}): {document['title']}")
        print(f"  applies to {environments}; unknown counts as {document['unknown']}; registered by "
              f"{registration['subject']} at {registration['receivedAt']}, checkpoint {registration['checkpoint']}")
        for rule in document["rules"]:
            settings = ", ".join(f"{key} {json.dumps(value, ensure_ascii=False)}" for key, value in rule.items()
                                 if key not in ("ruleId", "kind"))
            print(f"  {rule['ruleId']}: {rule['kind']}" + (f" ({settings})" if settings else ""))


# Schedules, their runs, and webhook deliveries

def _period(seconds):
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        if seconds % size == 0:
            count = seconds // size
            return f"{count} {unit}{'' if count == 1 else 's'}"


def _outcomes(run):
    return ", ".join(f"{item['policyId']} {item.get('outcome', 'not checked')}" for item in run.get("policies", []))


def _run_line(run):
    """A run as one line: its time and status, and for an issued run, its report, delay, policies and changes."""
    parts = [run["runAt"], run["status"] + (", late" if run.get("late") else "")]
    if run["status"] == "issued":
        parts.append(f"report {run['reportId']}, {round(run.get('delaySeconds', 0))} s after it fell due")
        if outcomes := _outcomes(run):
            parts.append(outcomes)
        if changes := run.get("changes"):
            parts.append(f"{changes['new']} new, {changes['changed']} changed, {changes['withdrawn']} withdrawn")
    elif run.get("error"):
        parts.append(run["error"]["message"])
    return "  ".join(parts)


def _schedule_lines(item):
    schedule, counts = item["schedule"], item["runCounts"]
    lookback = f"the {_period(schedule['lookbackSeconds'])} before each run" if "lookbackSeconds" in schedule else \
        "the default period"
    print(f"{schedule['scheduleId']} revision {schedule['revision']}: {schedule['environment']}, every "
          f"{_period(schedule['intervalSeconds'])} from {schedule['startsAt']}, reading {lookback}")
    print(f"  policies {', '.join(schedule.get('policies', [])) or 'none'}; notifies "
          f"{', '.join(schedule.get('notify', [])) or 'no target'}")
    closed = item["closed"]
    if item["nextRunAt"]:
        print(f"  next run {item['nextRunAt']}")
    elif closed:
        print(f"  closed from {closed['effectiveAt']}" + (f": {closed['reason']}" if closed.get("reason") else ""))
    print(f"  last run: {_run_line(item['lastRun']) if item['lastRun'] else 'none yet'}")
    print(f"  {counts['missed']} missed, {counts['failed']} failed, {counts['late']} late")


def schedule_show(args, call):
    """List the schedules, or show one. The API lists them all, so one is picked from the list."""
    status, result = call("GET", _SCHEDULES)
    if status != 200:
        print(json.dumps(result), file=sys.stderr)
        return 1
    items = [item for item in result["items"] if args.schedule_id in (None, item["schedule"]["scheduleId"])]
    if args.schedule_id is not None and not items:
        print(json.dumps({"code": "schedule_not_found", "message": "The schedule is not registered"}), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"items": items}, ensure_ascii=False))
    elif not items:
        print("No schedule is registered")
    for item in [] if args.json else items:
        _schedule_lines(item)
    return 0


def show_runs(result):
    for run in result["items"]:
        print(_run_line(run))
    if not result["items"]:
        print("The schedule has no run yet")
    if "cursor" in result:
        print(f"More with --cursor {result['cursor']}")


def show_deliveries(result):
    for item in result["items"]:
        attempts, last = len(item["attempts"]), item["attempts"][-1] if item["attempts"] else None
        response = "none" if last is None else last["error"]["message"] if "error" in last else f"HTTP {last['status']}"
        print(f"{item['deliveryId']}  {item['scheduleId']} {item['runAt']}  {item['target']}  {item['status']}  "
              f"{attempts} attempt{'' if attempts == 1 else 's'}, last {response}")
        if item.get("nextAttemptAt"):
            print(f"  next attempt at {item['nextAttemptAt']}")
    if not result["items"]:
        print("No delivery matches")
    if "cursor" in result:
        print(f"More with --cursor {result['cursor']}")


def _query(path, **params):
    present = {key: value for key, value in params.items() if value is not None}
    return "GET", path + ("?" + urlencode(present) if present else ""), None


def add_parsers(groups, path_type, operator):
    policy = groups.add_parser("policy", help="Validate, register, list and check policies").add_subparsers(
        dest="action", required=True)
    validated = policy.add_parser("validate", help="Check policy files against the published schema, without the service")
    validated.add_argument("files", type=path_type, nargs="+", metavar="FILE")
    validated.set_defaults(offline=validate_files)
    registered = policy.add_parser("register", help="Register a policy version from a policy file")
    registered.add_argument("file", type=path_type)
    registered.set_defaults(prepare=_register)
    shown = policy.add_parser("show", help="List policies at their newest version, or show one")
    shown.add_argument("policy_id", nargs="?", metavar="POLICY_ID")
    shown.add_argument("--version", type=int, help="Show this version of the policy")
    shown.add_argument("--environment", help="Only the policies that apply to this environment")
    shown.set_defaults(prepare=_show, show=show_policies)
    checked = policy.add_parser("check", help="Check a policy against a report. Exits 0 on pass and 1 on fail.")
    checked.add_argument("policy_id", nargs="?", metavar="POLICY_ID", help="A registered policy, at its newest version")
    checked.add_argument("--version", type=int, help="Check this version of the registered policy")
    checked.add_argument("--file", type=path_type, help="Check the policy in this file, registered or not")
    report = checked.add_mutually_exclusive_group(required=True)
    report.add_argument("--report", metavar="REPORT_ID", help="An issued report")
    report.add_argument("--schedule", metavar="SCHEDULE_ID", help="The schedule's newest report")
    report.add_argument("--preview", action="store_true", help="A preview of the report the flags below describe")
    checked.add_argument("--at", help="RFC 3339 report end, for --preview")
    checked.add_argument("--environment", help="For --preview")
    checked.add_argument("--lookback-seconds", type=int, help="For --preview")
    checked.add_argument("--min-checkpoint", type=int, help="For --preview")
    checked.add_argument("--json-output", type=path_type, metavar="FILE", help="Write the result as JSON")
    checked.add_argument("--junit", type=path_type, metavar="FILE", help="Write the result as JUnit XML")
    checked.add_argument("--summary", type=path_type, metavar="FILE",
                         help="Append the result as Markdown, such as to $GITHUB_STEP_SUMMARY")
    checked.set_defaults(run=check)

    schedule = groups.add_parser("schedule", help="Show schedules and their runs. Register them with registry send.") \
        .add_subparsers(dest="action", required=True)
    shown = schedule.add_parser("show", help="List the schedules, or show one, with its next and last runs")
    shown.add_argument("schedule_id", nargs="?", metavar="SCHEDULE_ID")
    shown.set_defaults(run=schedule_show)
    runs = schedule.add_parser("runs", help="List a schedule's runs, newest first")
    runs.add_argument("schedule_id", metavar="SCHEDULE_ID")
    runs.add_argument("--cursor", help="The run time the next page starts before")
    runs.set_defaults(show=show_runs, prepare=lambda args: _query(
        f"{_SCHEDULES}/{quote(args.schedule_id, safe='')}/runs", cursor=args.cursor))
    deliveries = operator.add_parser("deliveries", help="List webhook deliveries, newest first")
    deliveries.add_argument("--status", choices=("pending", "delivered", "failed", "gone"))
    deliveries.add_argument("--schedule", metavar="SCHEDULE_ID")
    deliveries.add_argument("--cursor")
    deliveries.set_defaults(show=show_deliveries, prepare=lambda args: _query(
        _DELIVERIES, status=args.status, scheduleId=args.schedule, cursor=args.cursor))
