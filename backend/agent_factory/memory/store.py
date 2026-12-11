"""LocalMemory: the MemoryStore. LanceDB vectors + Markdown vault + optional LLM fact extraction, all redacted.

- `add(text)`: redact; with an extractor, distill durable facts (one LLM call); skip near-duplicates; store vectors
  and append each fact to the agent's (or team's) vault note. A `source` ending in '#' marks a document
  (ingested file, connector sync, vault note): it is chunked, replaces that document's previous chunks
  (stored as `<source>0`, `<source>1`, …) and skips extraction.
- `recall(query)`: the agent's own memories plus team memories, best first.
- `write_note(path, body)`: writes the vault note as given (owner-local) and indexes it redacted.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from ..interfaces import MemoryHit, Message, Provider, Usage
from .redact import redact
from .vault import Vault

Embed = Callable[[list[str]], Awaitable[list[list[float]]]]
DEFAULT_LOCAL_MODEL = "BAAI/bge-small-en-v1.5"
DUPLICATE = 0.95

EXTRACT = ("Extract the durable facts worth remembering from the text below: preferences, decisions, names of "
           "systems, constraints, outcomes. One short self-contained fact per line, no bullets. "
           "If nothing is worth keeping, reply NONE.\n\n")


def local_embedder(model: str = DEFAULT_LOCAL_MODEL) -> Embed:
    """sentence-transformers on CPU; the model downloads once into the HF cache, then works offline."""
    st = None

    def encode(texts):
        nonlocal st
        if st is None:
            from sentence_transformers import SentenceTransformer
            st = SentenceTransformer(model, device="cpu")
        return st.encode(texts, normalize_embeddings=True).tolist()

    async def embed(texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(encode, texts)
    return embed


def provider_embedder(provider: Provider, model: str | None = None) -> Embed:
    async def embed(texts: list[str]) -> list[list[float]]:
        return await provider.embed(texts, model=model)
    return embed


def _q(s: str) -> str:
    return s.replace("'", "''")


def chunks(text: str, size: int = 2000) -> list[str]:
    """Paragraph-packed chunks of at most `size` chars."""
    out, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > size:
            out.append(para[:size])
            para = para[size:]
        if cur and len(cur) + len(para) + 2 > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{para}" if cur else para
    return [c for c in out + [cur] if c.strip()]


class LocalMemory:
    def __init__(self, root: str | Path, embed: Embed | None = None, *, extractor: Provider | None = None,
                 model: str = "", on_usage: Callable[[Usage], None] | None = None):
        """root holds `vault/` and `vectors/`. on_usage receives extraction token usage for the budget."""
        self.root = Path(root)
        self.vault = Vault(self.root / "vault")
        self.embed = embed or local_embedder()
        self.extractor, self.model, self.on_usage = extractor, model, on_usage
        self._tables = {}

    def _tbl(self, dim: int | None = None):
        """One table per embedding space (`embed.space`, default local): vectors from different embedders don't mix."""
        space = getattr(self.embed, "space", "")
        name = f"memories-{space}" if space else "memories"
        if name not in self._tables:
            import lancedb
            import pyarrow as pa
            db = lancedb.connect(self.root / "vectors")
            if name in db.list_tables().tables:
                self._tables[name] = db.open_table(name)
            elif dim:
                schema = pa.schema([("id", pa.string()), ("text", pa.string()), ("agent_id", pa.string()),
                                    ("source", pa.string()), ("ts", pa.int64()), ("vector", pa.list_(pa.float32(), dim))])
                self._tables[name] = db.create_table(name, schema=schema)
        return self._tables.get(name)

    async def _facts(self, text: str) -> list[str]:
        if not self.extractor:
            return [text]
        r = await self.extractor.chat([Message("user", EXTRACT + text)], model=self.model, max_tokens=512)
        if self.on_usage:
            self.on_usage(r.usage)
        lines = [ln.strip(" -*\t") for ln in r.text.splitlines()]
        return [ln for ln in lines if ln and ln.upper() != "NONE"]

    def _search(self, vec, agent_id: str | None, k: int, exact_scope: bool = False):
        tbl = self._tbl()
        if tbl is None:
            return []
        scope = f"agent_id = '{_q(agent_id or '')}'" if exact_scope or not agent_id else \
            f"(agent_id = '' OR agent_id = '{_q(agent_id)}')"
        return tbl.search(vec).distance_type("cosine").where(scope, prefilter=True).limit(k).to_list()

    async def add(self, text: str, *, agent_id: str | None = None, source: str = "") -> str:
        text = redact(text).strip()
        doc = source.endswith("#")
        parts = chunks(text) if doc else (await self._facts(text) if text else [])
        tbl = self._tbl()
        if doc and tbl is not None:
            await asyncio.to_thread(tbl.delete, f"starts_with(source, '{_q(source)}')")
        if not parts:
            return ""
        vecs = await self.embed(parts)
        tbl = self._tbl(len(vecs[0]))
        rows, ids = [], []
        for i, (part, vec) in enumerate(zip(parts, vecs)):
            dup = None if doc else next(iter(await asyncio.to_thread(self._search, vec, agent_id, 1, True)), None)
            if dup and 1 - dup["_distance"] >= DUPLICATE:
                ids.append(dup["id"])
                continue
            rows.append({"id": uuid.uuid4().hex[:12], "text": part, "agent_id": agent_id or "",
                         "source": f"{source}{i}" if doc else source, "ts": int(time.time() * 1000), "vector": vec})
            ids.append(rows[-1]["id"])
        if rows:
            await asyncio.to_thread(tbl.add, rows)
        if rows and not doc:
            note = f"agents/{agent_id}" if agent_id else "team/knowledge"
            title = f"# {agent_id}\n\nMemories of [[agents/{agent_id}]]. Team: [[team/knowledge]]\n\n" if agent_id \
                else "# Team knowledge\n\n"
            src = f" (from {source})" if source else ""
            self.vault.append(note, "".join(f"- {r['text']}{src} ^{r['id']}\n" for r in rows), title)
        return ids[0]

    async def recall(self, query: str, *, agent_id: str | None = None, k: int = 8) -> list[MemoryHit]:
        vec = (await self.embed([redact(query)]))[0]
        hits = await asyncio.to_thread(self._search, vec, agent_id, k)
        return [MemoryHit(h["text"], h["source"] or h["id"], round(1 - h["_distance"], 4)) for h in hits]

    async def write_note(self, path: str, body: str) -> None:
        p = self.vault.write(path, body)
        await self.add(body, source=self.vault.name(p) + "#")
