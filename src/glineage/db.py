"""Install versioned PostgreSQL migrations atomically."""

import argparse
import hashlib
from importlib.resources import files
import os

import psycopg


_MIGRATION_LOCK = 0x474C494E45414745
_MIGRATIONS = files("glineage").joinpath("migrations")


def migrate(dsn: str) -> list[str]:
    scripts = {
        path.name: path.read_bytes()
        for path in sorted(_MIGRATIONS.iterdir(), key=lambda path: path.name)
        if path.name.endswith(".sql")
    }
    applied = []
    with psycopg.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        cursor.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                name text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        cursor.execute("SELECT name, checksum FROM schema_migrations ORDER BY name")
        history = dict(cursor.fetchall())
        if list(history) != list(scripts)[: len(history)]:
            raise ValueError("Database migration history is not a prefix of the packaged migrations")
        for name, script in scripts.items():
            checksum = hashlib.sha256(script).hexdigest()
            if name in history:
                if history[name] != checksum:
                    raise ValueError(f"Applied migration changed: {name}")
                continue
            cursor.execute(script.decode("utf-8"), prepare=False)
            cursor.execute(
                "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                (name, checksum),
            )
            applied.append(name)
    return applied


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    dsn = os.environ.get("GLINEAGE_DSN")
    if not dsn:
        parser.error("GLINEAGE_DSN is required")
    for name in migrate(dsn):
        print(f"Applied {name}")
