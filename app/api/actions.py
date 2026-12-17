"""Routes: actions. Owner: WP5.

Routes to implement here (paths are relative to the ``/api`` prefix that ``app/main.py`` adds):
GET /actions, POST /actions, PUT /actions/order, PATCH /actions/{id}, DELETE /actions/{id}, POST /actions/{id}/run, POST /classify-all. Declare /actions/order before /actions/{id}.

Contract: ``docs/api/openapi.yaml``. Models: ``app.api.schemas``. Do not edit ``app/main.py``;
this router is already included.
"""

from fastapi import APIRouter

router = APIRouter()
