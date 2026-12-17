# Winnowbox

A private, dark-mode web app that sorts one Gmail inbox by label, lets you act on one or many emails, and wraps Claude skills as one-click actions. One owner, one mailbox. FastAPI, React and Postgres.

Status: skeleton. The contract is frozen; features are being built in parallel. The plan is in [docs/IMPLEMENTATION_GUIDE.md](docs/IMPLEMENTATION_GUIDE.md), open questions in [docs/QUESTIONS.md](docs/QUESTIONS.md), the API in [docs/api/openapi.yaml](docs/api/openapi.yaml), and the functions packages share in [docs/INTERNAL_INTERFACES.md](docs/INTERNAL_INTERFACES.md).

The app starts in demo mode with made-up emails. Real mode never shows fake data. No mailbox address, token or secret is ever stored in this repository.

## Develop

Needs Python 3.13, Node 22 and Postgres 16 (only for database tests).

```bash
uv venv --python 3.13 .venv && uv pip install -r requirements-dev.txt   # or: python -m venv .venv && pip install -r requirements-dev.txt
(cd web && npm ci && npm run build)
.venv/bin/uvicorn app.main:create_app --factory --reload                  # API and built web app on :8000
(cd web && npm run dev)                                                   # Vite on :5173, proxies /api to :8000
```

## Check

Day to day, the default commands run only a small smoke subset (about 10% of each suite: sign-in and auth refusals, CSRF and idempotency, sync, Gmail writes, confirm, classify through the callback, migrations, the private-data scan, the API contract, and a few browser tests). The lists are `tests/smoke.txt`, `web/smoke-tests.json` and `e2e/smoke-tests.json`; naming files, `-k` or node IDs always runs exactly those.

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest                      # smoke subset; starts a throwaway Postgres, or set DATABASE_URL to use a server
(cd web && npm run lint && npm test && npm run gen:api:check && npm run build)   # npm test = smoke Vitest files
(cd e2e && npm test)                  # smoke Playwright: a few desktop tests and one phone test
```

For a big release, run everything (pytest, Vitest, and Playwright on the desktop and phone profiles):

```bash
scripts/test-all.sh                   # or one part: scripts/test-all.sh pytest | web | e2e
.venv/bin/pytest --all                # per suite: pytest --all (or TEST_ALL=1)
(cd web && npm run test:all)          # every Vitest file
(cd e2e && npm run test:all)          # every Playwright test, both profiles
```

A test that is not in a smoke list still runs in the full run. On GitHub, pushes to `main` run the smoke checks and then deploy; the "Full tests" workflow (Actions tab, Run workflow; also nightly) runs everything and never deploys.

`npm run gen:api` regenerates `web/src/api/types.ts` from `docs/api/openapi.yaml`.
`scripts/test_db.sh COMMAND` runs any command with `DATABASE_URL` pointing at a throwaway cluster.

## License

MIT, see [LICENSE](LICENSE).
