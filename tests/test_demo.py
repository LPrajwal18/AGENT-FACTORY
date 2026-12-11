import runpy
import sys
from pathlib import Path


def test_scripted_demo_passes(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["demo.py"])
    main = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "demo.py"))["main"]
    assert main() == 0
    out = capsys.readouterr().out
    assert "approved; 1 debate round(s)" in out and "cron '0 9 * * 1' (enabled)" in out and "PASS" in out
