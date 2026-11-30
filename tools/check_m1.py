"""Exercise registration, HTTP ingest, projection, restart and deduplication over real sockets."""

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo


ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "conformance"
CASE = CONFORMANCE / "plain-airflow.case.json"
LINEAGE = "/api/v1/lineage"


@contextmanager
def test_schema(dsn):
    name = f"glineage_m1_smoke_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(dsn, options=f"-c search_path={name}")
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def await_value(action, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = action()
            if value:
                return value
        except httpx.TransportError:
            pass
        time.sleep(0.05)
    raise TimeoutError("GLineage did not reach the expected state")


@contextmanager
def _live_client(port):
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
        await_value(lambda: client.get("/healthz").status_code == 200)
        if client.get("/").raise_for_status().json() != {"service": "GLineage", "status": "ok"}:
            raise RuntimeError("The browser address did not identify the GLineage service")
        yield client, port


@contextmanager
def _container_service(env, auth_file, logging_path, image, *, network=None):
    name = f"glineage-release-check-{uuid4().hex}"
    env = {**os.environ, **env, "GLINEAGE_DSN": make_conninfo(
        env["GLINEAGE_DSN"], host=os.environ.get("GLINEAGE_TEST_DB_HOST", "postgres"), port=5432,
    ), "GLINEAGE_AUTH_FILE": "/run/glineage-auth.json"}
    names = ("GLINEAGE_DSN", "GLINEAGE_AUTH_FILE", "GLINEAGE_ENABLE_DEV_TOKENS", "GLINEAGE_DEFAULT_ENVIRONMENT",
             "GLINEAGE_TRANSIT_WINDOW_SECONDS", "GLINEAGE_MAX_EVENT_BYTES", "GLINEAGE_HEARTBEAT_SECONDS",
             "GLINEAGE_CADENCE_TOLERANCE", "GLINEAGE_VOLUME_TOLERANCE", "GLINEAGE_LOW_COVERAGE_THRESHOLD",
             "GLINEAGE_CONTRACT_ADAPTERS")
    env_flags = [flag for setting in names if setting in env for flag in ("--env", setting)]
    mounted = f"type=bind,src={auth_file.resolve()},dst=/run/glineage-auth.json,readonly"
    command = ["docker", "run", "--detach", "--name", name, "--network", network or os.environ["GLINEAGE_TEST_NETWORK"],
               "--publish", "127.0.0.1::8000", "--mount", mounted, *env_flags, image]
    subprocess.run(command, env=env, check=True, capture_output=True, timeout=30)
    try:
        binding = subprocess.check_output(["docker", "port", name, "8000/tcp"], text=True, timeout=10)
        with _live_client(int(binding.strip().rsplit(":", 1)[1])) as running:
            yield running
    except Exception:
        logs = subprocess.check_output(["docker", "logs", name], stderr=subprocess.STDOUT, text=True, timeout=10)
        logging_path.write_text(logs, encoding="utf-8")
        print(logs, file=sys.stderr)
        raise
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=True, capture_output=True, timeout=20)


@contextmanager
def running_service(dsn, auth_file, logging_path, *, settings=None):
    env = {
        **os.environ, **(settings or {}),
        "GLINEAGE_DSN": dsn, "GLINEAGE_AUTH_FILE": str(auth_file), "GLINEAGE_ENABLE_DEV_TOKENS": "1",
    }
    if image := os.environ.get("GLINEAGE_TEST_IMAGE"):
        with _container_service(env, auth_file, logging_path, image) as running:
            yield running
        return
    with logging_path.open("w") as log:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            fd = listener.fileno()
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "glineage.api:from_env", "--factory", "--fd", str(fd)],
                env=env, pass_fds=(fd,), stdout=log, stderr=subprocess.STDOUT,
            )
        try:
            with _live_client(port) as running:
                yield running
        except Exception:
            print(logging_path.read_text(), file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def build_auth_file(path, extra_principals=None):
    principals = {
        "operator": {"permissions": ["registry:write"]},
        "reader": {"permissions": ["graph:read"]},
        "producer": {"permissions": ["ingest:write"], "sourceId": "airflow-fixture"},
        **(extra_principals or {}),
    }
    tokens = {name: token_urlsafe(32) for name in principals}
    path.write_text(json.dumps({
        "mode": "development",
        "principals": principals,
        "tokens": {token: name for name, token in tokens.items()},
    }))
    return {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}


def preview_body(report_request, client, reader):
    response = client.post("/api/v1/reports/preview", json=report_request, headers=reader)
    return response.raise_for_status().json()


def smoke(dsn, airflow_python):
    case = json.loads(CASE.read_text())
    expected = case["steps"][-1]["expect"]["report"]
    with test_schema(dsn) as scratch, TemporaryDirectory(prefix="glineage-m1-") as directory:
        auth_file = Path(directory, "auth.json")
        headers = build_auth_file(auth_file)
        log = Path(directory, "uvicorn.log")
        with running_service(scratch, auth_file, log) as (client, port):
            for step in case["steps"]:
                if step["op"] != "registry":
                    continue
                command = step["payload"]
                if airflow_python is not None and command["kind"] == "register_source":
                    command["data"]["jobScopes"][0]["name"] = "glineage_m0*"
                registered = client.post("/api/v1/registry/commands", json=command, headers=headers["operator"])
                if registered.status_code != 201:
                    raise RuntimeError(f"Registry did not accept fixture: {registered.text}")

            if airflow_python is None:
                start, complete = json.loads(CONFORMANCE.joinpath("airflow-run.json").read_text())
                client.post(LINEAGE, json=start, headers=headers["producer"]).raise_for_status()
                connection = HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    connection.request(
                        "POST", LINEAGE, json.dumps(complete),
                        headers={**headers["producer"], "Content-Type": "application/json"},
                    )
                    observation = _observation(client, headers["reader"])
                finally:
                    connection.close()  # The write committed while the caller discarded the response.
                report_request = case["steps"][-1]["payload"]
            else:
                subprocess.run(
                    [str(airflow_python), str(ROOT / "tools" / "capture_airflow.py"), "--emit-to", str(client.base_url)],
                    env={**os.environ, "GLINEAGE_LIVE_PRODUCER_TOKEN": headers["producer"]["Authorization"].split()[1]},
                    timeout=300, check=True,
                )
                observation = _observation(client, headers["reader"])
                report_request = {"environment": "production"}

            evidence = [
                client.get(f"/api/v1/evidence/{part}", headers=headers["reader"]).raise_for_status().json()
                for part in observation["receipts"]
            ]
            by_type = {part["normalized"]["eventType"]: part for part in evidence}
            if set(by_type) != {"START", "COMPLETE"} or not by_type["START"]["normalized"].get("inputs"):
                raise RuntimeError("Observation did not combine the expected START and COMPLETE evidence")
            completed = by_type["COMPLETE"]
            if completed["normalized"].get("inputs"):
                raise RuntimeError("The fixture must carry the input only on START")
            original_report = preview_body(report_request, client, headers["reader"])
            row = original_report["rows"]
            if len(row) != 1 or row[0]["primary"] != expected["rows"][0]["primary"]:
                raise RuntimeError(f"Unexpected report result: {row}")
            if {key: row[0]["edge"][key] for key in expected["rows"][0]["edge"]} != expected["rows"][0]["edge"]:
                raise RuntimeError(f"Report used the wrong edge: {row[0]['edge']}")

        with running_service(scratch, auth_file, log) as (client, _):
            # Normalized evidence keeps only the fields the rules read. Replay the submitted event.
            retry = client.post(LINEAGE, json=completed["original"], headers=headers["producer"])
            if retry.status_code != 200 or retry.json()["receiptId"] != completed["receipt"]["receiptId"]:
                raise RuntimeError("Replay after restart did not return the original receipt")
            replayed_observation = _observation(client, headers["reader"])
            if replayed_observation != observation:
                raise RuntimeError("Observation changed after replay and restart")
            report = preview_body({**report_request, "reportEnd": original_report["reportEnd"]}, client, headers["reader"])
            if report["rows"] != original_report["rows"]:
                raise RuntimeError("Report changed after replay and restart")
    print("One confirmed store-to-application share and one undeclared finding survived restart and replay.")


def _observation(client, reader):
    def find():
        response = client.get("/api/v1/observations", headers=reader).raise_for_status().json()
        return response["items"] or None

    observations = await_value(find)
    if len(observations) != 1:
        raise RuntimeError(f"Expected exactly one observation, received {len(observations)}")
    return observations[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--airflow-python", type=Path)
    args = parser.parse_args()
    if not os.environ.get("GLINEAGE_TEST_DSN"):
        parser.error("GLINEAGE_TEST_DSN must name a disposable PostgreSQL database")
    smoke(os.environ["GLINEAGE_TEST_DSN"], args.airflow_python)
