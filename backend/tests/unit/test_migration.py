from __future__ import annotations

import importlib.util

from app.core.config import REPO_ROOT


def load_migration():  # type: ignore[no-untyped-def]
    path = REPO_ROOT / "backend/alembic/versions/0001_initial.py"
    spec = importlib.util.spec_from_file_location("m0001", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_split_sql_respects_dollar_quotes_and_comments() -> None:
    m = load_migration()
    script = "-- a comment; with a semicolon\nCREATE TABLE a (x int);\nCREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1; $$;\nSELECT 2"
    assert m.split_sql(script) == [
        "CREATE TABLE a (x int)",
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1; $$",
        "SELECT 2",
    ]


def test_every_content_table_has_row_level_security() -> None:
    m = load_migration()
    for table in ("documents", "chunks", "ingest_jobs", "query_traces", "rag_secrets"):
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in m.UPGRADE
    assert "BYPASSRLS" not in m.UPGRADE


def test_helm_chart_ships_the_same_role_script() -> None:
    """The chart can't read files outside its folder, so it carries a copy of the role script."""
    canonical = (REPO_ROOT / "infra/db/init-roles.sh").read_bytes()
    assert (REPO_ROOT / "infra/helm/secure-rag/files/init-roles.sh").read_bytes() == canonical
