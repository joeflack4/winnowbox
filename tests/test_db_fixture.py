import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from tests.pgfixtures import PgServer

pytestmark = pytest.mark.db


def test_process_database_is_private_and_empty(pg_dsn: str) -> None:
    with psycopg.connect(pg_dsn) as conn:
        assert conn.execute(
            "select count(*) from information_schema.tables where table_schema = 'public'"
        ).fetchone() == (0,)
    assert str(conninfo_to_dict(pg_dsn)["dbname"]).startswith("wb_test_")


def test_fresh_db_is_distinct_and_writable(pg_dsn: str, fresh_db: str) -> None:
    assert fresh_db != pg_dsn
    with psycopg.connect(fresh_db) as conn:
        conn.execute("create table t (id int)")
        conn.execute("insert into t values (1)")
        assert conn.execute("select count(*) from t").fetchone() == (1,)


def test_temp_cluster_is_not_the_default_server(pg_server: PgServer) -> None:
    import os

    if os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is set; running against the provided server")
    assert conninfo_to_dict(pg_server.admin_dsn)["port"] != "5432"
