import asyncio
import hashlib
import math
import os
import sqlite3
import time

import pytest

from agent_factory.interfaces import ChatResult, MemoryStore, Message, Usage
from agent_factory.memory import LocalMemory, Vault, chunks, purge_traces, redact

pytest.importorskip("lancedb")


async def bow_embed(texts):
    """Offline stand-in for the embedding model: hashed bag of words, unit length."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for w in t.lower().split():
            v[int(hashlib.md5(w.strip(".,").encode()).hexdigest(), 16) % 64] += 1
        n = math.sqrt(sum(x * x for x in v)) or 1
        out.append([x / n for x in v])
    return out


class FakeLLM:
    id = "fake"

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        self.prompts.append(messages[-1].content)
        return ChatResult(self.reply, usage=Usage(10, 5))


def test_redact():
    s = ("key sk-ant-api03-abcdefghijklmnop1234 gh ghp_abcdefghijklmnopqrstuvwxyz12 mail a.b@corp.io "
         "call +1 (415) 555-0100 card 4111 1111 1111 1111 password=hunter22 db postgres://u:pw123@h/db "
         "Authorization: Bearer abcdefghijklmnopqrstu date 2026-12-11 run 1765440000000 total 1234567")
    r = redact(s)
    for leak in ("sk-ant", "ghp_", "a.b@corp.io", "555-0100", "4111", "hunter22", "pw123", "abcdefghijklmnopqrstu"):
        assert leak not in r, leak
    assert "2026-12-11" in r and "1765440000000" in r and "1234567" in r and "password=[SECRET]" in r


@pytest.mark.parametrize("text, want", [
    ("pay with sk_live_51HxAbCdEfGhIjKlMn and rk_test_abcdef123456", "pay with [SECRET] and [SECRET]"),
    ("hook whsec_abcdefghij1234", "hook [SECRET]"),
    ("STRIPE_SECRET_KEY=sk_live_51Habcdefghij", "STRIPE_SECRET_KEY=[SECRET]"),
    ("export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "export AWS_SECRET_ACCESS_KEY=[SECRET]"),
    ("GITHUB_TOKEN: 'a1B2c3D4e5F6'", "GITHUB_TOKEN: '[SECRET]'"),
    ("SECRET_KEY_BASE=3b1f9e0c47a2d85f6e09c1b7a4d2f8e05c3a9b6d1e7f20a4", "SECRET_KEY_BASE=[SECRET]"),
    ("OPENAI_API_KEY=\"Xyz12345Abc\"", "OPENAI_API_KEY=\"[SECRET]\""),
    ("db_password=hunter", "db_password=[SECRET]"),
    ("sort_key=name1 sort_key=created_at_desc primary_key=user_id token_count=1234 cache_key=v2_2024_12_11",
     "sort_key=name1 sort_key=created_at_desc primary_key=user_id token_count=1234 cache_key=v2_2024_12_11"),
    ("Call +55 12 3923-5555.", "Call [PHONE]."),
    ("tel +44 20 7946 0958, +1-415-555-0100, +91 98765 43210", "tel [PHONE], [PHONE], [PHONE]"),
    ("pi is 3.14159265358979 and v1.2.3", "pi is 3.14159265358979 and v1.2.3"),
])
def test_redact_stripe_env_intl_phone(text, want):
    assert redact(text) == want


def test_redact_names_and_addresses():
    pytest.importorskip("spacy")
    r = redact("John Smith lives at 221B Baker Street, London. We use Postgres on Friday.")
    assert r == "[NAME] lives at [ADDRESS], London. We use Postgres on Friday."


def test_chunks():
    assert chunks("x" * 4500) == ["x" * 2000, "x" * 2000, "x" * 500]
    assert chunks("a\n\nb") == ["a\n\nb"]


def test_vault_backlinks_and_chat(tmp_path):
    v = Vault(tmp_path)
    note = v.log_chat("run1", "coder", [Message("system", "hidden"), Message("user", "hi"), Message("assistant", "yo")])
    v.log_chat("run1", "coder", [Message("user", "again")])
    text = v.read(note)
    assert "hidden" not in text and "again" in text and "[[agents/coder]]" in text
    assert v.read(f"daily/{note.split('/')[1]}").count("run1") == 1
    assert v.backlinks("agents/coder") == [note]
    with pytest.raises(PermissionError):
        v.write("../x", "no")


def test_store_add_recall_scope_dedupe(tmp_path):
    usage = []
    llm = FakeLLM("The owner prefers Postgres for analytics.\n- Deploys happen on Fridays\n")
    m = LocalMemory(tmp_path, bow_embed, extractor=llm, model="m", on_usage=usage.append)
    assert isinstance(m, MemoryStore)

    async def go():
        await m.add("long chat... my email is me@x.com", agent_id="data")
        assert "[EMAIL]" in llm.prompts[0] and "me@x.com" not in llm.prompts[0]
        first = await m.add("same again", agent_id="data")  # extractor returns the same facts: deduped
        m.extractor = None
        await m.add("Team uses Slack channel ops for incidents.")
        await m.add("Coder agent likes tabs.", agent_id="coder")
        return first, await m.recall("which database for analytics postgres", agent_id="data", k=3)

    first, hits = asyncio.run(go())
    assert len(usage) == 2 and first
    assert hits[0].text == "The owner prefers Postgres for analytics." and hits[0].score > 0.3
    assert all("tabs" not in h.text for h in hits)  # other agents' memories stay private
    assert any("Slack" in h.text for h in hits)  # team memories are shared
    note = (tmp_path / "vault/agents/data.md").read_text()
    assert note.count("Postgres") == 1 and "[[team/knowledge]]" in note


def test_documents_replace_chunks_and_notes(tmp_path):
    m = LocalMemory(tmp_path, bow_embed)

    async def go():
        await m.add("old fact about llamas", source="/in/a.md#")
        await m.add("new fact about alpacas\n\n" + "y" * 2500, source="/in/a.md#")
        await m.write_note("team/runbook", "Restart the api with scripts/run.sh. Contact ops@corp.com")
        return await m.recall("llamas alpacas", k=10), await m.recall("restart api runbook", k=1)

    hits, note_hits = asyncio.run(go())
    assert not any("llamas" in h.text for h in hits)
    assert {h.source for h in hits} >= {"/in/a.md#0", "/in/a.md#1"}
    assert note_hits[0].source == "team/runbook#0" and "[EMAIL]" in note_hits[0].text
    assert "ops@corp.com" in (tmp_path / "vault/team/runbook.md").read_text()  # vault stays the owner's original


def test_purge_traces(tmp_path):
    db = tmp_path / "factory.db"
    now = int(time.time() * 1000)
    with sqlite3.connect(db) as c:
        c.execute("create table events (ts_ms int, x text)")
        c.execute("create table settings (k text)")
        c.executemany("insert into events values (?, ?)", [(now - 91 * 86_400_000, "old"), (now, "new")])
        c.execute("insert into settings values ('keep')")
    shots = tmp_path / "ws/r1/screenshots"
    shots.mkdir(parents=True)
    (shots / "old.png").write_bytes(b"")
    (shots / "new.png").write_bytes(b"")
    os.utime(shots / "old.png", (time.time() - 100 * 86400,) * 2)
    assert purge_traces(db, screenshots_root=tmp_path / "ws") == 1
    with sqlite3.connect(db) as c:
        assert c.execute("select x from events").fetchall() == [("new",)]
        assert c.execute("select count(*) from settings").fetchone() == (1,)
    assert [p.name for p in shots.iterdir()] == ["new.png"]


def test_each_embedding_space_has_its_own_table(tmp_path):
    class Switch:
        space = ""

        async def __call__(self, texts):
            vecs = await bow_embed(texts)
            return [v + [0.0] * 16 for v in vecs] if self.space else vecs  # provider vectors have another width

    emb = Switch()
    m = LocalMemory(tmp_path, emb)

    async def go():
        await m.add("local fact about llamas", source="/a.md#")
        emb.space = "openai"
        await m.add("provider fact about alpacas", source="/b.md#")
        provider_hits = await m.recall("fact", k=10)
        emb.space = ""
        return provider_hits, await m.recall("fact", k=10)

    provider_hits, local_hits = asyncio.run(go())
    assert [h.text for h in provider_hits] == ["provider fact about alpacas"]
    assert [h.text for h in local_hits] == ["local fact about llamas"]
