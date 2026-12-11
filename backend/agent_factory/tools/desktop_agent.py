"""pyautogui actions. Imported in-process on a Linux/Windows desktop. From WSL, Windows Python runs this file as a
daemon (`--serve`: one JSON request per stdin line, one JSON reply per stdout line) because WSL has no access to the
Windows desktop; it stays up so pyautogui is imported once. Without `--serve` it answers a single request."""

import json
import sys


def act(args: dict, shot: str) -> dict:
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
    pyautogui.screenshot().save(shot, compress_level=1)  # fast PNG: full-res screens are large
    x, y = pyautogui.position()
    return {"screen": list(pyautogui.size()), "mouse": [x, y], "screenshot": shot}


def serve() -> None:
    import pyautogui
    pyautogui.PAUSE = 0.05
    for line in sys.stdin:
        req = json.loads(line)
        try:
            out = act(req["args"], req["shot"])
        except Exception as e:  # keep serving; the caller turns this into a tool error
            out = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve()
    else:
        req = json.load(sys.stdin)
        print(json.dumps(act(req["args"], req["shot"])))
