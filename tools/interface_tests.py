"""Run the browser interface's end-to-end and accessibility tests against GLineage with a test identity provider.

The runner starts navikt's mock-oauth2-server as the identity provider. It then starts two services, each on a
disposable schema:

- one that trusts the provider, as a deployment does
- one with development tokens, for local sign-in

It seeds the development service with the records in interface_scenario.py. Each M8 and M9 conformance case gets a
development service of its own too, because each starts from an empty ledger. So do the M13 stewards' writes, the
M14 registers' records and M15's policies and schedules, because they would change what the other suites read. M15's
service is seeded in process before it starts, on a clock the seed sets, because a schedule only runs after its
registration. Two more services use the quickstart's
roles: one holds the quickstart's sample report, for the stakeholder demonstration, and one the local reference
workload, for timing the graph. Then the runner runs the Playwright suites in ui/, and checks every API exchange the
pages made against the OpenAPI contract. Set GLINEAGE_TEST_IMAGE to test an image instead of the installed package.
The interface must be built: locally with `npm --prefix ui run build`, or into the image.
"""

import argparse
from contextlib import contextmanager, ExitStack, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from check_m1 import build_auth_file, running_service, test_schema
from check_m5 import headers_by_role
from glineage.quickstart import _credentials, demo
from interface_contract import check_log
from interface_scenario import (CASE_PRINCIPALS, CASES, POLICY_PRINCIPALS, PRINCIPALS, REGISTER_PRINCIPALS, SETTINGS,
                                STEWARD_PRINCIPALS, replay, seed, seed_policies, seed_reference, seed_registers,
                                seed_stewardship)


ROOT = Path(__file__).resolve().parents[1]
PROVIDER_IMAGE = ("ghcr.io/navikt/mock-oauth2-server:7.0.2"
                  "@sha256:95966a61e512c003daa3c884623665c2bbf04f46f85ce97d7ee659384d804202")
AUDIENCE = "glineage"


@contextmanager
def identity_provider():
    """A test OpenID Connect provider on a loopback port. Yields its issuer URL."""
    name = f"glineage-oidc-{uuid4().hex[:12]}"
    subprocess.run(["docker", "run", "--detach", "--name", name, "--publish", "127.0.0.1::8080", PROVIDER_IMAGE],
                   check=True, capture_output=True, timeout=180)
    try:
        binding = subprocess.check_output(["docker", "port", name, "8080/tcp"], text=True, timeout=10)
        base = f"http://127.0.0.1:{binding.strip().splitlines()[0].rsplit(':', 1)[1]}"
        deadline = time.monotonic() + 60
        while True:
            try:
                if httpx.get(f"{base}/isalive", timeout=2).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                raise TimeoutError("The test identity provider did not start")
            time.sleep(0.25)
        yield f"{base}/default"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)


def issuer_auth_file(path, issuer):
    """An auth file that trusts the provider, as a deployment would its own. People's grants come from groups."""
    path.write_text(json.dumps({"mode": "jwt", "issuers": [{
        "issuer": issuer, "audience": AUDIENCE, "jwks": httpx.get(f"{issuer}/jwks", timeout=10).json(),
        "groupClaim": "groups",
        "groups": {
            "readers": {"permissions": ["graph:read"]},
            "issuers": {"permissions": ["report:issue"]},
            "operators": {"permissions": ["operator:read", "diagnostics:read", "registry:write"]},
        },
        # A machine client's grants come from its subject.
        "principals": {"pilot-producer": {"permissions": ["ingest:write"], "sourceId": "pilot-source"}},
        "signIn": {"clientId": "glineage-ui", "label": "Test identity provider", "parameters": {"audience": AUDIENCE}},
    }]}))


def require_built():
    if not os.environ.get("GLINEAGE_TEST_IMAGE") and not (ROOT / "src/glineage/ui/index.html").is_file():
        sys.exit("Build the interface first: npm --prefix ui ci && npm --prefix ui run build")
    if shutil.which("npx") is None:
        sys.exit("npx was not found. Install the Node version in ui/.nvmrc.")


@contextmanager
def prepared(dsn):
    """Start the test identity provider and every service, seed them, and yield the environment the suites read.

    The environment's GLINEAGE_API_LOG names the file where the suites record every API exchange the pages make.
    """
    with ExitStack() as stack:
        issuer = stack.enter_context(identity_provider())
        directory = Path(stack.enter_context(TemporaryDirectory(prefix="glineage-ui-")))
        issuer_auth_file(directory / "issuer-auth.json", issuer)
        headers = build_auth_file(directory / "local-auth.json", PRINCIPALS)
        case_headers = build_auth_file(directory / "case-auth.json", CASE_PRINCIPALS)
        steward_headers = build_auth_file(directory / "steward-auth.json", STEWARD_PRINCIPALS)
        register_headers = build_auth_file(directory / "register-auth.json", REGISTER_PRINCIPALS)
        policy_headers = build_auth_file(directory / "policy-auth.json", POLICY_PRINCIPALS)

        def service(auth, name, settings=None, before=None):
            schema = stack.enter_context(test_schema(dsn))
            seeded = before(schema) if before else None
            client, _ = stack.enter_context(running_service(schema, directory / auth, directory / f"{name}.log",
                                                            settings=settings))
            return (client, seeded) if before else client

        with_issuer = service("issuer-auth.json", "issuer")
        local = service("local-auth.json", "local", SETTINGS)
        scenario = seed(local, headers)
        stewardship_service = service("steward-auth.json", "stewardship", SETTINGS)
        stewardship = seed_stewardship(stewardship_service, steward_headers)
        registers_service = service("register-auth.json", "registers", SETTINGS)
        registers = seed_registers(registers_service, register_headers)
        policies_service, policies = service(
            "policy-auth.json", "policies", SETTINGS,
            before=lambda schema: seed_policies(schema, directory / "policy-auth.json", policy_headers))
        cases = {}
        for name in CASES:
            cases[name] = service("case-auth.json", name)
            replay(cases[name], case_headers, name)
        # The quickstart's own credentials and seeding, so the demonstration starts where the quickstart leaves it.
        quickstart_auth = directory / "quickstart-auth.json"
        quickstart_auth.write_text(json.dumps(_credentials()))
        quickstart = service("quickstart-auth.json", "quickstart")
        with redirect_stdout(io.StringIO()):
            sample = demo(quickstart_auth, str(quickstart.base_url).rstrip("/"))
        reference_service = service("quickstart-auth.json", "reference")
        reference = seed_reference(reference_service, headers_by_role(quickstart_auth.read_text()))
        log = directory / "api-exchanges.jsonl"
        log.touch()
        yield {**os.environ, "GLINEAGE_ISSUER_UI": str(with_issuer.base_url), "GLINEAGE_LOCAL_UI": str(local.base_url),
               "GLINEAGE_UI_SCENARIO": json.dumps(scenario),
               "GLINEAGE_STEWARD_UI": str(stewardship_service.base_url), "GLINEAGE_STEWARD": json.dumps(stewardship),
               "GLINEAGE_STEWARD_AUTH": str(directory / "steward-auth.json"),
               "GLINEAGE_REGISTERS_UI": str(registers_service.base_url), "GLINEAGE_REGISTERS": json.dumps(registers),
               "GLINEAGE_REGISTERS_AUTH": str(directory / "register-auth.json"),
               "GLINEAGE_POLICIES_UI": str(policies_service.base_url), "GLINEAGE_POLICIES": json.dumps(policies),
               "GLINEAGE_POLICIES_AUTH": str(directory / "policy-auth.json"),
               "GLINEAGE_CASES_UI": json.dumps({name: str(client.base_url) for name, client in cases.items()}),
               "GLINEAGE_DEMO_UI": str(quickstart.base_url), "GLINEAGE_DEMO": json.dumps({"sample": sample}),
               "GLINEAGE_REFERENCE_UI": str(reference_service.base_url), "GLINEAGE_REFERENCE": json.dumps(reference),
               "GLINEAGE_API_LOG": str(log)}


def playwright(env, arguments):
    """Run Playwright in ui/ with the prepared environment. Returns its exit code."""
    return subprocess.run([shutil.which("npx"), "playwright", "test", *arguments], cwd=ROOT / "ui", env=env).returncode


def check_exchanges(env):
    """Check every API exchange the suites recorded against the OpenAPI contract. Returns True when all pass."""
    seen, problems = check_log(Path(env["GLINEAGE_API_LOG"]))
    print(f"Checked {sum(seen.values())} API exchanges, across {len(seen)} operations, against the OpenAPI contract.")
    for problem in problems:
        print(f"  {problem}")
    return not problems


def run(dsn, arguments):
    require_built()
    with prepared(dsn) as env:
        code = playwright(env, arguments)
        contract_holds = check_exchanges(env)
    return code or (0 if contract_holds else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("playwright", nargs="*", help="Arguments passed to playwright test, such as a test file")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    sys.exit(run(os.environ["GLINEAGE_TEST_DSN"], args.playwright))
