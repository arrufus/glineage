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
