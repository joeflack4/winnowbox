"""Routes: settings. Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
GET /settings, PATCH /settings.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
