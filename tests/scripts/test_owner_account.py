"""scripts/owner_account.py: the owner's address and temporary password, with nothing secret printed."""

from __future__ import annotations

import io

import psycopg
import pytest

from app.core.auth import verify_password
from app.core.migrate import migrate
from tests.pgfixtures import system_connect
from tests.scripts.conftest import load_script

pytestmark = pytest.mark.db


async def test_address_and_temporary_password(
    fresh_db: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async with await system_connect(fresh_db) as conn:
        await migrate(conn)
    script = load_script("owner_account")
    kept: dict[str, str] = {}
    monkeypatch.setattr(script, "keychain_save", kept.__setitem__)
    monkeypatch.setattr(script, "keychain_read", kept.get)
    monkeypatch.setenv("DATABASE_URL", fresh_db)

    monkeypatch.setattr("sys.stdin", io.StringIO("Someone@Example.com\n"))
    assert script.main(["email"]) == 0
    assert script.main(["check"]) == 1
    assert script.main(["temporary-password"]) == 0
    assert script.main(["check"]) == 0
    with psycopg.connect(fresh_db) as c:
        row = c.execute("select email, password_hash, must_change_password from users where is_owner").fetchone()
    assert row is not None and row[0] == "someone@example.com" and row[2] is True
    password = kept["winnowbox-temp-password"]
    assert verify_password(password, row[1])
    printed = capsys.readouterr().out
    assert password not in printed and "example.com" not in printed.lower()
