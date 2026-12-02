"""The Knowledge API. Search only, no LLM.

It knows nothing about payments: Aperture sits in front and charges 25 sats
for each /v1/docs/{doc_id}. /health and /v1/search are free.

The index is built by `python -m app.ingest` (at image build time) and read
from $INDEX_PATH at startup. Run with:

    uvicorn --factory app.main:create_app
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from .search import read_index, search

DEFAULT_INDEX = "/srv/index.json"
SEARCH_LIMIT = 5


def create_app(index_path: Path | str | None = None) -> FastAPI:
    path = Path(index_path or os.environ.get("INDEX_PATH", DEFAULT_INDEX))
    index: dict[str, Any] = read_index(path)
    app = FastAPI(title="seller-api (Knowledge API)")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "docs": len(index["docs"])}

    @app.get("/v1/search")
    def search_notes(q: str = Query(..., min_length=1, max_length=200)) -> dict:
        return {"query": q, "results": search(index, q, limit=SEARCH_LIMIT)}

    @app.get("/v1/docs/{doc_id}")
    def get_doc(doc_id: str) -> dict:
        doc = index["docs"].get(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="unknown doc_id")
        return {
            "doc_id": doc_id,
            "title": doc["title"],
            "body": doc["body"],
            "source": doc["source"],
        }

    return app
