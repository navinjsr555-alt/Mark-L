"""Minimal PyAutoGUI-compatible input backend for Wayland via ydotool."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

_SOCKET = Path(f"/run/user/{os.getuid()}/jarvis-ydotool.sock")
_KEYS = {
    "ctrl": 29, "shift": 42, "alt": 56, "win": 125, "super": 125,
    "enter": 28, "return": 28, "tab": 15, "esc": 1, "escape": 1,
    "space": 57, "backspace": 14, "delete": 111, "up": 103,
    "down": 108, "left": 105, "right": 106, "home": 102, "end": 107,
    "pageup": 104, "pagedown": 109, "f1": 59, "f2": 60, "f3": 61,
    "f4": 62, "f5": 63, "f11": 87, "volumemute": 113,
    "volumeup": 115, "volumedown": 114, "printscreen": 99,
    "playpause": 164, "media_play_pause": 164,
}
for index, char in enumerate("abcdefghijklmnopqrstuvwxyz", start=30):
    # Linux keycodes place a through z in a non-contiguous layout.
    pass
_KEYS.update({
    "a": 30, "b": 48, "c": 46, "d": 32, "e": 18, "f": 33, "g": 34,
    "h": 35, "i": 23, "j": 36, "k": 37, "l": 38, "m": 50, "n": 49,
    "o": 24, "p": 25, "q": 16, "r": 19, "s": 31, "t": 20, "u": 22,
    "v": 47, "w": 17, "x": 45, "y": 21, "z": 44,
})

class _Ydotool:
    PAUSE = 0.05
    FAILSAFE = True

    @staticmethod
    def available() -> bool:
        return _SOCKET.is_socket() and os.access(_SOCKET, os.R_OK | os.W_OK)

    @staticmethod
    def _run(*args: str) -> None:
        if not _Ydotool.available():
            raise RuntimeError("Jarvis input service is not running.")
        env = os.environ | {"YDOTOOL_SOCKET": str(_SOCKET)}
        subprocess.run(["ydotool", *args], check=True, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=5)

    def write(self, text: str, interval: float = 0.03) -> None:
        self._run("type", "-d", str(max(1, int(interval * 1000))), str(text))

    typewrite = write

    def press(self, key: str) -> None:
        code = _KEYS.get(key.lower())
        if code is None:
            raise ValueError(f"Unsupported key: {key}")
        self._run("key", f"{code}:1", f"{code}:0")

    def hotkey(self, *keys: str) -> None:
        codes = [_KEYS.get(key.lower()) for key in keys]
        if any(code is None for code in codes):
            raise ValueError(f"Unsupported hotkey: {keys}")
        down = [f"{code}:1" for code in codes]
        up = [f"{code}:0" for code in reversed(codes)]
        self._run("key", *down, *up)

    def click(self, x=None, y=None, button="left", clicks=1) -> None:
        if x is not None and y is not None:
            self.moveTo(x, y)
        button_code = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}[button]
        self._run("click", "-r", str(clicks), button_code)

    def moveTo(self, x: int, y: int, duration: float = 0) -> None:
        self._run("mousemove", "-a", "--", str(x), str(y))

    def dragTo(self, x: int, y: int, duration: float = 0, button="left") -> None:
        self.moveTo(x, y, duration)

    def scroll(self, clicks: int) -> None:
        self._run("mousemove", "-w", "--", "0", str(clicks))

    def hscroll(self, clicks: int) -> None:
        self._run("mousemove", "-w", "--", str(clicks), "0")

ydotool = _Ydotool()
