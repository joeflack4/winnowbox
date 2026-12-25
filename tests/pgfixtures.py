"""Pytest fixtures that give every test process its own throwaway Postgres database.

Loaded as a plugin by the root ``conftest.py``; it never touches an existing database.

- ``DATABASE_URL`` set (CI): connect to that server and create a fresh, randomly named
  database inside it for this process; drop it afterwards.
- ``DATABASE_URL`` not set: start a private cluster in a temp directory on a free
  loopback port (TCP only, no unix socket), using the Postgres.app binaries or whatever
  ``PG_BIN`` / ``PATH`` provides; stop and delete it afterwards.

Fixtures:
    ``pg_server``  session: the server; ``pg_server.new_database()`` makes another empty database.
    ``pg_dsn``     session: DSN of one empty database for this process (apply migrations yourself).
    ``fresh_db``   function: DSN of a new empty database, dropped after the test.
"""

from __future__ import annotations

import atexit
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

POSTGRES_APP_BIN = "/Applications/Postgres.app/Contents/Versions/latest/bin"


async def owner_connect(dsn: str) -> psycopg.AsyncConnection[Any]:
    """The owner's connection, as a request gets it: row-level security applies."""
    from app.core.db import OWNER_ID, UserConnection  # late: the start-up tests time a process that loads this file

    return await UserConnection.open_for(dsn, OWNER_ID)


async def system_connect(dsn: str) -> psycopg.AsyncConnection[Any]:
    """A connection that sees everything: migrations, and looking at the result of a test."""
    return await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row)


#: Test passwords for the separate logins (scripts/db_logins.sql). The logins belong to the whole test server.
_LOGIN_PASSWORDS = {"request": "Wb1-test-request-login", "auth": "Wb1-test-auth-login"}
ROOT = Path(__file__).resolve().parents[1]


def run_sql_file(dsn: str, name: str, *args: str, env: dict[str, str] | None = None) -> None:
    """Run ``scripts/<name>`` with psql, as the runbook says."""
    done = subprocess.run(
        [_find_bin("psql"), dsn, "--no-psqlrc", "--quiet", "--single-transaction", "-v", "ON_ERROR_STOP=1", *args,
         "-f", str(ROOT / "scripts" / name)],
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
    )  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f"{name} failed: {done.stderr}")


def add_db_logins(dsn: str, *, billing: bool = True) -> tuple[str, str]:
    """Make the separate logins on a migrated database. Returns the request and auth addresses."""
    run_sql_file(
        dsn,
        "db_logins.sql",
        *(["-v", "billing=1"] if billing else []),
        env={f"WINNOWBOX_{k.upper()}_PASSWORD": v for k, v in _LOGIN_PASSWORDS.items()},
    )
    request, auth = (make_conninfo(dsn, user=f"winnowbox_{k}", password=v) for k, v in _LOGIN_PASSWORDS.items())
    return request, auth


async def prepare_database(dsn: str) -> None:
    """Apply the migrations and the owner's seeds."""
    from app.core.migrate import migrate
    from app.core.seed import seed

    async with await system_connect(dsn) as conn:
        await migrate(conn)
    async with await owner_connect(dsn) as conn:
        await seed(conn)


def _find_bin(name: str) -> str:
    for folder in (os.environ.get("PG_BIN"), POSTGRES_APP_BIN):
        if folder and (Path(folder) / name).exists():
            return str(Path(folder) / name)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"{name} not found. Set DATABASE_URL, or PG_BIN to a Postgres bin folder.")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class PgServer:
    """A Postgres server this process may create databases in."""

    def __init__(self, admin_dsn: str, stop: Callable[[], None], root: Path | None = None) -> None:
        self.admin_dsn = admin_dsn
        self.root = root
        """The folder of a temporary cluster (``None`` when the server was provided)."""
        self._stop = stop
        self._created: list[str] = []

    def new_database(self) -> str:
        """Create an empty database with a random name and return its DSN."""
        name = f"wb_test_{secrets.token_hex(6)}"
        with psycopg.connect(self.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        self._created.append(name)
        return make_conninfo(self.admin_dsn, dbname=name)

    def drop_database(self, dsn: str) -> None:
        name = str(conninfo_to_dict(dsn)["dbname"])
        with psycopg.connect(self.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(name)))
        if name in self._created:
            self._created.remove(name)

    def close(self) -> None:
        try:
            for name in list(self._created):
                self.drop_database(make_conninfo(self.admin_dsn, dbname=name))
        finally:
            self._stop()


# Run by a detached helper process (``python -c``). The cluster outlives its test process, because Postgres is a
# daemon, and nothing in that process can run when it is killed with SIGKILL. So the helper watches the test process
# and, once it is gone (or the folder was already removed by a normal stop), stops the cluster and deletes the folder.
_WATCHDOG = """
import os, shutil, subprocess, sys, time
pid, pg_ctl, root = int(sys.argv[1]), sys.argv[2], sys.argv[3]
while os.path.isdir(root):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        subprocess.run([pg_ctl, "-D", root + "/data", "-m", "immediate", "-w", "stop"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)
        break
    except PermissionError:
        pass
    time.sleep(1)
"""


def _exit_on_signals() -> None:
    """Turn SIGTERM and SIGHUP into a normal exit, so ``finally`` blocks and ``atexit`` hooks (the stop) run.

    Python's default for these signals is to die at once, which skips both. SIGINT already raises
    ``KeyboardInterrupt``. Only done when nothing else has installed a handler.
    """
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) == signal.SIG_DFL:
            signal.signal(number, lambda signum, _frame: sys.exit(128 + signum))


def _start_temp_cluster() -> PgServer:
    root = Path(tempfile.mkdtemp(prefix="winnowbox-pg-"))
    data = root / "data"
    pg_ctl = _find_bin("pg_ctl")
    stopped = False

    def stop() -> None:
        """Stop the cluster if it is running and delete its folder. Safe to call twice, and before it started."""
        nonlocal stopped
        if stopped:
            return
        stopped = True
        if (data / "postmaster.pid").exists():
            subprocess.run([pg_ctl, "-D", str(data), "-m", "immediate", "-w", "stop"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)

    # Registered before anything is created, so no failure below can leave the folder or a server behind.
    atexit.register(stop)
    _exit_on_signals()
    try:
        subprocess.run(
            [_find_bin("initdb"), "-D", str(data), "-U", "winnowbox", "--auth=trust", "-E", "UTF8", "--locale=C", "-N"],
            check=True,
            capture_output=True,
        )
        port = _free_port()
        opts = (
            f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories= "
            "-c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=60 "
            "-c shared_buffers=32MB -c log_min_messages=warning"
        )
        # The helper starts first, so a SIGKILL between here and the end of start-up is covered too.
        subprocess.run(
            [
                "/bin/sh",
                "-c",
                '"$0" -c "$1" "$2" "$3" "$4" </dev/null >/dev/null 2>&1 &',
                sys.executable,
                _WATCHDOG,
                str(os.getpid()),
                pg_ctl,
                str(root),
            ],
            check=True,
            start_new_session=True,
        )
        started = subprocess.run(
            [pg_ctl, "-D", str(data), "-o", opts, "-w", "-t", "60", "-l", str(root / "pg.log"), "start"],
            capture_output=True,
            text=True,
        )
        if started.returncode != 0:
            log = (root / "pg.log").read_text() if (root / "pg.log").exists() else ""
            raise RuntimeError(f"could not start a temporary Postgres: {started.stderr}\n{log}")
    except BaseException:
        stop()
        raise
    return PgServer(f"host=127.0.0.1 port={port} user=winnowbox dbname=postgres", stop, root)


@pytest.fixture(scope="session")
def pg_server() -> Iterator[PgServer]:
    url = os.environ.get("DATABASE_URL")
    server = PgServer(url, lambda: None) if url else _start_temp_cluster()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture(scope="session")
def pg_dsn(pg_server: PgServer) -> str:
    """One empty database for the whole test process."""
    return pg_server.new_database()


@pytest.fixture
def fresh_db(pg_server: PgServer) -> Iterator[str]:
    """A new empty database for one test."""
    dsn = pg_server.new_database()
    try:
        yield dsn
    finally:
        pg_server.drop_database(dsn)
