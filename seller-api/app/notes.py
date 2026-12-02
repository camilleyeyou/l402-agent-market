"""Read the Markdown notes in seller-api/data/.

A note is one file: a `# Title` line, a `Source: ...` line (optional), a
`Summary: ...` line (required), then the body. Source and Summary are
metadata: they are not part of the returned body. The doc_id is the file
name without `.md`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DOC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


@dataclass(frozen=True)
class Note:
    doc_id: str
    title: str
    source: str
    summary: str
    body: str

    @property
    def paragraphs(self) -> list[str]:
        return [p.strip() for p in re.split(r"\n\s*\n", self.body) if p.strip()]


def parse_note(path: Path) -> Note:
    doc_id = path.stem
    if not DOC_ID_RE.match(doc_id):
        raise ValueError(f"{path.name}: file name must be lowercase a-z, 0-9 and '-'")

    title = ""
    source = ""
    summary = ""
    body_lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()
        elif not source and stripped.lower().startswith("source:"):
            source = stripped.split(":", 1)[1].strip()
        elif not summary and stripped.lower().startswith("summary:"):
            summary = stripped.split(":", 1)[1].strip()
        else:
            body_lines.append(line.rstrip())

    body = "\n".join(body_lines).strip()
    if not title:
        raise ValueError(f"{path.name}: missing '# Title' line")
    if not summary:
        raise ValueError(f"{path.name}: missing 'Summary:' line")
    if "\n" in summary or len(summary) > 160:
        raise ValueError(f"{path.name}: summary must be one short line")
    if not body:
        raise ValueError(f"{path.name}: empty body")
    return Note(doc_id=doc_id, title=title, source=source or path.name,
                summary=summary, body=body)


def load_notes(data_dir: Path) -> list[Note]:
    notes = [parse_note(p) for p in sorted(Path(data_dir).glob("*.md"))]
    if not notes:
        raise ValueError(f"no notes found in {data_dir}")
    return notes
