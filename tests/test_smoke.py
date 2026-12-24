import json

from fastapi.testclient import TestClient

from agent_factory import interfaces
from agent_factory.api import main


def test_api_and_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_FACTORY_LOCAL_DIR", str(tmp_path))
    monkeypatch.setattr(main, "LOCAL_DIR", tmp_path)
    monkeypatch.setattr(main, "SETTINGS_FILE", tmp_path / "settings.json")
    main.TRUSTED.add("testclient")  # TestClient's host stands in for this PC
    c = TestClient(main.app, base_url="http://127.0.0.1")

    assert c.get("/api/health").json() == {"ok": True, "mode": "mock"}
    s = c.get("/api/session").json()
    assert s["budget"]["cap"] == 1_000_000_000 and len(s["team"]["agents"]) >= 9

    r = c.post("/api/settings", json={"provider": "openai", "model": "gpt-5", "api_key": "sk-test-12345678"}).json()
    assert r["has_key"] and r["key_hint"] == "…5678" and "sk-test" not in str(r)
    assert c.get("/api/health").json() == {"ok": True, "mode": "live"}
    assert c.post("/api/settings", json={"provider": "nope", "model": "x"}).status_code == 400
    assert c.get("/api/settings").json()["embeddings"] == "local"
    assert c.post("/api/settings", json={"provider": "openai", "model": "gpt-5", "embeddings": "provider"}).json()["embeddings"] == "provider"
    assert c.post("/api/settings", json={"provider": "anthropic", "model": "m", "embeddings": "provider"}).status_code == 400
    r = c.post("/api/settings", json={"provider": "openai", "model": "ClaudeSonnet4.6", "base_url": "https://api.proxion.in/v1/",
                                      "embeddings": "local"}).json()
    assert r["base_url"] == "https://api.proxion.in/v1" and r["has_key"]  # key kept
    assert c.post("/api/settings", json={"provider": "anthropic", "model": "m", "base_url": "https://x"}).status_code == 400
    assert c.post("/api/settings", json={"provider": "openai", "model": "m", "base_url": "ftp://x"}).status_code == 400
    assert c.post("/api/settings", json={"provider": "openai", "model": "m", "base_url": "https://x",
                                         "embeddings": "provider"}).status_code == 400  # a proxy's embeddings are unknown
    providers = {p["id"]: p for p in c.get("/api/providers").json()}
    assert "gemini" in providers
    # Official Generative Language API / OpenAI-compat model codes (ai.google.dev models list, Dec 2026).
    assert providers["gemini"]["models"] == [
        "gemini-helium", "gemini-4-neon", "gemini-4-carbon", "gemini-3.8-flash", "gemini-3.5-flash-lite",
    ]
    assert "gemini-2.5-flash" not in providers["gemini"]["models"]
    assert "gemini-2.5-pro" not in providers["gemini"]["models"]
    r = c.post("/api/settings", json={"provider": "gemini", "model": "gemini-helium", "api_key": "AIza-test-12345678",
                                      "base_url": ""}).json()
    assert r["provider"] == "gemini" and r["model"] == "gemini-helium" and r["has_key"] and r["key_hint"] == "…5678"
    assert "api_key" not in r and "AIza-test" not in str(r)
    got = c.get("/api/settings").json()
    assert got["provider"] == "gemini" and "api_key" not in got and "AIza-test" not in str(got)
    stored = json.loads((tmp_path / "settings.json").read_text())
    assert stored["api_key"] == "AIza-test-12345678" and stored["provider"] == "gemini"


def test_interfaces_import():
    assert interfaces.Usage(1, 2).total == 3
    for proto in (interfaces.Provider, interfaces.Tool, interfaces.Agent, interfaces.MemoryStore, interfaces.BudgetGovernor):
        assert proto.__name__
