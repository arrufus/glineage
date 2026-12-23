"""Build the static schema site for the canonical host and check published schemas never change.

Every schema whose identity lives under the canonical site is written at the path of its identity, byte for byte as
packaged. `verify` compares each live identity with the packaged bytes: an unpublished identity is reported, and a
published one that differs is an immutability breach. Deploy only after `verify` passes, because a deployment
replaces the whole site.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from glineage.contracts import FACET_VERSIONS, SCHEMAS  # noqa: E402


CANONICAL_SITE = "https://arrufus.github.io/glineage/"


def documents():
    """Return (identity, packaged bytes) for every schema published under the canonical site."""
    sources = [SCHEMAS.joinpath(f"GLineageFacets-{version}.json") for version in FACET_VERSIONS]
    sources += [ROOT / "conformance" / f"case-v{version}.schema.json" for version in (1, 2)]
    sources.append(SCHEMAS.joinpath("Policy-1.json"))
    result = []
    for source in sources:
        body = source.read_bytes()
        identity = json.loads(body)["$id"]
        if identity.startswith(CANONICAL_SITE):
            result.append((identity, body))
    return result


def build(out):
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    # Serve files as they are, without Jekyll processing.
    (out / ".nojekyll").write_bytes(b"")
    listed = []
    for identity, body in documents():
        target = out / identity[len(CANONICAL_SITE):]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        listed.append(identity)
    items = "\n".join(f'    <li><a href="{item[len(CANONICAL_SITE):]}">{item}</a></li>' for item in listed)
    (out / "index.html").write_text(
        "<!doctype html>\n<html lang=\"en\">\n<meta charset=\"utf-8\">\n<title>GLineage schemas</title>\n"
        "<h1>GLineage schemas</h1>\n<p>Each published schema identity is immutable.</p>\n"
        f"<ul>\n{items}\n</ul>\n</html>\n",
        encoding="utf-8",
    )
    return listed


def fetch(identity):
    request = Request(identity, headers={"Accept": "application/schema+json, application/json"})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=20) as response:
            return response.read()
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def verify(allow_unpublished):
    failures, missing = [], []
    for identity, body in documents():
        try:
            live = fetch(identity)
        except (HTTPError, URLError, OSError) as error:
            failures.append(f"{identity}: could not be read ({error})")
            continue
        if live is None:
            missing.append(identity)
            print(f"unpublished  {identity}")
        elif live != body:
            failures.append(f"{identity}: live bytes differ from the packaged schema "
                            f"(live {hashlib.sha256(live).hexdigest()}, packaged {hashlib.sha256(body).hexdigest()})")
        else:
            print(f"published    {identity}")
    for failure in failures:
        print(f"error        {failure}", file=sys.stderr)
    return not failures and (allow_unpublished or not missing)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    built = actions.add_parser("build", help="Write the static site")
    built.add_argument("--out", type=Path, required=True)
    checked = actions.add_parser("verify", help="Compare live identities with the packaged schemas")
    checked.add_argument("--allow-unpublished", action="store_true",
                         help="Pass when an identity is not yet published, as before its first deployment")
    options = parser.parse_args(argv)
    if options.action == "build":
        for identity in build(options.out):
            print(identity)
        return 0
    return 0 if verify(options.allow_unpublished) else 1


if __name__ == "__main__":
    sys.exit(main())
