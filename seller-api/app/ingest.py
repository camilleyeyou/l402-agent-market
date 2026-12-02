"""Ingestion: read the notes, chunk them, write the search index.

    python -m app.ingest --data data --out index.json

Run at image build time (see the Dockerfile). Exits non-zero on a bad note.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .search import build_index, write_index


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Index seller-api notes for search.")
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("index.json"))
    args = ap.parse_args(argv)

    index = build_index(args.data)
    write_index(index, args.out)
    print(f"indexed {len(index['docs'])} notes, {index['n_chunks']} chunks -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
