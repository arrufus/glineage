"""Verify M14's registers and impact analysis: open them in the browser by keyboard, read them with the CLI, export
them, and check every API exchange the interface made against OpenAPI.

The check covers AC-33, apart from the harvested warehouse consumer that M16's check adds, AC-34 and AC-35, as
docs/m14-registers-impact-plan.md describes them. The registers run on a service of their own, seeded by
tools/interface_scenario.py. The browser compares each screen with the API, and each file it saves with the API's
export. The CLI's registers and exports must then equal the API's, row by row. It runs against the installed package, or
against an image when GLINEAGE_TEST_IMAGE names one, as CI does with the quickstart image. The interface must be built
into the package or the image.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import httpx

from check_m4 import require
from interface_tests import check_exchanges, playwright, prepared, require_built


SPEC = "registers.spec.ts"
SCENES = (
    ("1. AC-33: who reads a dataset, what an endpoint provides and consumes, and the register's exports",
     [SPEC, "--grep", "AC-33"]),
    ("2. AC-34: who a change to the dataset's attributes, or to its contract, would affect", [SPEC, "--grep", "AC-34"]),
    ("3. AC-35: the external transfers, outbound first, with their authority", [SPEC, "--grep", "AC-35"]),
    ("4. The register pages are reached from reports, agreements, classifications and the graph",
     [SPEC, "--grep-invert", "AC-3[345]"]),
)


def _cli(env, principal, *arguments, raw=False):
    executable = Path(sys.executable).with_name("glineage")
    result = subprocess.run([str(executable), "--url", env["GLINEAGE_REGISTERS_UI"], "--auth-file",
                             env["GLINEAGE_REGISTERS_AUTH"], "--principal", principal, *([] if raw else ["--json"]),
                             *arguments], capture_output=True, text=True, timeout=60)
    require(result.returncode == 0, f"glineage {' '.join(arguments)} failed: {result.stderr}")
    return result.stdout if raw else json.loads(result.stdout)


def _api(env, principal):
    auth = json.loads(Path(env["GLINEAGE_REGISTERS_AUTH"]).read_text())
    token = next(token for token, name in auth["tokens"].items() if name == principal)
    return httpx.Client(base_url=env["GLINEAGE_REGISTERS_UI"], headers={"Authorization": f"Bearer {token}"}, timeout=30)


def _rows(document, key="items"):
    return [json.dumps(item, sort_keys=True) for item in document[key]]


def compared(env, folder):
    """Read each register and the impact through the CLI, and export each, and require the API's rows and files."""
    registers = json.loads(env["GLINEAGE_REGISTERS"])
    dataset, contract, at = registers["dataset"], registers["contract"], registers["reportEnd"]
    with _api(env, "reader") as reader, _api(env, "reviewer") as reviewer:
        reads = (
            ("The consumer register for the customer table",
             ["consumers", "--namespace", dataset["namespace"], "--name", dataset["name"], "--at", at],
             "/api/v1/consumers", {"namespace": dataset["namespace"], "name": dataset["name"], "at": at}, "items"),
            ("What billing consumes",
             ["consumers", "--endpoint", registers["billing"], "--role", "consumer", "--at", at],
             "/api/v1/consumers", {"endpointId": registers["billing"], "role": "consumer", "at": at}, "items"),
            ("The impact of dropping email",
             ["impact", "--provider", dataset["providerId"], "--namespace", dataset["namespace"], "--name",
              dataset["name"], "--attribute", "email", "--at", at],
             "/api/v1/impact", {"providerId": dataset["providerId"], "namespace": dataset["namespace"],
                                "name": dataset["name"], "attribute": "email", "at": at}, "consumers"),
            (f"The impact of {contract['type']} {contract['id']} {contract['fromVersion']} to {contract['toVersion']}",
             ["impact", "--provider", contract["providerId"], "--type", contract["type"], "--id", contract["id"],
              "--from", contract["fromVersion"], "--to", contract["toVersion"], "--at", at],
             "/api/v1/impact", {**contract, "at": at}, "consumers"),
            ("The transfer register", ["transfers", "--at", at], "/api/v1/transfers", {"at": at}, "items"),
        )
        for title, arguments, path, params, key in reads:
            api = reader.get(path, params=params).raise_for_status().json()
            cli = _cli(env, "reader", *arguments)
            require(cli["checkpoint"] == api["checkpoint"] and _rows(cli, key) == _rows(api, key),
                    f"{title} differs between the CLI and the API")
            print(f"   {title}: {len(api[key])} rows, the same from the CLI and the API at checkpoint {api['checkpoint']}",
                  flush=True)
        exports = (
            ("consumers", ["consumers", "--namespace", dataset["namespace"], "--name", dataset["name"], "--at", at],
             {"namespace": dataset["namespace"], "name": dataset["name"], "at": at}),
            ("transfers", ["transfers", "--at", at], {"at": at}),
        )
        for register, arguments, params in exports:
            for file_format in ("csv", "json"):
                target = Path(folder) / f"{register}.{file_format}"
                _cli(env, "reviewer", *arguments, "--export", file_format, "--output", str(target), raw=True)
                api = reviewer.get(f"/api/v1/exports/{register}?{urlencode({**params, 'format': file_format})}")
                api.raise_for_status()
                if file_format == "csv":
                    require(target.read_bytes() == api.content, f"The CLI's {register} CSV differs from the API's")
                    rows = len(api.text.splitlines()) - 1
                else:
                    saved, made = json.loads(target.read_text()), api.json()
                    # Each export is stamped with the time it was made, which is all that may differ.
                    require({**saved, "exportedAt": None} == {**made, "exportedAt": None},
                            f"The CLI's {register} JSON differs from the API's")
                    # The JSON lists inferred edges apart, and the CSV gives each a row.
                    rows = len(made["items"]) + len(made.get("inferred", []))
                print(f"   The {register} register as {file_format.upper()}: {rows} rows, the same from the CLI and the API",
                      flush=True)
        refused = subprocess.run([str(Path(sys.executable).with_name("glineage")), "--url", env["GLINEAGE_REGISTERS_UI"],
                                  "--auth-file", env["GLINEAGE_REGISTERS_AUTH"], "--principal", "reader", "transfers",
                                  "--export", "csv"], capture_output=True, text=True, timeout=60)
        require(refused.returncode == 1 and json.loads(refused.stderr)["code"] == "forbidden",
                f"A reader's export wasn't refused: {refused.stderr}")
        print("   A reader without register:export is refused the export, though it may page through the register",
              flush=True)


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    require_built()
    failed = []
    with TemporaryDirectory(prefix="glineage-m14-") as folder, prepared(dsn) as env:
        print("The registers run on a service of their own. Each browser test moves by keyboard alone, runs axe's WCAG 2.2 "
              "AA rules on every screen and state, and fails on a breach of the Content Security Policy.", flush=True)
        for title, arguments in SCENES:
            scene(title)
            if playwright(env, arguments) != 0:
                failed.append(title)
        scene("5. The CLI reads and exports the same registers as the API, row by row")
        compared(env, folder)
        scene("6. Every API exchange the interface made matches the OpenAPI contract")
        if not check_exchanges(env):
            failed.append("6. The API exchanges")
    require(not failed, "These scenes failed: " + "; ".join(failed))
    print("\nM14 registers check passed. The temporary services, identity provider, credentials and schemas were removed.",
          flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pause", action="store_true", help="Wait for Enter before each scene")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    try:
        smoke(os.environ["GLINEAGE_TEST_DSN"], args.pause)
    except (EOFError, KeyboardInterrupt):
        parser.exit(130, "\nCheck stopped.\n")
