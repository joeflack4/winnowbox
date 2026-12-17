import os
import signal
import subprocess
import sys
import time
from pathlib import Path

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


CHILD = """
import sys, time
from tests.pgfixtures import _start_temp_cluster
server = _start_temp_cluster()
print(server.root, flush=True)
print(server.admin_dsn, flush=True)
time.sleep(600)
"""


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM, signal.SIGINT])
def test_temp_cluster_is_stopped_and_deleted_when_its_process_is_killed(how: signal.Signals) -> None:
    """Even a SIGKILL (no cleanup code runs in the process) leaves no server and no folder behind."""
    if os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is set; no temporary cluster is started")
    child = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout is not None
        root = Path(child.stdout.readline().strip())
        dsn = child.stdout.readline().strip()
        assert (root / "data" / "postmaster.pid").exists()
        child.send_signal(how)
        child.wait(timeout=30)
        deadline = time.monotonic() + 30
        while root.exists() and time.monotonic() < deadline:
            time.sleep(0.25)
        assert not root.exists()
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(dsn, connect_timeout=2)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if child.stdout is not None:
            child.stdout.close()
