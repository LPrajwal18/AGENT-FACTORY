"""Agent Factory mock API.

Serves one scripted golden-path factory session plus the built React app.
The only writable state is the model settings file under `.local/`, which is gitignored.
"""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import live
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
app.include_router(live.router)  # both before the SPA catch-all below
app.include_router(live.scheduler_router)


class SettingsIn(BaseModel):
    provider: str
    model: str
    api_key: str | None = None  # None keeps the stored key; "" clears it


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
        "stored_at": ".local/settings.json (gitignored)",
    }


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "mode": "mock"}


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
def save_settings(body: SettingsIn) -> dict:
    if body.provider not in {p["id"] for p in PROVIDERS}:
        raise HTTPException(400, "unknown provider")
    current = _read_settings()
    current["provider"] = body.provider
    current["model"] = body.model
    if body.api_key is not None:
        current["api_key"] = body.api_key.strip()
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
