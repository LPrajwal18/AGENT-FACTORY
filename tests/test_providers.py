import asyncio
import json

import httpx

from agent_factory import providers
from agent_factory.interfaces import Message, ToolCall, ToolSpec
from agent_factory.providers import Anthropic, OpenAICompat

TOOL = ToolSpec("sql.query", "Run read-only SQL", {"type": "object", "properties": {"q": {"type": "string"}}})


def sse_client(events: list[dict], seen: list):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.headers, json.loads(req.content)))
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_backoff_on_429_overflow_and_arg_repair():
    from agent_factory.providers.common import ContextOverflow, ProviderError, parse_args, sse

    answers = [httpx.Response(429, text="slow down", headers={"retry-after": "3"}),
               httpx.Response(503, text="overloaded"),
               httpx.Response(200, text='data: {"ok": 1}\n\ndata: not json\n\ndata: [DONE]\n\n')]
    waits = []

    async def sleep(s):
        waits.append(s)

    async def go(client, **kw):
        return [x async for x in sse(client, "https://x/v1/chat", {}, {}, sleep=sleep, **kw)]

    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: answers.pop(0)))
    assert asyncio.run(go(client)) == [{"ok": 1}] and waits[0] == 3 and len(waits) == 2

    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    try:
        asyncio.run(go(httpx.AsyncClient(transport=httpx.MockTransport(timeout)), attempts=2))
        raise AssertionError("expected a timeout")
    except ProviderError as e:
        assert e.status == 0 and e.retryable and len(waits) == 3

    big = httpx.MockTransport(lambda req: httpx.Response(400, text='{"error": "prompt is too long: 210000 tokens"}'))
    try:
        asyncio.run(go(httpx.AsyncClient(transport=big)))
        raise AssertionError("expected overflow")
    except ContextOverflow as e:
        assert e.overflow and not e.retryable

    assert parse_args('```json\n{"q": "x",}\n```') == {"q": "x"}
    assert parse_args('Sure: {"q": 1}') == {"q": 1} and parse_args("{q: 1") == {"_raw": "{q: 1"}


def test_openai_compat_streams_text_tools_usage():
    events = [
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo", "tool_calls": [{"index": 0, "id": "c1", "function": {"name": "sql_query", "arguments": '{"q":'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"select 1"}'}}]}}]},
        {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": 800}}},
    ]
    seen, deltas = [], []
    p = OpenAICompat("openai", "https://x/v1", "sk-secret-key", max_tokens_field="max_completion_tokens",
                     client=sse_client(events, seen))
    history = [Message("system", "sys"), Message("user", "hi"),
               Message("assistant", "", tool_calls=[ToolCall("c0", "sql.query", {"q": "x"})]),
               Message("tool", "rows", name="sql.query", tool_call_id="c0")]
    r = asyncio.run(p.chat(history, model="gpt-5", tools=[TOOL], on_text=deltas.append))
    assert r.text == "Hello" and deltas == ["Hel", "lo"]
    assert r.tool_calls[0].name == "sql.query" and r.tool_calls[0].args == {"q": "select 1"}
    assert (r.usage.input_tokens, r.usage.cached_tokens, r.usage.output_tokens) == (1000, 800, 10)
    assert abs(r.usage.cost_usd - (200 * 1.25 + 800 * 0.125 + 10 * 10) / 1e6) < 1e-12
    headers, body = seen[0]
    assert body["max_completion_tokens"] == 4096 and body["tools"][0]["function"]["name"] == "sql_query"
    assert body["messages"][2]["tool_calls"][0]["function"]["name"] == "sql_query"
    assert "sk-secret" not in repr(p)


def test_openai_compat_proxy_counts_cache_outside_prompt():
    events = [{"choices": [], "usage": {"prompt_tokens": 166, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": 5760}}}]
    p = OpenAICompat("openai", "https://proxy/v1", "k", client=sse_client(events, []))
    r = asyncio.run(p.chat([Message("user", "hi")], model="ClaudeSonnet4.6"))
    assert (r.usage.input_tokens, r.usage.cached_tokens) == (5926, 5760) and r.usage.cost_usd > 0


def test_anthropic_caching_and_stream():
    events = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 50, "cache_read_input_tokens": 900, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "sql_query"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"q": "a"}'}},
        {"type": "message_delta", "usage": {"output_tokens": 20}},
    ]
    seen = []
    p = Anthropic("sk-ant-secret", client=sse_client(events, seen))
    history = [Message("system", "rules"), Message("user", "go"),
               Message("assistant", "", tool_calls=[ToolCall("a", "x", {}), ToolCall("b", "x", {})]),
               Message("tool", "1", tool_call_id="a"), Message("tool", "2", tool_call_id="b")]
    r = asyncio.run(p.chat(history, model="claude-sonnet-4-5", tools=[TOOL]))
    assert r.text == "ok" and r.tool_calls[0].name == "sql.query" and r.tool_calls[0].args == {"q": "a"}
    assert (r.usage.input_tokens, r.usage.cached_tokens, r.usage.output_tokens) == (950, 900, 20)
    headers, body = seen[0]
    assert headers["x-api-key"] == "sk-ant-secret"
    assert body["system"][0]["cache_control"] and body["tools"][-1]["cache_control"]
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]  # tool results merged
    assert len(body["messages"][2]["content"]) == 2 and body["messages"][-1]["content"][-1]["cache_control"]


def test_from_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    try:
        providers.from_settings()
        raise AssertionError("expected LookupError without a key")
    except LookupError:
        pass
    (tmp_path / "settings.json").write_text(json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": "k"}))
    p, model = providers.from_settings()
    assert p.id == "deepseek" and model == "deepseek-chat"
    for pid in ("anthropic", "openai", "gemini", "qwen", "openrouter"):
        assert providers.make(pid, "k").id == pid
    (tmp_path / "settings.json").write_text(json.dumps({"provider": "gemini", "model": "gemini-helium", "api_key": "k"}))
    p, model = providers.from_settings()
    assert p.id == "gemini" and model == "gemini-helium"
    assert p._url == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_gemini_calls_google_and_replays_thought_signatures():
    events = [
        {"choices": [{"delta": {"content": [{"type": "text", "text": "ok"}],
                                "tool_calls": [{"index": 0, "id": "g1", "function": {"name": "sql_query", "arguments": '{"q":"select 1"}'},
                                                "extra_content": {"google": {"thought_signature": "sig-tool"}}}]}}]},
        {"choices": [{"delta": {"extra_content": {"google": {"thought_signature": "sig-msg"}}}}]},
        {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 4}},
    ]
    seen = []
    p = providers.make("gemini", "gem-secret-key")
    p._client = sse_client(events, seen)
    r = asyncio.run(p.chat([Message("user", "hi")], model="gemini-helium", tools=[TOOL]))
    assert p.id == "gemini" and p._url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert r.text == "ok" and r.extra["thought_signature"] == "sig-msg"
    assert r.tool_calls[0].extra["thought_signature"] == "sig-tool"
    headers, body = seen[0]
    assert headers["authorization"] == "Bearer gem-secret-key"
    assert body["model"] == "gemini-helium" and body["max_tokens"] == 16384
    assert "gem-secret" not in repr(p)

    seen2 = []
    p._client = sse_client([{"choices": [{"delta": {"content": "done"}}]}], seen2)
    history = [Message("user", "hi"),
               Message("assistant", "ok", tool_calls=r.tool_calls, extra=r.extra),
               Message("tool", "1", name="sql.query", tool_call_id="g1")]
    asyncio.run(p.chat(history, model="gemini-helium", tools=[TOOL], max_tokens=20000))
    replay = seen2[0][1]
    assert replay["max_tokens"] == 20000
    assert replay["messages"][1]["extra_content"]["google"]["thought_signature"] == "sig-msg"
    assert replay["messages"][1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig-tool"


def test_base_url_overrides_openai_compatible_endpoint(tmp_path, monkeypatch):
    import json as _json
    from agent_factory import providers
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(_json.dumps({"provider": "openai", "model": "ClaudeSonnet4.6",
                                                          "api_key": "k" * 12, "base_url": "https://api.proxion.in/v1"}))
    p, model = providers.from_settings()
    assert (p._url, model, p._embed_model) == ("https://api.proxion.in/v1", "ClaudeSonnet4.6", None)
    assert providers.make("openai", "k")._url == "https://api.openai.com/v1"


def test_parse_args_repairs_raw_newlines_in_strings():
    from agent_factory.providers.common import parse_args

    raw = '{"path": "a.py", "content": "import re' + chr(10) + '_PATTERN = 1"}'
    got = parse_args(raw)
    assert got["path"] == "a.py" and got["content"] == "import re" + chr(10) + "_PATTERN = 1"
