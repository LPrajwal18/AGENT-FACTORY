"""Token savers for what agents read back: a TOON-style compact encoding for JSON tool output, an output cap, and
optional local LLMLingua-2 compression for long plain text. Each returns the tokens it saved per technique."""

from __future__ import annotations

import asyncio
import json
from typing import Any

TOOL_OUTPUT_CHARS = 12_000
LINGUA_MIN_CHARS = 4_000
LINGUA_MODEL = "microsoft/llmlingua-2-bert-base-multilingual-cased-meetingbank"  # ~0.7 GB; -xlm-roberta-large is 2.2 GB
_UNSAFE = set(',\n:{}[]"')

Saved = dict[str, int]


def _cell(x: Any) -> str:
    return x if isinstance(x, str) and x and not _UNSAFE & set(x) and x.strip() == x else json.dumps(x, ensure_ascii=False)


def toon(v: Any) -> str:
    """Compact encoding: uniform lists of flat objects become a header row plus one CSV-like line per item
    (`[2]{id,name}:` then `1,Rock`), objects `{k:v}`, strings unquoted when unambiguous."""
    if isinstance(v, list) and v and all(isinstance(r, dict) for r in v):
        keys = list(v[0])
        if keys and all(list(r) == keys and not any(isinstance(x, (dict, list)) for x in r.values()) for r in v):
            return f"[{len(v)}]{{{','.join(keys)}}}:\n" + "\n".join(",".join(_cell(r[k]) for k in keys) for r in v)
    if isinstance(v, dict):
        return "{" + ",".join(f"{_cell(k)}:{toon(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ",".join(toon(x) for x in v) + "]"
    return _cell(v)


def tokens(n_chars: int) -> int:
    return max(0, n_chars) // 4  # shortcut: ~4 chars per token, same estimate as the agent loop


def compact_output(out: str) -> tuple[str, Saved]:
    saved: Saved = {}
    try:
        v = json.loads(out)
    except (ValueError, TypeError):
        v = None
    if isinstance(v, (dict, list)):
        enc = toon(v)
        if len(enc) < len(out):
            saved["toon"], out = tokens(len(out) - len(enc)), enc
    if len(out) > TOOL_OUTPUT_CHARS:
        half = TOOL_OUTPUT_CHARS // 2
        saved["output cap"] = tokens(len(out) - TOOL_OUTPUT_CHARS)
        out = f"{out[:half]}\n…[{len(out) - TOOL_OUTPUT_CHARS} chars cut]…\n{out[-half:]}"
    return out, saved


_lingua: Any = None


def _compressor():
    """LLMLingua-2 on CPU when `llmlingua` is installed (`pip install -e .[compress]`); None otherwise."""
    global _lingua
    if _lingua is None:
        try:
            from llmlingua import PromptCompressor
            _lingua = PromptCompressor(model_name=LINGUA_MODEL, use_llmlingua2=True, device_map="cpu")
        except Exception:  # not installed, or the model can't load offline
            _lingua = False
    return _lingua or None


async def lingua(text: str, rate: float = 0.5) -> tuple[str, Saved]:
    """Compress long plain text (not JSON/code-like output) to about `rate` of its tokens."""
    if len(text) < LINGUA_MIN_CHARS or text.lstrip()[:1] in "{[":
        return text, {}
    comp = await asyncio.to_thread(_compressor)
    if not comp:
        return text, {}
    try:
        out = (await asyncio.to_thread(comp.compress_prompt, text, rate=rate))["compressed_prompt"]
    except Exception:  # compression is an optimisation: any failure keeps the original text
        return text, {}
    return (out, {"llmlingua": tokens(len(text) - len(out))}) if len(out) < len(text) else (text, {})
