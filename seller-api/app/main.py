"""Phase 1 stub of the Knowledge API.

It knows nothing about payments: Aperture sits in front and charges for
/v1/docs/{doc_id}. Phase 2 replaces the fixed data with real notes.
"""

from fastapi import FastAPI

app = FastAPI(title="seller-api (phase 1 stub)")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/v1/search")
def search(q: str = "") -> dict:
    return {
        "query": q,
        "results": [
            {
                "doc_id": "stub-1",
                "title": "Stub note",
                "preview": "A fixed preview from the phase 1 stub.",
            }
        ],
    }


@app.get("/v1/docs/{doc_id}")
def get_doc(doc_id: str) -> dict:
    return {
        "doc_id": doc_id,
        "title": f"Stub note {doc_id}",
        "body": f"Fixed body for {doc_id}. Phase 2 serves real notes.",
        "source": "phase-1 stub",
    }
