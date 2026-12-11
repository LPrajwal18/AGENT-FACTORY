"""Chat and local webhook/API triggers as a FastAPI router for api/ to mount."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .schedule import Scheduler

LOCAL = {"127.0.0.1", "::1"}  # webhooks are local only; the server listens on 0.0.0.0


def make_router(scheduler: Scheduler) -> APIRouter:
    r = APIRouter(prefix="/api")

    def local(req: Request) -> None:
        if not (req.scope.get("af_trusted") or (req.client and req.client.host in LOCAL)):
            raise HTTPException(403, "triggers accept local requests only")

    @r.post("/triggers/chat", status_code=202)
    async def chat(req: Request, body: dict[str, Any]):
        local(req)
        brief = str(body.get("brief") or "").strip()
        if not brief:
            raise HTTPException(400, "brief is required")
        scheduler.spawn(scheduler.run(brief, "chat"))
        return {"accepted": True}

    @r.post("/hooks/{name}", status_code=202)
    async def hook(name: str, req: Request):
        local(req)
        try:
            body = await req.json()
        except ValueError:
            body = {"text": (await req.body()).decode(errors="replace")}
        brief = body.get("brief") if isinstance(body, dict) else None
        scheduler.spawn(scheduler.run(str(brief or f"Webhook {name} received:\n{json.dumps(body)[:8000]}"),
                                      f"webhook:{name}"))
        return {"accepted": True}

    @r.get("/schedules")
    async def schedules(req: Request):
        local(req)
        return scheduler.list()

    @r.post("/schedules", status_code=201)
    async def add(req: Request, body: dict[str, Any]):
        local(req)
        try:
            scheduler.add(str(body["id"]), str(body["brief"]), cron_expr=body.get("cron"),
                          long_running=bool(body.get("long_running")))
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @r.delete("/schedules/{id}")
    async def remove(id: str, req: Request):
        local(req)
        scheduler.remove(id)
        return {"ok": True}

    return r
