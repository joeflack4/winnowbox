"""Runs the demo server (e2e/serve.py) on a Windows CI runner. Used only by the "Desktop app" workflow.

psycopg's async connections need the selector event loop, and Windows' default is the proactor one.
Needs E2E_PG_ADMIN_URL, E2E_PASSWORD and E2E_PORT, like serve.py. Run from the repository root.
"""

import asyncio
import runpy

import uvicorn.loops.asyncio

asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
uvicorn.loops.asyncio.asyncio_loop_factory = lambda use_subprocess=False: asyncio.SelectorEventLoop
runpy.run_path("e2e/serve.py", run_name="__main__")
