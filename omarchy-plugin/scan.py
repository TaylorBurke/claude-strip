#!/usr/bin/env python3
"""Join Claude Code session state files with Hyprland windows.

Reads $XDG_RUNTIME_DIR/claude-strip/<pid>.json (written by the session-strip
Claude Code mod), finds the Hyprland window whose process is an ancestor of
that pid, and prints a JSON array of sessions placed relative to their monitor.
Stale files (dead pid, or session ended) are deleted.
"""
import glob
import json
import os
import re
import shutil
import subprocess

# Session state lives only under XDG_RUNTIME_DIR, which is private to the user. There is no
# fallback to /tmp: another account could read what a session wrote there, or plant state
# files for this one to read. Without a runtime dir there is no state, and no strips.
RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", "")
RUNTIME_DIR = RUNTIME_DIR if os.path.isabs(RUNTIME_DIR) else None   # unset, empty or relative: none
STATE_DIR = os.path.join(RUNTIME_DIR, "claude-strip") if RUNTIME_DIR else None
CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
# roundhouse (optional): a window with a live map of a session. It lists the windows it shows here.
def roundhouse_dir():
    if os.environ.get("LOT_MAP_DIR"):
        return os.environ["LOT_MAP_DIR"]
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    return os.path.join(runtime, "lot-map") if os.path.isabs(runtime) else None

# Where each terminal keeps its font size, and the size it uses when unset.
TERMINAL_CONFIGS = {
    "foot": ("foot/foot.ini", 10.0),
    "alacritty": ("alacritty/alacritty.toml", 11.25),
    "kitty": ("kitty/kitty.conf", 11.0),
    "ghostty": ("ghostty/config", 12.0),
}
DEFAULT_FONT_PT = 10.0


def ws_key(ws):
    """A workspace's identity in Hyprland's JSON, or None if it has none.

    Keyed by name: Hyprland 0.57 dropped `id` from special workspaces, and a
    monitor with no special workspace shown reports an empty name.
    """
    return (ws or {}).get("name") or None


def hypr(what):
    return json.loads(subprocess.check_output(["hyprctl", what, "-j"], timeout=3))


def parent_of(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def parse_font_pt(terminal, text):
    """The font size in points a terminal's config sets, or None when it sets none."""
    number = r"([0-9]+(?:\.[0-9]+)?)"
    if terminal == "foot":
        match = re.search(r"^\s*font\s*=.*?:size=" + number, text, re.M)
    elif terminal == "alacritty":
        section, match = None, None
        for line in text.splitlines():
            head = re.match(r"^\s*\[([^\]]+)\]", line)
            if head:
                section = head.group(1).strip()
                continue
            if section in ("font", "font.normal"):
                match = re.match(r"^\s*size\s*=\s*" + number, line)
                if match and section == "font":
                    break
    elif terminal == "kitty":
        match = re.search(r"^\s*font_size\s+" + number, text, re.M)
    elif terminal == "ghostty":
        match = re.search(r"^\s*font-size\s*=\s*" + number, text, re.M)
    else:
        match = None
    return float(match.group(1)) if match else None


def terminal_font_pt(pid):
    """The font size of the terminal that owns this window's process."""
    try:
        terminal = os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower()
    except OSError:
        return DEFAULT_FONT_PT
    entry = TERMINAL_CONFIGS.get(terminal)
    if entry is None:
        return DEFAULT_FONT_PT
    path, default = entry
    try:
        with open(os.path.join(CONFIG_HOME, path)) as f:
            return parse_font_pt(terminal, f.read()) or default
    except OSError:
        return default


def roundhouse_sid(session_id):
    """The 8-character session id roundhouse uses, or "" when the mod gave none (or an odd one).

    It ends up in a command line, so only letters, digits, - and _ are accepted, and it cannot start
    with "-" (it would be read as an option)."""
    if isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{7,63}", session_id):
        return session_id[:8]
    return ""


def roundhouse_shown():
    """The session ids that have a roundhouse window right now (empty if roundhouse is not running)."""
    directory = roundhouse_dir()
    if not directory:
        return set()
    try:
        with open(os.path.join(directory, "windows.json"), encoding="utf-8") as f:
            entries = json.load(f)["shown"]
        return {e["sid"] for e in entries if isinstance(e, dict) and isinstance(e.get("sid"), str)}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def map_state(installed, sid, shown):
    """(mapAvailable, mapShown) for one session. The all-sessions window ("*") is a different
    window from the session's own, so it does not light the icon (a click would open one, not hide it)."""
    available = bool(installed and sid)
    return available, bool(available and sid in shown)


def window_for(pid, clients_by_pid):
    seen = 0
    while pid > 1 and seen < 64:
        if pid in clients_by_pid:
            return clients_by_pid[pid]
        pid = parent_of(pid)
        seen += 1
    return None


def recover_drags():
    """Re-tile windows left floating by a strip drag whose follow.py died (see follow.py)."""
    if not STATE_DIR:
        return
    for path in glob.glob(os.path.join(STATE_DIR, "drag-*.pending")):
        try:
            with open(path) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            pid = 0
        if pid and os.path.exists(f"/proc/{pid}"):
            continue
        address = os.path.basename(path)[len("drag-"):-len(".pending")]
        if re.fullmatch(r"0x[0-9a-f]+", address):
            call = f'hl.dsp.window.float({{ action = "disable", window = "address:{address}" }})'
            subprocess.run(["hyprctl", "dispatch", call], check=False, timeout=3, stdout=subprocess.DEVNULL)
        try:
            os.unlink(path)
        except OSError:
            pass


def floaters_above(win, clients):
    """Rects [x, y, w, h, address] (global) of floating windows drawn over `win`.

    The strip is a layer-shell surface, so it paints above every window; the QML hides
    the strip while one of these covers it. Floating windows stack above tiled ones, and
    among floating windows the more recently focused is on top (lower focusHistoryID).
    """
    rects = []
    if ws_key(win.get("workspace")) is None:
        return rects
    for c in clients:
        if c["address"] == win["address"] or not c.get("floating"):
            continue
        if not c.get("mapped") or c.get("hidden"):
            continue
        if ws_key(c.get("workspace")) != ws_key(win.get("workspace")):
            continue
        if win.get("floating") and c.get("focusHistoryID", 0) > win.get("focusHistoryID", 0):
            continue
        rects.append([c["at"][0], c["at"][1], c["size"][0], c["size"][1], c["address"]])
    return rects


def main():
    recover_drags()
    files = glob.glob(os.path.join(STATE_DIR, "*.json")) if STATE_DIR else []
    if not files:
        print("[]")
        return

    clients = hypr("clients")
    monitors = {m["id"]: m for m in hypr("monitors")}
    visible = set()
    for m in monitors.values():
        for ws in (m.get("activeWorkspace"), m.get("specialWorkspace")):
            if ws_key(ws):
                visible.add(ws_key(ws))
    clients_by_pid = {c["pid"]: c for c in clients if c.get("mapped") and not c.get("hidden")}

    map_installed = shutil.which("roundhouse") is not None
    map_shown = roundhouse_shown() if map_installed else set()

    out = []
    for path in files:
        try:
            with open(path) as f:
                s = json.load(f)
            pid = int(s["pid"])
        except (OSError, ValueError, KeyError):
            continue
        if not os.path.exists(f"/proc/{pid}") or s.get("phase") == "ended":
            try:
                os.unlink(path)
            except OSError:
                pass
            continue
        win = window_for(pid, clients_by_pid)
        mon = monitors.get(win["monitor"]) if win else None
        if not win or not mon or ws_key(win.get("workspace")) not in visible:
            continue
        sid = roundhouse_sid(s.get("sessionId"))
        available, lit = map_state(map_installed, sid, map_shown)
        s.update(
            sid=sid,
            mapAvailable=available,
            mapShown=lit,
            address=win["address"],
            monitor=mon["name"],
            x=win["at"][0] - mon["x"],
            y=win["at"][1] - mon["y"],
            mx=mon["x"],
            my=mon["y"],
            w=win["size"][0],
            h=win["size"][1],
            fontPt=terminal_font_pt(win["pid"]),
            floaters=floaters_above(win, clients),
        )
        out.append(s)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
