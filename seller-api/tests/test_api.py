"""Tests for the Knowledge API: /v1/search (free) and /v1/docs/{doc_id} (paid
behind Aperture). No payments here, and no LLM anywhere in the seller."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ingest import main as ingest_main
from app.main import create_app
from app.notes import load_notes

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
QUESTIONS = json.loads((ROOT / "tests" / "sample_questions.json").read_text())
NOTES = {n.doc_id: n for n in load_notes(DATA)}


@pytest.fixture(scope="session")
def client(tmp_path_factory) -> TestClient:
    out = tmp_path_factory.mktemp("idx") / "index.json"
    assert ingest_main(["--data", str(DATA), "--out", str(out)]) == 0
    return TestClient(create_app(out))


# --- data -----------------------------------------------------------------

def test_at_least_twelve_notes():
    assert len(NOTES) >= 12


def test_every_note_has_title_summary_body_source():
    for n in NOTES.values():
        assert n.title and n.summary and n.body and n.source, n.doc_id
        assert not n.body.startswith("#"), n.doc_id
        assert "Source:" not in n.body and "Summary:" not in n.body, n.doc_id


# --- /v1/search -----------------------------------------------------------

def test_search_shape(client):
    r = client.get("/v1/search", params={"q": "payment channel"})
    assert r.status_code == 200
    results = r.json()["results"]
    assert 1 <= len(results) <= 5
    for res in results:
        assert set(res) >= {"doc_id", "title", "preview"}
        assert res["doc_id"] in NOTES
        assert res["title"] == NOTES[res["doc_id"]].title
    ids = [res["doc_id"] for res in results]
    assert len(ids) == len(set(ids)), "results must be distinct docs"


def test_search_returns_at_most_five(client):
    # A broad query that matches most notes.
    r = client.get("/v1/search", params={"q": "lightning payment node channel invoice hash"})
    assert len(r.json()["results"]) == 5


def test_search_requires_q(client):
    assert client.get("/v1/search").status_code == 422
    assert client.get("/v1/search", params={"q": ""}).status_code == 422


def test_search_no_match_is_empty(client):
    r = client.get("/v1/search", params={"q": "zebra xylophone"})
    assert r.status_code == 200 and r.json()["results"] == []


def test_search_preview_is_the_summary(client):
    for x in QUESTIONS:
        for res in client.get("/v1/search", params={"q": x["q"]}).json()["results"]:
            assert res["preview"] == NOTES[res["doc_id"]].summary


def test_summary_is_indexed(client):
    # "anyone can verify" appears only in the preimage note's summary line.
    top = client.get("/v1/search", params={"q": "verify"}).json()["results"][0]
    assert top["doc_id"] == "preimage-proof-of-payment"


def test_search_previews_do_not_give_content_away(client):
    """The free preview is the one-line summary: no run of five consecutive
    body words, no source line, nothing near the body's size."""
    seen = set()
    for x in QUESTIONS:
        for res in client.get("/v1/search", params={"q": x["q"]}).json()["results"]:
            seen.add(res["doc_id"])
            body = NOTES[res["doc_id"]].body
            preview = res["preview"]
            assert "\n" not in preview and len(preview) <= 120, preview
            assert len(preview) < len(body) / 4
            assert NOTES[res["doc_id"]].source not in preview
            body_words = re.findall(r"[a-z0-9']+", body.lower())
            grams = {" ".join(body_words[i:i + 5]) for i in range(len(body_words) - 4)}
            pw = re.findall(r"[a-z0-9']+", preview.lower())
            for i in range(len(pw) - 4):
                assert " ".join(pw[i:i + 5]) not in grams, preview
    assert len(seen) >= 12, "the check should have seen most previews"


@pytest.mark.parametrize("x", QUESTIONS, ids=[x["doc_id"] for x in QUESTIONS])
def test_sample_question_finds_its_doc_first(client, x):
    top = client.get("/v1/search", params={"q": x["q"]}).json()["results"][0]
    assert top["doc_id"] == x["doc_id"]


def test_first_ten_questions_pick_ten_distinct_docs(client):
    # scripts/check-phase2.sh buys the top hit of the first ten questions.
    tops = [client.get("/v1/search", params={"q": x["q"]}).json()["results"][0]["doc_id"]
            for x in QUESTIONS[:10]]
    assert len(set(tops)) == 10


# --- /v1/docs/{doc_id} ----------------------------------------------------

def test_get_doc_returns_full_note(client):
    for doc_id, note in NOTES.items():
        r = client.get(f"/v1/docs/{doc_id}")
        assert r.status_code == 200
        assert r.json() == {"doc_id": doc_id, "title": note.title, "body": note.body,
                            "source": note.source}
        assert "Summary:" not in r.json()["body"]


@pytest.mark.parametrize("bad", ["nope", "MACAROONS", "macaroons.md", "..%2Fdata%2Fmacaroons"])
def test_unknown_doc_is_404(client, bad):
    assert client.get(f"/v1/docs/{bad}").status_code == 404


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["docs"] == len(NOTES)


# --- no LLM ---------------------------------------------------------------

def test_no_llm_in_the_seller():
    banned = re.compile(r"\b(anthropic|openai|langchain|langgraph|transformers|llama|ollama)\b", re.I)
    reqs = list(ROOT.glob("requirements*.txt"))
    sources = list((ROOT / "app").glob("*.py"))
    for p in reqs + sources:
        assert not banned.search(p.read_text()), p.name
