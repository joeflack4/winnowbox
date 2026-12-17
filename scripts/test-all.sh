#!/usr/bin/env bash
# The big-release check: every test, not just the smoke subset.
#   scripts/test-all.sh              pytest, Vitest, then Playwright on the desktop and phone profiles
#   scripts/test-all.sh pytest web   run only the named parts (pytest, web, e2e)
# Day to day, `pytest`, `npm test` in web/ and `npm test` in e2e/ run only the smoke subset.
# The per-suite equivalents: `pytest --all` (or TEST_ALL=1), `npm run test:all` in web/ and in e2e/.
set -euo pipefail
cd "$(dirname "$0")/.."

export TEST_ALL=1
PY="python"
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; fi
parts=("$@")
if [ "${#parts[@]}" -eq 0 ]; then parts=(pytest web e2e); fi

for part in "${parts[@]}"; do
  echo "== $part (all tests) =="
  case "$part" in
    pytest) "$PY" -m pytest --all ;;
    web) (cd web && npm run test:all) ;;
    e2e)
      (cd web && npm run build)
      (cd e2e && npm run test:all)
      ;;
    *) echo "unknown part: $part (use pytest, web or e2e)" >&2; exit 2 ;;
  esac
done
echo "All requested suites passed."
