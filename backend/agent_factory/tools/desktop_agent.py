"""pyautogui actions. Imported in-process on a Linux/Windows desktop; from WSL, Windows Python runs this file as a
script (stdin {"args": ..., "shot": ...} -> stdout JSON) because WSL has no access to the Windows desktop."""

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
    pyautogui.screenshot(shot)
    x, y = pyautogui.position()
    return {"screen": list(pyautogui.size()), "mouse": [x, y], "screenshot": shot}


if __name__ == "__main__":
    req = json.load(sys.stdin)
    print(json.dumps(act(req["args"], req["shot"])))
