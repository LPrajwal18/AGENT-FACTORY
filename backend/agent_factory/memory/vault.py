"""Obsidian-compatible Markdown vault: plain .md files linked with [[wikilinks]], readable and editable by the owner.

Layout: agents/<id>.md (an agent's memories), team/knowledge.md (shared memories), chats/<date>/<run>.md
(transcripts linking [[agents/<id>]] and [[daily/<date>]]), daily/<date>.md, plus any note an agent writes.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from ..interfaces import Message

LINK = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")


class Vault:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, note: str) -> Path:
        note = note if note.endswith(".md") else note + ".md"
        p = (self.root / note).resolve()
        if not p.is_relative_to(self.root):
            raise PermissionError(f"note escapes vault: {note}")
        return p

    def write(self, note: str, body: str) -> Path:
        p = self.path(note)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        return p

    def append(self, note: str, text: str, header: str = "") -> None:
        p = self.path(note)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a") as f:
            if header and f.tell() == 0:
                f.write(header)
            f.write(text)

    def read(self, note: str) -> str:
        return self.path(note).read_text()

    def name(self, p: Path) -> str:
        return p.relative_to(self.root).with_suffix("").as_posix()

    def backlinks(self, note: str) -> list[str]:
        """Notes linking to `note` via [[note]] or [[note|alias]] (matched by full path or file name)."""
        target = note.removesuffix(".md")
        hits = []
        for p in sorted(self.root.rglob("*.md")):
            links = {m.strip() for m in LINK.findall(p.read_text("utf-8", "replace"))}
            if target in links or target.rsplit("/", 1)[-1] in links:
                hits.append(self.name(p))
        return [h for h in hits if h != target]

    def log_chat(self, run_id: str, agent_id: str, messages: list[Message]) -> str:
        """Append a run's transcript; returns the note name. Callers redact first if needed."""
        day = time.strftime("%Y-%m-%d")
        note = f"chats/{day}/{run_id}"
        header = f"---\nrun: {run_id}\ndate: {day}\n---\n# Run {run_id}\n\nDay: [[daily/{day}]]\n"
        body = "".join(f"\n### {m.role}{f' ({m.name})' if m.name else ''} · [[agents/{agent_id}]]\n\n{m.content}\n"
                       for m in messages if m.role != "system")
        new = not self.path(note).exists()
        self.append(note, body, header)
        if new:
            self.append(f"daily/{day}", f"- [[{note}]]\n", f"# {day}\n\n")
        return note
