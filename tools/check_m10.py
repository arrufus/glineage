"""Verify M10's browser interface: run the browser suites scene by scene, then check every API exchange the interface
made against the OpenAPI contract.

The check covers AC-24 to AC-28, as docs/m10-browser-interface-plan.md describes them, and shows the M8 and M9
conformance cases in the browser. It runs against the installed package, or against an image when GLINEAGE_TEST_IMAGE
names one, as CI does with the quickstart image. The interface must be built into the package or the image.
"""

import argparse
import os

import httpx

from check_m4 import require
from interface_tests import check_exchanges, playwright, prepared, require_built


SCENES = (
    ("1. Sign in by role, through an identity provider and locally (AC-24)", ["sign-in.spec.ts"]),
    ("2. Read an issued report, filter it, and trace a finding to its records and history (AC-25, AC-26)",
     ["reports.spec.ts", "screens.spec.ts"]),
    ("3. The graph, coloured by primary finding, and its timing on the reference workload (AC-27)",
     ["graph.spec.ts", "timing.spec.ts"]),
    ("4. Contract checks, classification and adoption, from the M8 and M9 conformance cases", ["contracts.spec.ts"]),
    ("5. The stakeholder demonstration's five scenes (AC-28)", ["demonstration.spec.ts"]),
)


def smoke(dsn, pause=False):
    def scene(title):
        if pause:
            input("\nPress Enter to show the next scene. ")
        print(f"\n{title}", flush=True)

    require_built()
    failed = []
    with prepared(dsn) as env:
        page = httpx.get(f"{env['GLINEAGE_LOCAL_UI'].rstrip('/')}/ui/", timeout=10)
        policy = page.headers.get("content-security-policy", "")
        require(page.status_code == 200 and "default-src 'none'" in policy and "script-src 'self'" in policy,
                "The interface isn't served with its Content Security Policy")
        print("The interface is served at /ui/ with its Content Security Policy. Every browser test fails on a breach of "
              "it, runs axe's WCAG 2.2 AA rules, and moves by keyboard alone.", flush=True)
        for title, specs in SCENES:
            scene(title)
            if playwright(env, specs) != 0:
                failed.append(title)
        scene("6. Every API exchange the interface made matches the OpenAPI contract")
        if not check_exchanges(env):
            failed.append("6. The API exchanges")
    require(not failed, "These scenes failed: " + "; ".join(failed))
    print("\nM10 browser check passed. The temporary services, identity provider, credentials and schemas were removed.",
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
