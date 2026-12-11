"""Playwright browser and full desktop control (pyautogui). Both return screenshot paths for the trace.

Output convention: JSON with a `screenshot` key holding a workspace path; runtime copies it into `TraceEvent.data`.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from . import desktop_agent
from .base import NETWORK, check_host, clip, in_workspace, settings, tool

_pages: dict[str, object] = {}  # run_id -> playwright page
_pw = None
LIBS = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright")) / "libs"


async def _page(ctx):
    global _pw
    if ctx.run_id not in _pages:
        from playwright.async_api import async_playwright
        _pw = _pw or await async_playwright().start()
        env = dict(os.environ)
        if LIBS.is_dir():  # libraries unpacked by scripts/browser-setup.sh when there is no sudo
            env["LD_LIBRARY_PATH"] = f"{LIBS}:{env.get('LD_LIBRARY_PATH', '')}"
        browser = await _pw.chromium.launch(headless=True, env=env)
        _pages[ctx.run_id] = await browser.new_page()
    return _pages[ctx.run_id]


async def close_browser(run_id: str) -> None:
    """Runtime calls this at run.end."""
    global _pw
    if page := _pages.pop(run_id, None):
        await page.context.browser.close()
    if _pw and not _pages:
        await _pw.stop()
        _pw = None


def _shot_path(ctx, kind: str):
    p = in_workspace(ctx, f"screenshots/{kind}-{int(time.time() * 1000)}.png")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


@tool("browser", "Drive a headless browser. action: goto {url} | click {selector} | fill {selector, text} | "
      "press {key} | text (page text) | screenshot. Every action except text returns a screenshot.",
      {"action": {"type": "string", "enum": ["goto", "click", "fill", "press", "text", "screenshot"]},
       "url": {"type": "string"}, "selector": {"type": "string"}, "text": {"type": "string"}, "key": {"type": "string"}},
      NETWORK, ["action"])
async def browser(args, ctx):
    page, a = await _page(ctx), args["action"]
    if a == "goto":
        check_host(args["url"])
        await page.goto(args["url"])
    elif a == "click":
        await page.click(args["selector"])
    elif a == "fill":
        await page.fill(args["selector"], args["text"])
    elif a == "press":
        await page.keyboard.press(args["key"])
    elif a == "text":
        return clip(await page.inner_text("body"))
    shot = _shot_path(ctx, "browser")
    await page.screenshot(path=str(shot))
    return json.dumps({"url": page.url, "title": await page.title(), "screenshot": str(shot)})


def _out(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, cwd="/", check=True).stdout.strip()


@functools.cache
def windows_python() -> str | None:
    """On WSL the owner's desktop is Windows (WSLg's X display only shows Linux apps), so desktop control runs in
    Windows Python (scripts/desktop-setup.sh). `tools.desktop.python` overrides the path; "native" uses this process."""
    p = settings().get("desktop", {}).get("python")
    if p:
        return None if p == "native" else p
    try:
        if "microsoft" not in Path("/proc/version").read_text().lower():
            return None
    except OSError:
        return None
    appdata = _out("cmd.exe", "/c", "echo %LOCALAPPDATA%")
    return _out("wslpath", "-u", appdata + r"\agent-factory\desktop-venv\Scripts\python.exe")


@functools.cache
def _win_root() -> str:
    return _out("wslpath", "-w", "/").rstrip("\\")


def win_path(p: str | Path) -> str:
    return _win_root() + str(p).replace("/", "\\")


_daemon: subprocess.Popen | None = None
_daemon_lock = threading.Lock()


def _daemon_call(winpy: str, req: str, timeout: float = 60) -> dict | None:
    """One request to the long-lived Windows daemon (started on first use). None if the daemon died."""
    global _daemon
    with _daemon_lock:
        if _daemon is None or _daemon.poll() is not None:
            _daemon = subprocess.Popen([winpy, "-u", win_path(desktop_agent.__file__), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd="/")
        killer = threading.Timer(timeout, _daemon.kill)  # a hung action must not hang the run
        killer.start()
        try:
            _daemon.stdin.write(req + "\n")
            _daemon.stdin.flush()
            line = _daemon.stdout.readline()
        except OSError:
            line = ""
        finally:
            killer.cancel()
        if not line:
            _daemon.kill()
            _daemon = None
            return None
        return json.loads(line)


def _desktop(args, shot: Path) -> str:
    winpy = windows_python()
    if winpy is None:
        return json.dumps(desktop_agent.act(args, str(shot)))
    req = json.dumps({"args": args, "shot": win_path(shot)})
    out = _daemon_call(winpy, req)
    if out is None:  # daemon could not start or crashed: one-shot run reports the real error
        r = subprocess.run([winpy, win_path(desktop_agent.__file__)], input=req,
                           capture_output=True, text=True, timeout=60, cwd="/")
        if r.returncode:
            raise RuntimeError(f"windows desktop agent failed: {r.stderr.strip()[-500:]}")
        out = json.loads(r.stdout)
    if "error" in out:
        raise RuntimeError(out["error"])
    return json.dumps({**out, "screenshot": str(shot)})


@tool("desktop", "Control the owner's desktop: action screenshot | click {x, y, button?, clicks?} | move {x, y} | "
      "type {text} | hotkey {keys: ['ctrl','c']} | scroll {amount}. Returns a screenshot after every action.",
      {"action": {"type": "string", "enum": ["screenshot", "click", "move", "type", "hotkey", "scroll"]},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "button": {"type": "string"}, "clicks": {"type": "integer"},
       "text": {"type": "string"}, "keys": {"type": "array", "items": {"type": "string"}}, "amount": {"type": "integer"}},
      NETWORK, ["action"])  # owner chose fully autonomous desktop control: no approval step
async def desktop(args, ctx):
    return await asyncio.to_thread(_desktop, args, _shot_path(ctx, "desktop"))


TOOLS = [browser, desktop]
