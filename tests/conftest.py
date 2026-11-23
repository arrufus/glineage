import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
CONFORMANCE = ROOT / "conformance"
OPENAPI_PATH = ROOT / "contracts" / "openapi.yaml"


@pytest.fixture
def airflow_events():
    return json.loads(CONFORMANCE.joinpath("airflow-run.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def openapi_contract():
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def empty_schema():
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    parent_dsn = os.environ.get("GLINEAGE_TEST_DSN")
    if not parent_dsn:
        pytest.skip("GLINEAGE_TEST_DSN must point to a disposable PostgreSQL database")
    schema = f"glineage_test_{uuid4().hex}"
    with psycopg.connect(parent_dsn, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield make_conninfo(parent_dsn, options=f"-c search_path={schema}")
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
