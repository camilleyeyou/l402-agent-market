"""A small BM25 index over the notes. Pure Python, no extra packages.

Each paragraph of a note is one chunk. A doc's score adds three parts:
its best chunk's BM25 score (a focused match), a smaller BM25 score over
the whole note (terms spread across paragraphs), and a boost for query
terms in its title. Results are ranked per doc, so they are always
distinct docs.

Previews are keywords, not sentences: /v1/search is free, so it must not
give a note's content away. A preview lists the note's most distinctive
words (by tf-idf) and its length, never a phrase from the body.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .notes import Note, load_notes

K1 = 1.5
B = 0.75
TITLE_WEIGHT = 1.0
DOC_WEIGHT = 0.5
PREVIEW_KEYWORDS = 5
INDEX_VERSION = 1

STOPWORDS = frozenset(
    """a about after all also an and any are as at be because been before but by
    can cannot could do does each either for from get gets has have how i if in
    into is it its just like may more most much must my need needs no nor not
    of off on once one only or other our out over own same should so some such
    than that the their them then there these they this those to too two under
    until up us very was way we were what when where which while who why will
    with without would you your
    already always being both done happen happens know make makes made mean
    means new nothing ones per tell tells thing things use used uses using
    want work works anything mostly called often usually""".split()
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    """Tiny suffix stripper so 'channels' matches 'channel'. Applied to
    both notes and queries, so it only needs to be consistent."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed") and not word.endswith("eed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def words(text: str) -> list[str]:
    return [w for w in _WORD_RE.findall(text.lower()) if w not in STOPWORDS and len(w) > 1]


def tokenize(text: str) -> list[str]:
    return [stem(w) for w in words(text)]


def _preview(note: Note, doc_df: Counter, n_docs: int) -> str:
    """Keywords + word count. No sentence from the body appears here.

    Keywords are the body's most distinctive words (tf * idf across notes),
    skipping title words, numbers and words under four letters."""
    title_terms = set(tokenize(note.title))
    surface: dict[str, Counter] = {}
    tf: Counter = Counter()
    for w in words(note.body):
        t = stem(w)
        if t in title_terms or len(w) < 4 or any(ch.isdigit() for ch in w):
            continue
        tf[t] += 1
        surface.setdefault(t, Counter())[w] += 1
    scored = sorted(
        tf, key=lambda t: (-tf[t] * math.log(n_docs / doc_df.get(t, 1)), t)
    )
    keywords = [surface[t].most_common(1)[0][0] for t in scored[:PREVIEW_KEYWORDS]]
    n_words = len(note.body.split())
    return f"Covers: {', '.join(keywords)} ({n_words} words)"


def build_index(data_dir: Path) -> dict[str, Any]:
    notes = load_notes(data_dir)
    chunks: list[dict[str, Any]] = []
    for note in notes:
        for i, para in enumerate(note.paragraphs):
            chunks.append({"doc_id": note.doc_id, "n": i, "tf": dict(Counter(tokenize(para)))})
    df: Counter = Counter()
    for c in chunks:
        df.update(c["tf"].keys())
    doc_tf = {n.doc_id: Counter(tokenize(n.body)) for n in notes}
    doc_df: Counter = Counter()
    for tf in doc_tf.values():
        doc_df.update(tf.keys())
    lengths = [sum(c["tf"].values()) for c in chunks]
    doc_lengths = [sum(tf.values()) for tf in doc_tf.values()]
    return {
        "version": INDEX_VERSION,
        "avg_len": sum(lengths) / len(lengths),
        "n_chunks": len(chunks),
        "df": dict(df),
        "chunks": chunks,
        "doc_avg_len": sum(doc_lengths) / len(doc_lengths),
        "doc_df": dict(doc_df),
        "docs": {
            n.doc_id: {
                "title": n.title,
                "source": n.source,
                "body": n.body,
                "title_terms": sorted(set(tokenize(n.title))),
                "tf": dict(doc_tf[n.doc_id]),
                "preview": _preview(n, doc_df, len(notes)),
            }
            for n in notes
        },
    }


def write_index(index: dict[str, Any], out: Path) -> None:
    Path(out).write_text(json.dumps(index, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def read_index(path: Path) -> dict[str, Any]:
    index = json.loads(Path(path).read_text(encoding="utf-8"))
    if index.get("version") != INDEX_VERSION:
        raise ValueError(f"{path}: index version {index.get('version')}, want {INDEX_VERSION}")
    return index


def _idf(n: int, df: int) -> float:
    return math.log(1 + (n - df + 0.5) / (df + 0.5))


def _bm25(tf: dict[str, int], terms: list[str], idf: dict[str, float], avg: float) -> float:
    length = sum(tf.values())
    s = 0.0
    for t in terms:
        f = tf.get(t, 0)
        if f:
            s += idf[t] * f * (K1 + 1) / (f + K1 * (1 - B + B * length / avg))
    return s


def search(index: dict[str, Any], query: str, limit: int = 5) -> list[dict[str, Any]]:
    terms = list(dict.fromkeys(tokenize(query)))
    if not terms:
        return []
    idf = {t: _idf(index["n_chunks"], index["df"].get(t, 0)) for t in terms}
    doc_idf = {t: _idf(len(index["docs"]), index["doc_df"].get(t, 0)) for t in terms}

    best: dict[str, float] = {}
    for c in index["chunks"]:
        s = _bm25(c["tf"], terms, idf, index["avg_len"])
        if s > best.get(c["doc_id"], 0.0):
            best[c["doc_id"]] = s

    scores: dict[str, float] = {}
    for doc_id, doc in index["docs"].items():
        s = best.get(doc_id, 0.0)
        s += DOC_WEIGHT * _bm25(doc["tf"], terms, doc_idf, index["doc_avg_len"])
        s += TITLE_WEIGHT * sum(idf[t] for t in terms if t in doc["title_terms"])
        if s > 0:
            scores[doc_id] = s

    ranked = sorted(scores, key=lambda d: (-scores[d], d))[:limit]
    return [
        {
            "doc_id": d,
            "title": index["docs"][d]["title"],
            "preview": index["docs"][d]["preview"],
            "score": round(scores[d], 3),
        }
        for d in ranked
    ]
