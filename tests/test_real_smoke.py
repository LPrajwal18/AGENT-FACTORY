import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from agent_factory.interfaces import ChatResult, Usage

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "real_smoke.py"
spec = importlib.util.spec_from_file_location("real_smoke", SCRIPT)
real_smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real_smoke)


class Scripted:
    id = "fake"

    async def chat(self, messages, *, model, tools=None, max_tokens=4096, on_text=None):
        sys_prompt = messages[0].content
        if "Manager of an AI agent company" in sys_prompt:
            text = json.dumps({"team": [{"role": "coding", "name": "Rev", "task": "write it"}],
                               "success_criteria": ["has items"], "budget": 50_000})
        elif "eval cases" in sys_prompt:
            text = json.dumps([{"check": "contains", "description": "has items", "args": {"text": ["tests"]}}])
        else:
            text = json.dumps({"approve": True, "issues": [], "score": 9, "reason": "ok"}) + " 1. tests pass"
        return ChatResult(text, usage=Usage(1_000, 100))


def test_skips_without_key(tmp_path):
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                       env={"AGENT_FACTORY_LOCAL_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and r.stdout.startswith("SKIP")


def test_end_to_end_under_hard_cap(tmp_path):
    r = asyncio.run(real_smoke.smoke(Scripted(), "m", cap=200_000, workdir=str(tmp_path)))
    assert r["verdict"] == "PASS" and 0 < r["tokens"] <= 200_000 and r["agents"]
    tiny = asyncio.run(real_smoke.smoke(Scripted(), "m", cap=30_000, workdir=str(tmp_path / "b")))
    assert tiny["tokens"] <= 30_000
