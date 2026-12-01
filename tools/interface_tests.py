"""Run the browser interface's end-to-end and accessibility tests against GLineage with a test identity provider.

The runner starts navikt's mock-oauth2-server as the identity provider. It then starts two services, each on a
disposable schema:

- one that trusts the provider, as a deployment does
- one with development tokens, for local sign-in

It seeds the development service with the records in interface_scenario.py, then runs the Playwright suites in ui/. Set GLINEAGE_TEST_IMAGE to test an image instead of the installed package.
The interface must be built: locally with `npm --prefix ui run build`, or into the image.
"""

import argparse
from contextlib import contextmanager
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
from interface_scenario import PRINCIPALS, SETTINGS, seed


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


def run(dsn, arguments):
    if not os.environ.get("GLINEAGE_TEST_IMAGE") and not (ROOT / "src/glineage/ui/index.html").is_file():
        sys.exit("Build the interface first: npm --prefix ui ci && npm --prefix ui run build")
    npx = shutil.which("npx")
    if npx is None:
        sys.exit("npx was not found. Install the Node version in ui/.nvmrc.")
    with identity_provider() as issuer, test_schema(dsn) as first, test_schema(dsn) as second, \
            TemporaryDirectory(prefix="glineage-ui-") as temp:
        directory = Path(temp)
        issuer_auth_file(directory / "issuer-auth.json", issuer)
        headers = build_auth_file(directory / "local-auth.json", PRINCIPALS)
        with running_service(first, directory / "issuer-auth.json", directory / "issuer.log") as (with_issuer, _), \
                running_service(second, directory / "local-auth.json", directory / "local.log", settings=SETTINGS) as (local, _):
            scenario = seed(local, headers)
            env = {**os.environ, "GLINEAGE_ISSUER_UI": str(with_issuer.base_url), "GLINEAGE_LOCAL_UI": str(local.base_url),
                   "GLINEAGE_UI_SCENARIO": json.dumps(scenario)}
            result = subprocess.run([npx, "playwright", "test", *arguments], cwd=ROOT / "ui", env=env)
    return result.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("playwright", nargs="*", help="Arguments passed to playwright test, such as a test file")
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("Set GLINEAGE_TEST_DSN to a disposable PostgreSQL database")
    sys.exit(run(os.environ["GLINEAGE_TEST_DSN"], args.playwright))
