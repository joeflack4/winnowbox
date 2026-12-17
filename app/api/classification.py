"""Routes: classification rules. Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
GET /classification, PUT /classification, POST /classification/send-to-claude, POST /classification/mark-synced.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
