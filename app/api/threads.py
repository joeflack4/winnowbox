"""Routes: thread changes. Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
GET /threads/{id}; POST /threads/labels, /threads/move, /threads/confirm, /threads/archive, /threads/trash, /threads/{id}/reply, /threads/{id}/forward. Declare the fixed paths (labels, move, confirm, archive, trash) before the parameterised ones.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
