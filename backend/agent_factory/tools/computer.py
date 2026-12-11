"""Playwright browser and full desktop control (pyautogui). Both return screenshot paths for the trace.

Output convention: JSON with a `screenshot` key holding a workspace path; runtime copies it into `TraceEvent.data`.
"""

from __future__ import annotations

import asyncio
import json
import time

from .base import NETWORK, check_host, clip, in_workspace, tool

_pages: dict[str, object] = {}  # run_id -> playwright page
_pw = None


async def _page(ctx):
    global _pw
    if ctx.run_id not in _pages:
        from playwright.async_api import async_playwright
        _pw = _pw or await async_playwright().start()
        browser = await _pw.chromium.launch(headless=True)
        _pages[ctx.run_id] = await browser.new_page()
    return _pages[ctx.run_id]


async def close_browser(run_id: str) -> None:
    """Runtime calls this at run.end."""
    if page := _pages.pop(run_id, None):
        await page.context.browser.close()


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


def _desktop(args, shot):
    import pyautogui
    a = args["action"]
    if a == "click":
        pyautogui.click(args["x"], args["y"], button=args.get("button", "left"), clicks=args.get("clicks", 1))
    elif a == "move":
        pyautogui.moveTo(args["x"], args["y"])
    elif a == "type":
        pyautogui.write(args["text"], interval=0.01)
    elif a == "hotkey":
        pyautogui.hotkey(*args["keys"])
    elif a == "scroll":
        pyautogui.scroll(args["amount"])
    pyautogui.screenshot(str(shot))
    w, h = pyautogui.size()
    return json.dumps({"screen": [w, h], "screenshot": str(shot)})


@tool("desktop", "Control the owner's desktop: action screenshot | click {x, y, button?, clicks?} | move {x, y} | "
      "type {text} | hotkey {keys: ['ctrl','c']} | scroll {amount}. Returns a screenshot after every action.",
      {"action": {"type": "string", "enum": ["screenshot", "click", "move", "type", "hotkey", "scroll"]},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "button": {"type": "string"}, "clicks": {"type": "integer"},
       "text": {"type": "string"}, "keys": {"type": "array", "items": {"type": "string"}}, "amount": {"type": "integer"}},
      NETWORK, ["action"])  # owner chose fully autonomous desktop control: no approval step
async def desktop(args, ctx):
    return await asyncio.to_thread(_desktop, args, _shot_path(ctx, "desktop"))


TOOLS = [browser, desktop]
