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
import socket
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

POSTGRES_APP_BIN = "/Applications/Postgres.app/Contents/Versions/latest/bin"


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

    def __init__(self, admin_dsn: str, stop: Callable[[], None]) -> None:
        self.admin_dsn = admin_dsn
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


def _start_temp_cluster() -> PgServer:
    root = Path(tempfile.mkdtemp(prefix="winnowbox-pg-"))
    data = root / "data"
    initdb, pg_ctl = _find_bin("initdb"), _find_bin("pg_ctl")
    subprocess.run(
        [initdb, "-D", str(data), "-U", "winnowbox", "--auth=trust", "-E", "UTF8", "--locale=C", "-N"],
        check=True,
        capture_output=True,
    )
    port = _free_port()
    opts = (
        f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories= "
        "-c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=60 "
        "-c shared_buffers=32MB -c log_min_messages=warning"
    )
    started = subprocess.run(
        [pg_ctl, "-D", str(data), "-o", opts, "-w", "-t", "60", "-l", str(root / "pg.log"), "start"],
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        log = (root / "pg.log").read_text() if (root / "pg.log").exists() else ""
        shutil.rmtree(root, ignore_errors=True)
        raise RuntimeError(f"could not start a temporary Postgres: {started.stderr}\n{log}")

    stopped = False

    def stop() -> None:
        nonlocal stopped
        if stopped:
            return
        stopped = True
        subprocess.run([pg_ctl, "-D", str(data), "-m", "immediate", "-w", "stop"], capture_output=True)
        shutil.rmtree(root, ignore_errors=True)

    atexit.register(stop)
    return PgServer(f"host=127.0.0.1 port={port} user=winnowbox dbname=postgres", stop)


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
