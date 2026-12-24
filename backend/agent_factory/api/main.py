"""Agent Factory mock API.

Serves one scripted golden-path factory session plus the built React app.
The only writable state is the model settings file under `.local/`, which is gitignored.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..providers import OPENAI_COMPAT, gemini_connected
from . import live
from .gemini_login import make_gemini_router
from .guard import LOOPBACK, Guard, default_gateway, lan_token
from .mock_session import PROVIDERS, SESSION

ROOT = Path(__file__).resolve().parents[3]
DIST = ROOT / "frontend" / "dist"
LOCAL_DIR = Path(os.environ.get("AGENT_FACTORY_LOCAL_DIR", ROOT / ".local"))
SETTINGS_FILE = LOCAL_DIR / "settings.json"

@asynccontextmanager
async def lifespan(_: FastAPI):
    live.factory().start()
    yield
    live.factory().stop()


app = FastAPI(title="Agent Factory", version="0.1.0", lifespan=lifespan)
# The UI is normally served from this same origin; CORS covers the Vite dev server and a Windows browser that opens
# the WSL IP (e.g. http://172.30.x.x:5173): loopback and private-LAN hosts on the UI/API ports only.
PRIVATE_ORIGIN = (r"https?://(localhost|127(\.\d+){3}|\[::1\]|10(\.\d+){3}|192\.168(\.\d+){2}"
                  r"|172\.(1[6-9]|2\d|3[01])(\.\d+){2})(:(8790|5173))?")
app.add_middleware(CORSMiddleware, allow_methods=["*"], allow_headers=["*"], allow_origin_regex=PRIVATE_ORIGIN)
TRUSTED = LOOPBACK | ({gw} if (gw := default_gateway()) else set())
app.add_middleware(Guard, trusted=TRUSTED,
                   token=lan_token(LOCAL_DIR) if os.environ.get("AGENT_FACTORY_ALLOW_LAN") == "1" else None)
app.include_router(live.router)  # all before the SPA catch-all below
app.include_router(live.scheduler_router)
app.include_router(live.fleet_router)
app.include_router(live.company_router)
app.include_router(live.connect_router)
app.include_router(make_gemini_router())


class SettingsIn(BaseModel):
    provider: str
    model: str
    api_key: str | None = None  # None keeps the stored key; "" clears it
    watch_folder: str | None = None  # None keeps it; "" stops watching
    embeddings: Literal["local", "provider"] | None = None  # None keeps it
    base_url: str | None = None  # OpenAI-compatible endpoint override (proxy); None keeps it, "" uses the default


def _read_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def _public_settings(raw: dict) -> dict:
    key = raw.get("api_key") or ""
    return {
        "provider": raw.get("provider", "anthropic"),
        "model": raw.get("model", "claude-sonnet-4-5"),
        "has_key": bool(key),
        "key_hint": f"…{key[-4:]}" if len(key) >= 8 else ("set" if key else ""),
        "watch_folder": raw.get("watch_folder", ""),
        "embeddings": raw.get("embeddings", "local"),
        "base_url": raw.get("base_url", ""),
        "stored_at": ".local/settings.json (gitignored)",
        "gemini_connected": gemini_connected(),
    }


@app.get("/api/health")
def health() -> dict:
    # Saved Settings key means runs use the real provider; the scripted session is only a UI fallback.
    raw = _read_settings()
    return {"ok": True, "mode": "live" if raw.get("api_key") or gemini_connected() else "mock"}


@app.get("/api/session")
def session() -> dict:
    return SESSION


@app.get("/api/providers")
def providers() -> list:
    return PROVIDERS


@app.get("/api/settings")
def get_settings() -> dict:
    return _public_settings(_read_settings())


@app.post("/api/settings")
async def save_settings(body: SettingsIn) -> dict:
    if body.provider not in {p["id"] for p in PROVIDERS}:
        raise HTTPException(400, "unknown provider")
    folder = (body.watch_folder or "").strip()
    if folder and not Path(folder).expanduser().is_dir():
        raise HTTPException(400, "watch_folder must be an existing folder on this machine (WSL path)")
    url = (body.base_url or "").strip().rstrip("/")
    if url and (body.provider not in OPENAI_COMPAT or not url.startswith(("https://", "http://"))):
        raise HTTPException(400, "base_url needs an OpenAI-compatible provider and an http(s) URL")
    if body.embeddings == "provider" and (url or not OPENAI_COMPAT.get(body.provider, (None,) * 3)[2]):
        raise HTTPException(400, f"{body.provider} has no embeddings API; keep local embeddings")
    current = _read_settings()
    current["provider"] = body.provider
    if body.embeddings:
        current["embeddings"] = body.embeddings
    if body.base_url is not None:
        current["base_url"] = url
    current["model"] = body.model
    if body.api_key is not None:
        current["api_key"] = body.api_key.strip()
    if body.watch_folder is not None:
        current["watch_folder"] = folder
        if live._factory:  # running app: (re)start the watcher now
            live._factory.watch(folder)
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(current, indent=2))
    os.chmod(SETTINGS_FILE, 0o600)
    return _public_settings(current)


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        target = (DIST / path).resolve()
        if path and target.is_relative_to(DIST.resolve()) and target.is_file():
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
