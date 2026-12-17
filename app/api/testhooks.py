"""Routes: test hooks (mounted only when TEST_HOOKS=1). Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
POST /test/reset, /test/gmail/fail-next, /test/gmail/add-message, /test/runner/complete, /test/clock.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
