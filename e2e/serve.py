"""Run the real app for the end-to-end tests, with everything it needs and nothing it does not.

Started by Playwright (see ``playwright.config.ts``), never by hand. It:

- starts a throwaway Postgres (a private cluster in a temp folder, or, when ``E2E_PG_ADMIN_URL`` names
  a disposable server such as the CI service container, a new randomly named database inside it);
  ``DATABASE_URL`` from the environment is deliberately ignored so an existing database is never used;
- builds the sign-in secret in memory from ``E2E_PASSWORD`` (scrypt hash, random session key), so the
  password exists only in the environment of this process and of the tests;
- runs uvicorn on ``E2E_PORT`` with the demo mailbox, the demo runner and the test hooks on;
- stops the server and deletes the database when it gets SIGTERM or SIGINT, or when its parent (Playwright) is gone.

Needs ``E2E_PASSWORD`` and ``E2E_PORT``. Run from the repository root.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _database() -> tuple[str, object]:
    """A DSN for an empty database and the server object that owns it (closed on exit)."""
    from tests.pgfixtures import PgServer, _start_temp_cluster

    admin = os.environ.get("E2E_PG_ADMIN_URL")
    server = PgServer(admin, lambda: None) if admin else _start_temp_cluster()
    return server.new_database(), server


def main() -> int:
    password = os.environ.get("E2E_PASSWORD", "")
    port = int(os.environ.get("E2E_PORT", "0"))
    if len(password) < 16 or not port:
        print("E2E_PASSWORD and E2E_PORT are required (run `npm test` in e2e/).", file=sys.stderr)
        return 2

    from app.core.auth import hash_password

    dsn, server = _database()
    try:
        env = os.environ
        for name in ("DATABASE_URL", "E2E_PG_ADMIN_URL", "WINNOWBOX_CORE_FILE", "WINNOWBOX_GMAIL", "WINNOWBOX_CLAUDE", "WINNOWBOX_GOOGLE"):
            env.pop(name, None)
        env["DATABASE_URL"] = dsn
        env["WINNOWBOX_CORE"] = json.dumps(
            {"owner_email": "owner@example.com", "password_hash": hash_password(password), "session_key": secrets.token_urlsafe(48)}
        )
        env["GMAIL_MODE"] = "demo"
        env["RUNNER_MODE"] = "demo"
        env["TEST_HOOKS"] = "1"
        env["SIGNUPS_OPEN"] = "1"
        env["PUBLIC_BASE_URL"] = f"http://127.0.0.1:{port}"
        env.pop("E2E_PASSWORD", None)  # the server process no longer needs it

        import uvicorn

        from app.main import create_app

        # uvicorn handles SIGTERM and SIGINT itself, then sends the signal to the previous handler so that the
        # process dies at once. Leave it a handler that does nothing, so the clean-up below always runs.
        for name in ("SIGTERM", "SIGINT"):
            signal.signal(getattr(signal, name), lambda *_: None)
        config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, access_log=False, log_level="warning")
        web_server = uvicorn.Server(config)
        parent = os.getppid()

        def stop_when_orphaned() -> None:
            while os.getppid() == parent:
                time.sleep(1)
            web_server.should_exit = True

        threading.Thread(target=stop_when_orphaned, daemon=True).start()
        web_server.run()
    finally:
        server.close()  # type: ignore[attr-defined]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
