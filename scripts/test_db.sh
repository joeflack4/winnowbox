#!/usr/bin/env bash
# Run a command with DATABASE_URL pointing at a throwaway Postgres cluster.
#   scripts/test_db.sh pytest -q
#   scripts/test_db.sh uvicorn app.main:create_app --factory
# The cluster lives in a temp directory on a free loopback port and is deleted on exit.
# It never touches an existing database. Needs Postgres binaries (PG_BIN, Postgres.app, or PATH).
# pytest does not need this script: tests/pgfixtures.py starts its own cluster.
set -euo pipefail

if [ "$#" -eq 0 ]; then
  echo "usage: $0 COMMAND [ARGS...]" >&2
  exit 2
fi

BIN="${PG_BIN:-}"
if [ -z "$BIN" ] && [ -x /Applications/Postgres.app/Contents/Versions/latest/bin/initdb ]; then
  BIN=/Applications/Postgres.app/Contents/Versions/latest/bin
fi
if [ -z "$BIN" ]; then BIN="$(dirname "$(command -v initdb)")"; fi

ROOT="$(mktemp -d -t winnowbox-pg)"
PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
cleanup() { "$BIN/pg_ctl" -D "$ROOT/data" -m immediate -w stop >/dev/null 2>&1 || true; rm -rf "$ROOT"; }
trap cleanup EXIT

"$BIN/initdb" -D "$ROOT/data" -U winnowbox --auth=trust -E UTF8 --locale=C -N >/dev/null
"$BIN/pg_ctl" -D "$ROOT/data" -w -t 60 -l "$ROOT/pg.log" \
  -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories= -c fsync=off -c max_connections=60" start >/dev/null
"$BIN/createdb" -h 127.0.0.1 -p "$PORT" -U winnowbox winnowbox_dev

export DATABASE_URL="postgresql://winnowbox@127.0.0.1:$PORT/winnowbox_dev"
"$@"
