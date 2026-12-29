"""State-aware MPRIS controls for Linux media players."""
from __future__ import annotations

import os
import json
import re
import shutil
import subprocess
import time


_OBJECT = "/org/mpris/MediaPlayer2"
_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
_PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    return env


def _run(args: list[str], timeout: float = 3) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=_env(),
    )


def _players() -> list[str]:
    busctl = shutil.which("busctl")
    if not busctl:
        return []
    result = _run([busctl, "--user", "--no-pager", "list"])
    if result.returncode != 0:
        return []
    players = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if fields and fields[0].startswith("org.mpris.MediaPlayer2."):
            players.append(fields[0])
    return players


def _property(player: str, name: str) -> str | None:
    busctl = shutil.which("busctl")
    if not busctl:
        return None
    result = _run([
        busctl, "--user", "--no-pager", "get-property", player, _OBJECT,
        _PLAYER_IFACE, name,
    ])
    if result.returncode != 0:
        return None
    match = re.search(r'\bs\s+"((?:[^"\\]|\\.)*)"', result.stdout.strip())
    return json.loads(f'"{match.group(1)}"') if match else None


def _track_title(player: str) -> str:
    busctl = shutil.which("busctl")
    if not busctl:
        return ""
    result = _run([
        busctl, "--user", "--no-pager", "get-property", player, _OBJECT,
        _PLAYER_IFACE, "Metadata",
    ])
    if result.returncode != 0:
        return ""
    match = re.search(r'"xesam:title"\s+s\s+"((?:[^"\\]|\\.)*)"', result.stdout)
    return json.loads(f'"{match.group(1)}"') if match else ""


def _call(player: str, method: str) -> tuple[bool, str]:
    busctl = shutil.which("busctl")
    if not busctl:
        return False, "busctl is not installed"
    result = _run([
        busctl, "--user", "call", player, _OBJECT, _PLAYER_IFACE, method,
    ])
    detail = (result.stderr or result.stdout).strip()
    if result.returncode != 0:
        return False, detail or f"busctl exited with code {result.returncode}"
    return True, ""


def _verified_status(player: str, wanted: str) -> bool:
    for _ in range(8):
        if _property(player, "PlaybackStatus") == wanted:
            return True
        time.sleep(0.15)
    return False


def _playerctl_action(action: str) -> str:
    """Use playerctl when busctl is unavailable or the user bus hides names."""
    playerctl = shutil.which("playerctl")
    if not playerctl:
        return "Could not control media: no MPRIS player was found."

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return _run([playerctl, *args])

    status_result = run("status")
    if status_result.returncode != 0:
        return f"Could not control media: {status_result.stderr.strip() or 'playerctl found no active player.'}"
    status = status_result.stdout.strip()

    if action == "pause" and status == "Paused":
        return "Playback is already paused (verified via playerctl)."
    if action == "play" and status == "Playing":
        return "Playback is already playing (verified via playerctl)."
    if action == "toggle":
        action = "pause" if status == "Playing" else "play" if status == "Paused" else ""
        if not action:
            return f"Could not toggle media: playerctl reported unknown state '{status}'."
    if action in ("pause", "play"):
        result = run(action)
        if result.returncode != 0:
            return f"Could not {action} media: {result.stderr.strip() or f'playerctl exited {result.returncode}'}"
        wanted = "Paused" if action == "pause" else "Playing"
        for _ in range(8):
            current = run("status")
            if current.returncode == 0 and current.stdout.strip() == wanted:
                return f"Playback {'paused' if action == 'pause' else 'resumed'} (verified via playerctl)."
            time.sleep(0.15)
        return f"The {action} request was sent, but playerctl did not verify the resulting state."
    if action in ("next", "previous"):
        before = run("metadata", "xesam:title")
        before_title = before.stdout.strip() if before.returncode == 0 else ""
        result = run(action)
        if result.returncode != 0:
            return f"Could not change track: {result.stderr.strip() or f'playerctl exited {result.returncode}'}"
        for _ in range(8):
            after = run("metadata", "xesam:title")
            after_title = after.stdout.strip() if after.returncode == 0 else ""
            if after_title and after_title != before_title:
                return f"Track changed to {after_title} (verified via playerctl)."
            time.sleep(0.15)
        return "Track-change command was accepted, but the new track could not be verified."
    return f"Unsupported media action: {action}."


def media_action(action: str) -> str:
    """Apply and verify pause/play/toggle where an MPRIS player is available."""
    action = action.strip().lower().replace("-", "_")
    players = _players()
    if not players:
        return _playerctl_action(action)

    states = [(player, _property(player, "PlaybackStatus")) for player in players]
    playing = [(player, state) for player, state in states if state == "Playing"]
    paused = [(player, state) for player, state in states if state == "Paused"]

    if action == "pause":
        if not playing:
            if paused:
                return "Playback is already paused (verified via MPRIS)."
            return "Could not pause media: the player state is unavailable; playback was not changed."
        targets = [player for player, _ in playing]
        method, wanted = "Pause", "Paused"
    elif action == "play":
        if playing:
            return "Playback is already playing (verified via MPRIS)."
        if not paused:
            return "Could not start media: no paused MPRIS player is available."
        targets = [paused[0][0]]
        method, wanted = "Play", "Playing"
    elif action == "toggle":
        target = (playing or paused)
        if not target:
            return "Could not toggle media: the player state is unavailable; playback was not changed."
        targets = [target[0][0]]
        method, wanted = ("Pause", "Paused") if target[0][1] == "Playing" else ("Play", "Playing")
    elif action in ("next", "previous"):
        target = playing or paused
        if not target:
            return "Could not change track: no controllable MPRIS player is available."
        player = target[0][0]
        before = _track_title(player)
        ok, detail = _call(player, "Next" if action == "next" else "Previous")
        if not ok:
            return f"Could not change track: {detail}"
        for _ in range(8):
            after = _track_title(player)
            if after and after != before:
                return f"Track changed to {after} (verified via MPRIS)."
            time.sleep(0.15)
        return "Track-change command was accepted, but the new track could not be verified."
    else:
        return f"Unsupported media action: {action}."

    failures = []
    verified = []
    for player in targets:
        ok, detail = _call(player, method)
        if ok and _verified_status(player, wanted):
            verified.append(player)
        else:
            failures.append(detail or f"{player} did not report {wanted}")

    if verified and not failures:
        count = len(verified)
        subject = "media session" if count == 1 else f"{count} media sessions"
        return f"Playback {'paused' if wanted == 'Paused' else 'resumed'} on the {subject} (verified via MPRIS)."
    if verified:
        return f"Verified {wanted.lower()} on {len(verified)} session(s); another session could not be verified: {failures[0]}"
    return f"The {method.lower()} request was not verified: {failures[0] if failures else 'no status returned'}"
