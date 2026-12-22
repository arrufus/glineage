"""Verify M13's stewardship in the browser: run AC-32 and the other writes by keyboard, issue the next report, replay
the browser's command files through the CLI, and check every API exchange the interface made against OpenAPI.

The check covers AC-32, as docs/m13-stewardship-browser-plan.md describes it. Its writes run on a service of their own,
seeded by tools/interface_scenario.py. It runs against the installed package, or against an image when
GLINEAGE_TEST_IMAGE names one, as CI does with the quickstart image. The interface must be built into the package or
the image.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx

from check_m4 import require
from interface_tests import check_exchanges, playwright, prepared, require_built


SPEC = "stewardship.spec.ts"
SCENES = (
    ("1. AC-32: the consumer's steward drafts and proposes, their activation is refused, and the provider's party "
     "activates", [SPEC, "--grep", "AC-32"]),
    ("2. Revisions, amendment, termination, supersession, overrides and discovery, and no action for readers or "
     "producers", [SPEC, "--grep-invert", "AC-32"]),
)


def governed(env, flow):
    """Issue the next report as the issuer, and require the flow the browser proposed to be governed in it."""
    auth = json.loads(Path(env["GLINEAGE_STEWARD_AUTH"]).read_text())
    token = next(token for token, name in auth["tokens"].items() if name == "issuer")
    at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with httpx.Client(base_url=env["GLINEAGE_STEWARD_UI"], headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
        deadline = time.monotonic() + 30
        while (issued := client.post("/api/v1/reports", json={"reportEnd": at, "lookbackSeconds": 9 * 3600})).status_code == 202:
            require(time.monotonic() < deadline, "Projection didn't catch up for the next report")
            time.sleep(0.5)
        require(issued.status_code in (200, 201), f"Issuing the next report returned {issued.status_code}: {issued.text}")
        report = client.get(f"/api/v1/reports/{issued.json()['reportId']}").raise_for_status().json()
    row = next(row for row in report["rows"] if row["edge"]["dataset"]["name"] == flow["name"])
    agreement = row.get("activeAgreement")
    require(agreement and "undeclared_flow" not in row["findings"], f"The next report doesn't govern the flow: {row}")
    print(f"The next report, through {report['reportEnd']}, finds {flow['provider']} → {flow['consumer']} / {flow['name']} "
          f"governed by {agreement['agreementId']} revision {agreement['revisionId']}.", flush=True)


def replayed(env, downloads):
    """Send each principal's files again through the CLI, as that principal, and require the original receipts."""
    receipts = defaultdict(dict)
    for line in (downloads / "receipts.jsonl").read_text().splitlines():
        item = json.loads(line)
        receipts[item["subject"]][item["file"]] = item["receiptId"]
    executable = Path(sys.executable).with_name("glineage")
    for subject, files in sorted(receipts.items()):
        result = subprocess.run([str(executable), "--url", env["GLINEAGE_STEWARD_UI"], "--auth-file",
                                 env["GLINEAGE_STEWARD_AUTH"], "--principal", subject, "--json", "registry", "send",
                                 str(downloads / subject)], capture_output=True, text=True, timeout=60)
        require(result.returncode == 0, f"Replaying {subject}'s files failed: {result.stderr}")
        sent = {Path(item["file"]).name: (item["status"], item["result"]["receiptId"]) for item in json.loads(result.stdout)}
        require(sent == {name: (200, receipt) for name, receipt in files.items()},
                f"{subject}'s files didn't replay to their original receipts: {sent}")
        count = f"{len(files)} files, each" if len(files) > 1 else "1 file,"
        print(f"   {subject}: {count} already recorded with the receipt the browser got", flush=True)


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    require_built()
    failed = []
    with TemporaryDirectory(prefix="glineage-m13-") as folder, prepared(dsn) as env:
        downloads = Path(folder)
        env = {**env, "GLINEAGE_DOWNLOADS": folder}
        flow = json.loads(env["GLINEAGE_STEWARD"])["flow"]
        print("The stewards' writes run on a service of their own. Each browser test moves by keyboard alone, runs axe's "
              "WCAG 2.2 AA rules on every screen and state, and fails on a breach of the Content Security Policy.",
              flush=True)
        for number, (title, arguments) in enumerate(SCENES):
            scene(title)
            if playwright(env, arguments) != 0:
                failed.append(title)
            elif number == 0:
                governed(env, flow)
        scene("3. The CLI replays the browser's command files to the original receipts")
        if failed:
            print("   Skipped, because a browser scene failed.")
        else:
            replayed(env, downloads)
        scene("4. Every API exchange the interface made matches the OpenAPI contract")
        if not check_exchanges(env):
            failed.append("4. The API exchanges")
    require(not failed, "These scenes failed: " + "; ".join(failed))
    print("\nM13 stewardship check passed. The temporary services, identity provider, credentials and schemas were removed.",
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
