"""Export the verified local wheel, source archive, image, and release manifest."""

import argparse
from datetime import datetime, timezone
import gzip
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
from shutil import copy2, copyfileobj
import subprocess

from glineage.contract_adapters import odcs
from glineage.contracts import FACET_SCHEMA_URL, OPENLINEAGE_SCHEMA


ROOT = Path(__file__).resolve().parents[1]


def checksum(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def qualified(verification, reference, release):
    """Whether qualification evidence qualifies this package version, including an ODCS contract it parsed."""
    registered = verification.get("contracts", {}).get("registered", {})
    return (verification["glineage"] == release and reference["serviceVersion"] == release
            and reference["withinReferenceBudgets"] and verification["backupRestore"]["matched"]
            and verification["senderDowntime"] == "passed"
            and len(verification["compatibility"]["preserved"]) == 6
            and all(all(values.values()) for values in verification["compatibility"]["preserved"].values())
            and registered.get("adapter") == {"name": odcs.OdcsAdapter.name, "version": odcs.OdcsAdapter.version}
            and registered.get("format", {}).get("version") in odcs.SCHEMA_REVISIONS)


def export(directory, image, compatibility, workload, tests):
    release = version("glineage")
    metadata, = json.loads(subprocess.check_output(["docker", "image", "inspect", image], timeout=20))
    if metadata["Config"]["Labels"].get("org.opencontainers.image.version") != release:
        raise ValueError("Package and image versions must agree")
    platform = f"{metadata['Os']}-{metadata['Architecture']}"
    verification = json.loads(compatibility.read_text())
    reference = json.loads(workload.read_text())
    if not qualified(verification, reference, release):
        raise ValueError("Release evidence did not qualify this package version")
    if tests < 1:
        raise ValueError("Record a positive count of passed tests")
    directory.mkdir(parents=True, exist_ok=True)
    files = [f"glineage-{release}-py3-none-any.whl", f"glineage-{release}.tar.gz"]
    if not all(directory.joinpath(name).is_file() for name in files):
        raise ValueError("Build the wheel and source archive in the release directory first")

    archive = directory / f"glineage-{release}-{platform}.tar.gz"
    pending = archive.with_suffix(".tmp")
    try:
        with subprocess.Popen(["docker", "image", "save", image], stdout=subprocess.PIPE) as process:
            with pending.open("wb") as destination, gzip.GzipFile(fileobj=destination, filename="", mtime=0) as compressed:
                copyfileobj(process.stdout, compressed)
            if process.wait(timeout=30):
                raise RuntimeError("Docker could not export the image")
        pending.replace(archive)
    finally:
        pending.unlink(missing_ok=True)
    files.append(archive.name)
    for source, name in ((compatibility, "compatibility.json"), (workload, "reference-results.json")):
        target = directory / name
        if source.resolve() != target.resolve():
            copy2(source, target)
        files.append(name)
    pinned_paths = ("uv.lock", "Dockerfile", "compose.quickstart.yaml", "compose.yaml", "tools/airflow-lock.txt",
                    "contracts/openapi.yaml", "src/glineage/schemas/GLineageFacets-0-1-0.json",
                    "src/glineage/schemas/vendor/OpenLineage-2-0-2.json",
                    *(f"src/glineage/schemas/vendor/{name}" for name, _ in odcs.SCHEMA_REVISIONS.values()))
    manifest = {
        "version": release, "licence": "Apache-2.0", "assembledAt": datetime.now(timezone.utc).isoformat(),
        "container": {"tag": image, "imageId": metadata["Id"], "platform": platform},
        "schemas": {"openLineage": OPENLINEAGE_SCHEMA["$id"], "glineage": FACET_SCHEMA_URL},
        "contractFormats": verification["contracts"]["formats"],
        "qualification": {"testsPassed": tests, "referenceWorkload": reference["profile"],
                          "distribution": "local release candidate"},
        "pinnedInputs": {path: checksum(ROOT / path) for path in pinned_paths},
        "artifacts": {name: {"sha256": checksum(directory / name), "bytes": (directory / name).stat().st_size}
                      for name in files},
    }
    output = directory / "release-manifest.json"
    output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    files.append(output.name)
    directory.joinpath("SHA256SUMS").write_text(
        "".join(f"{checksum(directory / name)}  {name}\n" for name in files), encoding="utf-8"
    )
    print(f"Release candidate exported to {directory.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--image", default="glineage:0.1.0rc1")
    parser.add_argument("--compatibility", required=True, type=Path)
    parser.add_argument("--workload", required=True, type=Path)
    parser.add_argument("--tests", required=True, type=int)
    args = parser.parse_args()
    export(args.directory, args.image, args.compatibility, args.workload, args.tests)
