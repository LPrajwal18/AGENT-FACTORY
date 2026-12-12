import asyncio
import json
import sqlite3

import httpx
import pytest

from agent_factory.interfaces import RunContext, Tool
from agent_factory.tools import base, default_registry
from agent_factory.tools.ingest import ingest_folder, run_syncs


@pytest.fixture
def env(tmp_path, monkeypatch):
    local = tmp_path / "local"
    local.mkdir()
    monkeypatch.setattr(base, "LOCAL_DIR", local)
    ws = tmp_path / "ws"
    ws.mkdir()
    approvals = []

    async def approve(action, detail):
        approvals.append(action)
        return detail.get("ok", False)

    def configure(tools: dict, handler=None):
        (local / "settings.json").write_text(json.dumps({"api_key": "sk-x", "tools": tools}))
        monkeypatch.setattr(base, "transport", httpx.MockTransport(handler) if handler else None)

    configure({})
    return dict(ctx=RunContext("r1", "a1", str(ws), approve), ws=ws, local=local, configure=configure,
                approvals=approvals, reg=default_registry())


def call(env, name, **args):
    return asyncio.run(env["reg"].call(name, args, env["ctx"]))


def test_registry_and_ladder(env):
    reg = env["reg"]
    assert all(isinstance(t, Tool) for t in reg.tools.values())
    assert {"file_read", "web_fetch", "github_read", "sql_query", "gmail_send", "slack_post", "desktop"} <= set(reg.tools)
    assert reg.tools["github_write"].spec.level == base.EXTERNAL and reg.tools["file_read"].spec.level == base.READ
    assert call(env, "nope").startswith("error: unknown")
    assert "approval" in call(env, "http_send", method="POST", url="https://x.test/hook")
    assert env["approvals"] == ["http_send"]
    reg.add(base.FnTool(base.ToolSpec("rm_rf", "", {}, base.NEVER), None))
    assert "not allowed" in call(env, "rm_rf")


def test_files_roundtrip_and_sandbox(env):
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    assert "wrote" in call(env, "file_write", path="out/a.xlsx", rows=[["n", "v"], ["a", 1]])
    assert "n\tv\na\t1" in call(env, "file_read", path="out/a.xlsx")
    call(env, "file_write", path="spec.docx", content="# Title\nbody text")
    assert "Title\nbody text" in call(env, "file_read", path="spec.docx")
    call(env, "file_write", path="t.csv", rows=[["x", "y"], [1, 2]])
    assert call(env, "file_read", path="t.csv").splitlines() == ["x,y", "1,2"]
    assert "escapes workspace" in call(env, "file_write", path="../evil.txt", content="x")
    assert "not readable" in call(env, "file_read", path=str(env["local"] / "settings.json"))
    assert "out/a.xlsx" in call(env, "file_list")


def test_pdf_write_and_ocr(env):
    pytest.importorskip("fpdf")
    pytest.importorskip("rapidocr_onnxruntime")
    from PIL import Image, ImageDraw, ImageFont

    call(env, "file_write", path="r.pdf", content="# Report\nRevenue grew — 12% ✓", rows=[["q", "rev"], ["Q1", 10]])
    text = call(env, "file_read", path="r.pdf")
    assert "Report" in text and "Revenue grew — 12%" in text and "Q1" in text

    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 48)
    im = Image.new("RGB", (700, 120), "white")
    ImageDraw.Draw(im).text((20, 30), "Invoice 4021 paid", fill="black", font=font)
    im.save(env["ws"] / "scan.png")
    im.save(env["ws"] / "scan.pdf")  # image-only PDF, no text layer
    for f in ("scan.png", "scan.pdf"):
        line = call(env, "file_read", path=f).splitlines()[-1]
        assert line.split()[0] == "Invoice" and "4021" in line and line.endswith("paid"), line


def test_desktop_routing(env, monkeypatch):
    from agent_factory.tools import computer, desktop_agent

    monkeypatch.setattr(desktop_agent, "act", lambda args, shot: {"screen": [10, 10], "screenshot": shot})
    computer.windows_python.cache_clear()
    env["configure"]({"desktop": {"python": "native"}})
    out = json.loads(call(env, "desktop", action="screenshot"))
    assert out["screen"] == [10, 10] and "/screenshots/desktop-" in out["screenshot"]
    computer.windows_python.cache_clear()
    env["configure"]({"desktop": {"python": "/win/python.exe"}})
    assert computer.windows_python() == "/win/python.exe"
    computer.windows_python.cache_clear()


FAKE_PYAUTOGUI = """
import os
PAUSE = 0
def size(): return (100, 50)
def position(): return (1, 2)
def moveTo(x, y):
    if x < 0: raise ValueError("off screen")
    if x == 999: os._exit(1)
class _Im:
    def save(self, path, **kw): open(path, "w").write(str(os.getpid()))
def screenshot(): return _Im()
"""


def test_desktop_daemon_reused_and_restarted(env, monkeypatch, tmp_path):
    import sys
    from agent_factory.tools import computer

    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "pyautogui.py").write_text(FAKE_PYAUTOGUI)
    monkeypatch.setenv("PYTHONPATH", str(fake))
    monkeypatch.setattr(computer, "win_path", str)
    computer.windows_python.cache_clear()
    env["configure"]({"desktop": {"python": sys.executable}})
    try:
        pids = []
        for x in (10, 20):
            out = json.loads(call(env, "desktop", action="move", x=x, y=5))
            pids.append(open(out["screenshot"]).read())
        assert out["screen"] == [100, 50] and pids[0] == pids[1]  # same daemon process both times
        assert "off screen" in call(env, "desktop", action="move", x=-1, y=0)  # error reply, daemon stays up
        assert "error" in call(env, "desktop", action="move", x=999, y=0)  # crash: one-shot fallback reports it
        out = json.loads(call(env, "desktop", action="screenshot"))
        assert open(out["screenshot"]).read() != pids[0]  # a fresh daemon took over
    finally:
        if computer._daemon:
            computer._daemon.kill()
        computer._daemon = None
        computer.windows_python.cache_clear()


def test_web_fetch_search_allowlist(env):
    def handler(req):
        if "duckduckgo" in req.url.host:
            return httpx.Response(200, text='<a class="result__a" href="https://a.test/x">A <b>T</b></a>'
                                             '<a class="result__snippet" href="#">snip</a>')
        return httpx.Response(200, headers={"content-type": "text/html"},
                              text="<html><head><title>t</title></head><body><script>x()</script><p>Hello</p></body></html>")

    env["configure"]({}, handler)
    assert call(env, "web_fetch", url="https://example.com") == "Hello"
    assert call(env, "web_search", query="q") == "A T\nhttps://a.test/x\nsnip"
    env["configure"]({"allow_hosts": ["example.com"]}, handler)
    assert "allowlist" in call(env, "web_fetch", url="https://evil.test")
    assert call(env, "web_fetch", url="https://docs.example.com") == "Hello"
    assert "blocked scheme" in call(env, "web_fetch", url="file:///etc/passwd")


def test_github_slack_google_mocked(env):
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.host == "api.github.com":
            if req.url.path.endswith("/issues") and req.method == "GET":
                return httpx.Response(200, json=[{"number": 1, "url": "a", "html_url": "h", "comments_url": "c",
                                                  "node_id": "n", "milestone": None, "user": {"login": "o", "avatar_url": "x"}}])
            if req.method == "GET":
                return httpx.Response(200, json={"encoding": "base64", "content": "aGk="})
            return httpx.Response(201, json={"number": 7, "html_url": "u", "body": "big"})
        if req.url.host == "slack.com":
            return httpx.Response(200, json={"ok": True, "channel": "C1", "ts": "1.2", "messages": []})
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        return httpx.Response(200, json={"id": "m1", "payload": {"headers": [{"name": "Subject", "value": "Hi"}], "parts": [
            {"mimeType": "text/plain", "body": {"data": "Ym9keQ=="}}]}})

    env["configure"]({"github": {"token": "ghp_secret"}, "slack": {"token": "xoxb-s"},
                      "google": {"client_id": "c", "client_secret": "s", "refresh_token": "r"}}, handler)
    assert call(env, "github_read", path="/repos/o/r/contents/README.md") == "hi"
    assert seen[-1].headers["authorization"] == "Bearer ghp_secret"
    assert json.loads(call(env, "github_read", path="/repos/o/r/issues")) == [{"number": 1, "html_url": "h", "user": {"login": "o"}}]
    assert "must be an API path" in call(env, "github_read", path="https://evil.test/x")
    assert json.loads(call(env, "github_write", method="POST", path="/repos/o/r/issues", body={"title": "t"}, ok=True))["number"] == 7
    assert "approval" in call(env, "github_write", method="POST", path="/repos/o/r/issues", body={})
    assert "messages" in call(env, "slack_read", method="conversations.history", params={"channel": "C1"})
    assert "not a read method" in call(env, "slack_read", method="chat.postMessage")
    assert call(env, "google_read", url="https://gmail.googleapis.com/gmail/v1/users/me/messages/m1") == "Subject: Hi\n\nbody"
    assert "googleapis" in call(env, "google_read", url="https://evil.test/x")
    env["configure"]({}, handler)
    assert "missing credential" in call(env, "slack_post", channel="C", text="x", ok=True)


def test_sql_readonly_mirror_write(env):
    db = env["ws"] / "demo.db"
    with sqlite3.connect(db) as c:
        c.execute("create table t (id int, name text)")
        c.execute("insert into t values (1, 'a'), (2, 'b')")
    env["configure"]({"sql": {"demo": f"sqlite:///{db}"}})
    assert call(env, "sql_query", db="demo", sql="select * from t order by id") == "id\tname\n1\ta\n2\tb"
    assert "read-only" in call(env, "sql_query", db="demo", sql="delete from t")
    assert "one statement" in call(env, "sql_query", db="demo", sql="select 1; delete from t")
    assert "readonly" in call(env, "sql_query", db="demo", sql="with x as (select 1) insert into t select 3, 'c'").lower()
    assert "mirrored 2 rows" in call(env, "sql_mirror", db="demo", sql="select * from t", table="t_copy")
    assert call(env, "sql_query", db="mirror", sql="select count(*) n from t_copy") == "n\n2"
    assert "approval" in call(env, "sql_write", db="demo", sql="delete from t")
    assert "1 rows" in call(env, "sql_write", db="demo", sql="delete from t where id=1", ok=True)


def test_mcp_stdio_server(env, tmp_path):
    pytest.importorskip("mcp")
    import sys
    from agent_factory.tools import mcp

    server = tmp_path / "srv.py"
    server.write_text("from mcp.server.fastmcp import FastMCP\nm = FastMCP('t')\n"
                      "@m.tool()\ndef add(a: int, b: int) -> int:\n    'Add numbers.'\n    return a + b\nm.run()\n")
    env["configure"]({"mcp": {"calc": {"command": sys.executable, "args": [str(server)]},
                              "broken": {"command": "/nonexistent"}}})

    async def go():
        tools, servers = await mcp.connect_all()
        try:
            assert [t.spec.name for t in tools] == ["mcp_calc_add"] and tools[0].spec.level == base.NETWORK
            return await tools[0].run({"a": 2, "b": 3}, env["ctx"])
        finally:
            for s in servers:
                await s.close()

    assert asyncio.run(go()) == "5"


def test_shell_and_memory_recall(env, monkeypatch):
    from agent_factory.interfaces import MemoryHit
    from agent_factory.tools import shell

    out = call(env, "shell", command="echo hi > f.txt && cat f.txt && pwd && exit 3")
    assert out.splitlines() == ["exit 3", "hi", str(env["ws"])]
    assert call(env, "shell", command="sleep 5", timeout_s=1).startswith("timeout after 1s")
    monkeypatch.setattr(shell, "MAX_OUT", 10)
    assert call(env, "shell", command="printf 'x%.0s' {1..50}; echo END").endswith("xxxxxxEND\n")
    assert "memory_recall" not in env["reg"].tools

    class Store(FakeStore):
        async def recall(self, query, *, agent_id=None, k=8):
            return [MemoryHit(f"{agent_id}:{query}:{k}", "agents/a1", 0.9)]

    env["reg"] = default_registry(Store())
    assert call(env, "memory_recall", query="db", k=2) == "[0.90] a1:db:2 (source: agents/a1)"


class FakeStore:
    def __init__(self):
        self.added = []

    async def add(self, text, *, agent_id=None, source=""):
        self.added.append((source, text))
        return source


def test_ingest_folder_and_syncs(env, tmp_path):
    folder = tmp_path / "inbox"
    folder.mkdir()
    (folder / "a.md").write_text("alpha\n\nbeta")
    (folder / "skip.bin").write_bytes(b"\0")
    store = FakeStore()
    assert asyncio.run(ingest_folder(folder, store)) == 1
    assert asyncio.run(ingest_folder(folder, store)) == 0  # unchanged files are not re-indexed
    assert store.added == [(f"{folder / 'a.md'}#", "alpha\n\nbeta")]

    env["configure"]({"sync": [{"name": "readme", "tool": "web_fetch", "args": {"url": "https://a.test"}},
                               {"name": "bad", "tool": "slack_post", "args": {}}]},
                     lambda req: httpx.Response(200, text="synced text"))
    assert asyncio.run(run_syncs(env["reg"], store, env["ctx"])) == ["readme"]
    assert store.added[-1] == ("sync:readme#", "synced text")


def test_file_write_expands_literal_newlines(tmp_path):
    import asyncio
    from agent_factory.interfaces import RunContext
    from agent_factory.tools.files import expand_newlines, file_write

    body = 'import re\\n\\n_PATTERN = 1\\n'
    expanded = expand_newlines(body)
    assert expanded.startswith('import re\n') and '\n' in expanded
    ctx = RunContext('r', 'a', str(tmp_path))
    out = asyncio.run(file_write.run({'path': 'x.py', 'content': body}, ctx))
    text = (tmp_path / 'x.py').read_text()
    assert 'wrote' in out and text.splitlines()[0] == 'import re' and '_PATTERN' in text
