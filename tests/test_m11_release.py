"""M11 step 4: every place that names the release names the same version."""

import importlib
import json
import re
import sys
import tomllib

import yaml

from conftest import ROOT


def test_every_release_reference_names_the_package_version():
    release = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    found = {
        "uv.lock": next(item["version"] for item in lock["package"] if item["name"] == "glineage"),
        "Dockerfile label": re.search(r'org\.opencontainers\.image\.version="([^"]+)"',
                                      (ROOT / "Dockerfile").read_text(encoding="utf-8")).group(1),
        "quickstart image": yaml.safe_load((ROOT / "compose.quickstart.yaml").read_text(encoding="utf-8"))
        ["services"]["glineage"]["image"].removeprefix("glineage:"),
        "CI test image": yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        ["jobs"]["compatibility"]["env"]["GLINEAGE_TEST_IMAGE"].removeprefix("glineage:"),
        "OpenAPI": yaml.safe_load((ROOT / "contracts/openapi.yaml").read_text(encoding="utf-8"))["info"]["version"],
    }
    for tool in ("check_m5.py", "package_m5.py"):
        found[tool] = re.search(r'"--image", default="glineage:([^"]+)"',
                                (ROOT / "tools" / tool).read_text(encoding="utf-8")).group(1)
    assert found == dict.fromkeys(found, release), json.dumps(found)


def test_packaging_counts_passed_tests_from_a_junit_report(tmp_path):
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    report = tmp_path / "pytest.xml"
    report.write_text('<testsuites><testsuite name="pytest" tests="12" failures="1" errors="1" skipped="2"/>'
                      '<testsuite name="more" tests="3"/></testsuites>')
    assert importlib.import_module("package_m5").passed_tests(report) == 11


def test_the_release_notes_link_to_files_the_tag_holds():
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    release_notes = importlib.import_module("release_notes")
    notes = (ROOT / "docs/release-0.2.1.md").read_text(encoding="utf-8")
    prefix = "https://github.com/arrufus/glineage/blob/v0.2.1/"
    written = release_notes.absolute_links(notes, "arrufus/glineage", "v0.2.1")
    assert not release_notes.RELATIVE_LINK.search(written)
    targets = re.findall(rf"\]\({re.escape(prefix)}([^)#\s]+)", written)
    assert len(targets) == len(release_notes.RELATIVE_LINK.findall(notes)) > 0
    for target in targets:
        assert (ROOT / target).is_file(), target
    assert release_notes.absolute_links("[a](../README.md#setup) [b](#here) [c](https://x.org/y.md)", "o/r", "v1") == (
        "[a](https://github.com/o/r/blob/v1/README.md#setup) [b](#here) [c](https://x.org/y.md)")
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    script = "\n".join(step.get("run", "") for step in workflow["jobs"]["release"]["steps"])
    assert "tools/release_notes.py docs/release-0.2.1.md" in script and "--notes-file docs/" not in script


def test_the_release_job_reads_each_artifact_as_the_qualifying_jobs_upload_it():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    uploads = {}
    for job in workflow["jobs"].values():
        staged = "\n".join(step.get("run", "") for step in job["steps"])
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/upload-artifact@"):
                paths = [line.strip() for line in step["with"]["path"].splitlines() if line.strip()]
                # An artifact of several paths keeps them under their common folder, so they must share one for each
                # file to sit at the artifact's root.
                assert len({path.rsplit("/", 1)[0] for path in paths}) == 1, step["with"]["name"]
                uploads[step["with"]["name"]] = (paths, staged)
    script = "\n".join(step.get("run", "") for step in workflow["jobs"]["release"]["steps"])
    read = set(re.findall(r"/qualified/([\w-]+)/([^\s\"]+)", script))
    assert {artifact for artifact, _ in read} == {"release-python", "release-image", "glineage-qualification"}
    for artifact, name in read:
        paths, staged = uploads[artifact]
        assert "/" not in name, f"{artifact}/{name} isn't at the artifact's root"
        if not any(path.rsplit("/", 1)[1] == name for path in paths):
            # One folder uploaded whole: the job copies the file into it.
            folder = paths[0].rsplit("/", 1)[1]
            assert len(paths) == 1 and re.search(rf"{re.escape(name)}.*{re.escape(folder)}", staged), f"{artifact}/{name}"
