"""Routes: labels. Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
GET /labels, POST /labels, PATCH /labels/{id}, DELETE /labels/{id}.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
