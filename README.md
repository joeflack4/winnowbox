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

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest                      # starts a throwaway Postgres; or set DATABASE_URL to use a server
cd web && npm run lint && npm test && npm run gen:api:check && npm run build
```

`npm run gen:api` regenerates `web/src/api/types.ts` from `docs/api/openapi.yaml`.
`scripts/test_db.sh COMMAND` runs any command with `DATABASE_URL` pointing at a throwaway cluster.

## License

MIT, see [LICENSE](LICENSE).
