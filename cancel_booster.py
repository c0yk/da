import collections
import gc
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

import pygame
import vgamepad as vg

# ---------------------------------------------------------------------------
# Paths / defaults
# ---------------------------------------------------------------------------

def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


SETTINGS_FILE = os.path.join(app_dir(), "settings.json")
PROFILES_FILE = os.path.join(app_dir(), "profiles.json")

# ---------------------------------------------------------------------------
# Stick processing (deadzone shape, curve, anti-deadzone, magnet, sensitivity)
# ---------------------------------------------------------------------------

SHAPES = ["Circle", "Cross", "Square", "Hybrid", "Star"]
MAGNET_SPOKES = {"Hybrid": 4, "Star": 8}      # shapes with snap arms, and how many
MAGNET_WIDTH = {4: 18.0, 8: 14.0}             # half-angle of each snap arm, degrees
SHAPE_INFO = {
    "Circle": "Circle: a round deadzone, the same in every direction. Output stays inside a circle.",
    "Cross": "Cross: plus-shaped arms along up, down, left and right. Inside an arm only the direction you push is sent, so straight lines stay straight. Wider deadzone = chunkier cross.",
    "Square": "Square: a square deadzone and a square output, so diagonals reach full X and full Y at the same time.",
    "Hybrid": "Hybrid: a round deadzone plus 4 snap arms that pull the stick onto up, down, left and right.",
    "Star": "Star: a round deadzone plus 8 snap arms that pull the stick onto the 4 straight and 4 diagonal lines.",
}
DEFAULT_STICK = {"shape": "Circle", "inner": 10.0, "outer": 95.0, "anti": 0.0,
                 "linear": 0.0, "magnet": 100.0, "sens": 1.0}
STICK_LIMITS = {"inner": (0.0, 70.0), "outer": (20.0, 100.0), "anti": (0.0, 0.6),
                "linear": (-10.0, 10.0), "magnet": (0.0, 100.0), "sens": (0.5, 3.0)}


def clean_stick(d):
    """A complete, in-range stick settings dict from whatever was saved."""
    out = dict(DEFAULT_STICK)
    if isinstance(d, dict):
        for k in DEFAULT_STICK:
            if k in d:
                out[k] = d[k]
    if out["shape"] not in SHAPES:
        out["shape"] = DEFAULT_STICK["shape"]
    for k, (lo, hi) in STICK_LIMITS.items():
        try:
            out[k] = max(lo, min(hi, float(out[k])))
        except (TypeError, ValueError):
            out[k] = DEFAULT_STICK[k]
    out["outer"] = max(out["outer"], out["inner"] + 10.0)
    return out


DEFAULTS = {
    "stick_directions": ["Bottom left", "Down", "Bottom right"],
    "stick_threshold": 0.50,
    "flick_speed": 0.0,
    "flick_accel": 0.0,
    "motion_window_ms": 20.0,
    "motion_mode": "Off",
    "motion_speed": 6.0,
    "slow_interval_ms": 60.0,
    "spam_interval_ms": 15.0,
    "press_duration_ms": 5.0,
    "toggle_button": "Triangle",
    "activation_mode": "Toggle",
    "jump_button": "Cross",
    "start_with_mode_on": False,
    "ui_hue": 215,
    "hidhide_cli_path": "",
    "sound_enabled": True,
    "sound_volume": 40,
    "hotkey": "Off",
    "hotkey_action": "Start / Stop engine",
    "tray_icon": False,
    "profile_button": "Off",
    "active_profile": "",
    "cal_margin_pct": 60.0,
    "anim_preset": "Professional",
    "anim_speed": 1.0,
    "anim_ease": "Ease out",
    "fx_hover": True,
    "fx_tabs": True,
    "fx_toggle": True,
    "fx_intro": True,
    "fx_pulse": True,
    "fx_shimmer": False,
    "fx_glow": False,
    "fx_log": True,
    "sp_enabled": False,
    "sp_apply_left": True,
    "sp_apply_right": True,
    "sp_link": True,
    "sp_left": dict(DEFAULT_STICK),
    "sp_right": dict(DEFAULT_STICK),
    "ui_fps": 60,
}

# ---------------------------------------------------------------------------
# Labels shown in the UI (rename these freely)
# ---------------------------------------------------------------------------

LABELS = {
    "stick_directions": "Stick directions",
    "stick_threshold": "Stick sensitivity",
    "flick_speed": "Flick speed (0 = off)",
    "flick_accel": "Flick acceleration (0 = off)",
    "motion_window_ms": "Motion window (ms)",
    "motion_mode": "Motion response",
    "motion_speed": "Motion speed (stick/s)",
    "slow_interval_ms": "Slow spam interval (ms)",
    "spam_interval_ms": "Spam interval (ms)",
    "press_duration_ms": "Press duration (ms)",
    "toggle_button": "Toggle button",
    "activation_mode": "Activation mode",
    "jump_button": "Spam button",
    "start_with_mode_on": "Start with mode ON",
    "sound_enabled": "Sound cue on mode change",
    "sound_volume": "Sound volume (%)",
    "hotkey": "Global hotkey",
    "hotkey_action": "Hotkey action",
    "tray_icon": "Tray icon (minimise to tray)",
    "profile_button": "Switch profile with button",
    "cal_margin_pct": "Calibration margin (%)",
    "anim_preset": "Preset",
    "anim_speed": "Animation speed (x)",
    "anim_ease": "Easing",
    "fx_hover": "Hover highlight (colour fades)",
    "fx_tabs": "Tab slide and sliding underline",
    "fx_toggle": "Switch, checkbox and progress motion",
    "fx_intro": "Fade-in when the app opens",
    "fx_pulse": "Status dot pulse",
    "fx_shimmer": "Header light sweep",
    "fx_glow": "Graph line glow",
    "fx_log": "New log line highlight",
    "sp_enabled": "Stick processing on",
    "sp_apply_left": "Left stick",
    "sp_apply_right": "Right stick",
    "sp_link": "Right follows left",
    "ui_fps": "Live view refresh (fps)",
}

# Compass layout for the checkboxes (None = centre / empty cell)
DIRECTION_GRID = [
    ["Top left", "Up", "Top right"],
    ["Left", None, "Right"],
    ["Bottom left", "Down", "Bottom right"],
]
ALL_DIRECTIONS = [d for row in DIRECTION_GRID for d in row if d]

# 45-degree sectors. Angle 0 = right, 90 = down (screen coordinates)
SECTOR_NAMES = {
    0: "Right", 1: "Bottom right", 2: "Down", 3: "Bottom left",
    4: "Left", -4: "Left", -3: "Top left", -2: "Up", -1: "Top right",
}
ACTIVATION_MODES = ["Toggle", "Hold"]
MOTION_MODES = ["Off", "Scale spam rate with speed", "Only spam while moving"]
FLICK_MEMORY = 0.12    # s: a flick counts if it happened this recently before entering a zone
GRAPH_SECONDS = 3.0    # width of the live graphs
JUMP_BUTTONS = ["Cross", "Circle", "Square", "Triangle"]
HOTKEYS = ["Off", "F8", "F9", "F10", "F11", "F12", "Ctrl+F8", "Ctrl+F9",
           "Ctrl+Alt+F8", "Ctrl+Alt+B", "Ctrl+Alt+S"]
HOTKEY_ACTIONS = ["Start / Stop engine", "Toggle mode ON/OFF"]
CAL_FLICKS = 5        # flicks the calibration wizard asks for
SOUND_RATE = 22050
# Settings that belong to a profile (everything on Settings + Motion tabs)
PROFILE_KEYS = ["stick_directions", "stick_threshold", "flick_speed", "flick_accel",
                "motion_window_ms", "motion_mode", "motion_speed", "slow_interval_ms",
                "spam_interval_ms", "press_duration_ms", "toggle_button",
                "activation_mode", "jump_button", "start_with_mode_on"]

STICK_KEYS = ["sp_enabled", "sp_apply_left", "sp_apply_right", "sp_link", "sp_left", "sp_right"]
PROFILE_SAVE_KEYS = PROFILE_KEYS + STICK_KEYS     # what a saved profile contains

# Physical button index (pygame) by name
PHYSICAL_BUTTONS = {
    "Cross": 0, "Circle": 1, "Square": 2, "Triangle": 3,
    "Share": 4, "PS": 5, "Options": 6, "L3": 7, "R3": 8,
    "L1": 9, "R1": 10, "Touchpad": 15,
}

PROFILE_BUTTONS = ["Off"] + list(PHYSICAL_BUTTONS.keys())

# ---------------------------------------------------------------------------
# Animation presets (Animations tab). Speed: higher = faster.
# ---------------------------------------------------------------------------

EASE_NAMES = ["Ease out", "Ease in-out", "Linear", "Overshoot"]
FX_KEYS = ["fx_hover", "fx_tabs", "fx_toggle", "fx_intro",
           "fx_pulse", "fx_shimmer", "fx_glow", "fx_log"]
ANIM_KEYS = ["anim_speed", "anim_ease"] + FX_KEYS

def _preset(speed, ease, **fx):
    d = {"anim_speed": speed, "anim_ease": ease}
    for k in FX_KEYS:
        d[k] = bool(fx.get(k[3:], False))
    return d

ANIM_PRESETS = {
    "Professional": _preset(1.0, "Ease out", hover=1, tabs=1, toggle=1, intro=1, pulse=1, log=1),
    "Smooth":       _preset(0.7, "Ease in-out", hover=1, tabs=1, toggle=1, intro=1, pulse=1, glow=1, log=1),
    "Snappy":       _preset(2.0, "Ease out", hover=1, tabs=1, toggle=1, pulse=1),
    "Showcase":     _preset(0.8, "Overshoot", hover=1, tabs=1, toggle=1, intro=1, pulse=1,
                            shimmer=1, glow=1, log=1),
    "Minimal":      _preset(2.0, "Linear", hover=1),
    "Off":          _preset(1.0, "Linear"),
}
ANIM_INFO = {
    "Professional": "Quick, subtle colour fades, a small slide when you change tab and a "
                    "soft fade-in on open. The default.",
    "Smooth":       "Slower, softer motion with a glow on the graph lines.",
    "Snappy":       "Very fast, tight transitions. No intro, no log highlight.",
    "Showcase":     "Everything on, with a springy overshoot and a light sweep across "
                    "the header. Fun, not subtle.",
    "Minimal":      "Only the hover colour fade. Nothing moves.",
    "Off":          "No animation at all. Everything changes instantly.",
    "Custom":       "Your own mix of the effects below.",
}

BRAND = "KON / ALTZ"
APP_NAME = "Cancel Booster"
APP_ID = "KonAltz.CancelBooster"
ASSET_DIR = os.path.join(app_dir(), "assets")


def asset(*parts):
    """Path of a file in the assets folder next to the exe, or None."""
    p = os.path.join(ASSET_DIR, *parts)
    return p if os.path.isfile(p) else None


VIRTUAL_JUMP = {
    "Cross": vg.DS4_BUTTONS.DS4_BUTTON_CROSS,
    "Circle": vg.DS4_BUTTONS.DS4_BUTTON_CIRCLE,
    "Square": vg.DS4_BUTTONS.DS4_BUTTON_SQUARE,
    "Triangle": vg.DS4_BUTTONS.DS4_BUTTON_TRIANGLE,
}

PASS_THROUGH_MAP = {
    0: vg.DS4_BUTTONS.DS4_BUTTON_CROSS,
    1: vg.DS4_BUTTONS.DS4_BUTTON_CIRCLE,
    2: vg.DS4_BUTTONS.DS4_BUTTON_SQUARE,
    3: vg.DS4_BUTTONS.DS4_BUTTON_TRIANGLE,
    4: vg.DS4_BUTTONS.DS4_BUTTON_SHARE,
    6: vg.DS4_BUTTONS.DS4_BUTTON_OPTIONS,
    7: vg.DS4_BUTTONS.DS4_BUTTON_THUMB_LEFT,
    8: vg.DS4_BUTTONS.DS4_BUTTON_THUMB_RIGHT,
    9: vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_LEFT,
    10: vg.DS4_BUTTONS.DS4_BUTTON_SHOULDER_RIGHT,
}


def load_settings():
    cfg = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        for k in DEFAULTS:
            if k in saved:
                cfg[k] = saved[k]
    except Exception:
        pass
    dirs = cfg.get("stick_directions")
    if not isinstance(dirs, list):
        dirs = list(DEFAULTS["stick_directions"])
    cfg["stick_directions"] = [d for d in dirs if d in ALL_DIRECTIONS]
    cfg["sp_left"] = clean_stick(cfg.get("sp_left"))
    cfg["sp_right"] = clean_stick(cfg.get("sp_right"))
    return cfg


def save_settings(cfg):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        return True
    except Exception:
        return False


def load_profiles():
    try:
        with open(PROFILES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        return {}


def save_profiles(profiles):
    try:
        with open(PROFILES_FILE, "w", encoding="utf-8") as f:
            json.dump(profiles, f, indent=2)
        return True
    except Exception:
        return False


def parse_hotkey(text):
    """'Ctrl+Alt+F8' -> (modifier flags, virtual-key code), or None for Off."""
    if not text or text == "Off":
        return None
    mods, key = 0, None
    for part in text.split("+"):
        part = part.strip()
        low = part.lower()
        if low == "ctrl":
            mods |= 2
        elif low == "alt":
            mods |= 1
        elif low == "shift":
            mods |= 4
        elif low == "win":
            mods |= 8
        else:
            key = part
    if not key:
        return None
    if len(key) >= 2 and key[0] in "Ff" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return mods, 0x70 + int(key[1:]) - 1
    if len(key) == 1 and key.isalnum():
        return mods, ord(key.upper())
    return None


def build_huss(dur=0.18, rate=SOUND_RATE, pitch=110, breaths=3, gap=0.06):
    """Fallback if the recorded WAVs are missing: soft low-pitched triple grunt.
    Peak amplitude capped at 0.35 of full scale."""
    buf = bytearray()
    total = int(rate * (dur * breaths + gap * (breaths - 1)))
    breath_samples = int(rate * dur)
    gap_samples = int(rate * gap)
    for b in range(breaths):
        for i in range(breath_samples):
            t = i / rate
            env = math.exp(-t * 12.0)
            f = pitch * (1.0 - 0.15 * t / dur)
            noise = (hash((i, b)) & 0xFFFF) / 32768.0 * 2.0 - 1.0
            v = 0.6 * math.sin(2 * math.pi * f * t) \
                + 0.25 * math.sin(2 * math.pi * 2 * f * t) \
                + 0.15 * noise
            v *= env * 0.35
            buf += int(32767 * v).to_bytes(2, "little", signed=True)
        buf += bytes(2 * gap_samples)
    return bytes(buf[:total])


def build_tone(freqs, dur=0.09, rate=SOUND_RATE):
    """Soft sine beeps (16-bit mono). Smooth fade in/out so there are no clicks,
    and the peak is only half of full scale."""
    buf = bytearray()
    n = int(rate * dur)
    fade_in, fade_out = int(0.010 * rate), int(0.035 * rate)
    for f in freqs:
        for i in range(n):
            env = min(1.0, i / fade_in, (n - i) / fade_out)
            env = math.sin(env * math.pi / 2) ** 2
            v = int(32767 * 0.5 * env * math.sin(2 * math.pi * f * i / rate))
            buf += v.to_bytes(2, "little", signed=True)
    return bytes(buf)


# ---------------------------------------------------------------------------
# HidHide helpers (talks to HidHideCLI.exe)
# ---------------------------------------------------------------------------

def find_hidhide_cli(custom=""):
    cands = []
    if custom:
        cands.append(custom)
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(env)
        if base:
            d = os.path.join(base, "Nefarius Software Solutions", "HidHide")
            cands.append(os.path.join(d, "HidHideCLI.exe"))
            cands.append(os.path.join(d, "x64", "HidHideCLI.exe"))
    w = shutil.which("HidHideCLI")
    if w:
        cands.append(w)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def run_cli(cli, *args):
    """Run HidHideCLI with the given arguments. Returns (returncode, stdout, stderr)."""
    p = subprocess.run(
        [cli, *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode, p.stdout, p.stderr


def parse_gaming_devices(text):
    start = text.find("[")
    if start < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        return []
    out = []
    for cont in data if isinstance(data, list) else []:
        for d in cont.get("devices", []):
            path = d.get("deviceInstancePath")
            if not path or d.get("present") is False:
                continue
            out.append({
                "name": cont.get("friendlyName") or d.get("description") or "Unknown device",
                "path": path,
                "xusb": d.get("xusbDeviceInstancePath") or "",
                "base": d.get("baseContainerDeviceInstancePath") or "",
            })
    return out


def parse_hidden_and_cloak(text):
    hidden, cloak = set(), None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("--dev-hide"):
            hidden.add(line[len("--dev-hide"):].strip().strip('"').lower())
        elif line == "--cloak-on":
            cloak = True
        elif line == "--cloak-off":
            cloak = False
    return hidden, cloak


# ---------------------------------------------------------------------------
# Colour helpers for the hue theme
# ---------------------------------------------------------------------------

def _hue2rgb(p, q, t):
    t %= 1.0
    if t < 1 / 6:
        return p + (q - p) * 6 * t
    if t < 1 / 2:
        return q
    if t < 2 / 3:
        return p + (q - p) * (2 / 3 - t) * 6
    return p


def hsl(h, s, l):
    h = (h % 360) / 360.0
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q
    r, g, b = _hue2rgb(p, q, h + 1 / 3), _hue2rgb(p, q, h), _hue2rgb(p, q, h - 1 / 3)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def _rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def mix(a, b, t):
    """Blend colour a towards colour b by t (0..1)."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t),
                              round(ba + (bb - ba) * t))


def stick_ramp(v, inner, outer):
    """Distance (0..1) -> 0..1 across the output ramp. 0 inside the deadzone."""
    if v <= inner:
        return 0.0
    if v >= outer:
        return 1.0
    return (v - inner) / (outer - inner)


def stick_response(m, p):
    """Ramp value (0..1) -> output (0..1): linearity curve, then anti-deadzone."""
    if m <= 0.0:
        return 0.0
    f = 1.0 if m >= 1.0 else m ** (2.0 ** (-p["linear"] / 5.0))
    a = p["anti"]
    return a + (1.0 - a) * f


def _magnet(ox, oy, spokes, k):
    """Snap arms: pull the stick direction onto the nearest of `spokes` lines
    (every 360/spokes degrees). Inside an arm (half-angle W) an angle error d becomes
    d * (1 - k * (1 - (d/W)^2)^2): flat right on the spoke (full pull) and joining
    the free zone smoothly at the arm's edge, so there is no jump."""
    mag = math.hypot(ox, oy)
    if mag < 1e-9 or k <= 0.0:
        return ox, oy
    step = 360.0 / spokes
    width = MAGNET_WIDTH[spokes]
    theta = math.degrees(math.atan2(oy, ox))
    near = round(theta / step) * step
    d = theta - near
    if abs(d) >= width or abs(d) < 1e-9:
        return ox, oy
    u = d / width
    g = d * (1.0 - k * (1.0 - u * u) ** 2)
    t = math.radians(near + g)
    nx, ny = mag * math.cos(t), mag * math.sin(t)
    # right on a spoke one axis is exactly zero: don't leave a 1e-17 sliver
    return (0.0 if abs(nx) < 1e-12 else nx), (0.0 if abs(ny) < 1e-12 else ny)


def stick_m(x, y, p):
    """The 0..1 ramp position a stick point has under the chosen shape (curve marker)."""
    inner = p["inner"] / 100.0
    outer = max(p["outer"] / 100.0, inner + 0.05)
    shape = p["shape"]
    if shape == "Cross":
        return stick_ramp(max(abs(x), abs(y)), inner, outer)
    r = math.hypot(x, y)
    if shape == "Square" and r > 1e-12:
        b = inner / max(abs(x) / r, abs(y) / r)       # square edge along this direction
        return stick_ramp(r, b, max(outer, b + 0.02))
    return stick_ramp(r, inner, outer)


def process_stick(x, y, p):
    """Raw stick (x, y) in -1..1 -> processed stick, using the settings dict p.

    Circle  round deadzone, round output.
    Cross   plus-shaped arms: each axis has its own deadzone, so near an axis the other
            axis is cut to zero (straight lines stay straight).
    Square  square deadzone and square output: diagonals reach full X and full Y.
    Hybrid  round deadzone + 4 snap arms onto up / down / left / right.
    Star    round deadzone + 8 snap arms onto the 4 straight and 4 diagonal lines.
    """
    shape = p["shape"]
    inner = p["inner"] / 100.0
    outer = max(p["outer"] / 100.0, inner + 0.05)
    r = math.hypot(x, y)
    if shape == "Cross":
        ox = math.copysign(stick_response(stick_ramp(abs(x), inner, outer), p), x)
        oy = math.copysign(stick_response(stick_ramp(abs(y), inner, outer), p), y)
    elif shape == "Square":
        if r <= 1e-12:
            ox = oy = 0.0
        else:
            ux, uy = x / r, y / r
            cheb = max(abs(ux), abs(uy))               # 1 on the axes, 0.707 on the diagonals
            edge = inner / cheb                        # the square's edge along this direction
            out = stick_response(stick_ramp(r, edge, max(outer, edge + 0.02)), p)
            ox, oy = ux * out / cheb, uy * out / cheb  # square output: Chebyshev norm == out
    else:                                              # Circle, Hybrid, Star
        out = stick_response(stick_ramp(r, inner, outer), p)
        if out <= 0.0 or r <= 0.0:
            ox = oy = 0.0
        else:
            ox, oy = x / r * out, y / r * out
        spokes = MAGNET_SPOKES.get(shape)
        if spokes:
            ox, oy = _magnet(ox, oy, spokes, p["magnet"] / 100.0)
    s = p["sens"]
    if s != 1.0:
        ox, oy = ox * s, oy * s
        peak = max(abs(ox), abs(oy))
        if peak > 1.0:                                 # keep the direction, cap at full tilt
            ox, oy = ox / peak, oy / peak
    return max(-1.0, min(1.0, ox)), max(-1.0, min(1.0, oy))


STICK_PRESETS = {
    "Pass-through (no change)":    dict(shape="Circle", inner=0, outer=100, anti=0, linear=0, magnet=0, sens=1),
    "Rocket League standard":      dict(shape="Circle", inner=10, outer=95, anti=0, linear=0, magnet=0, sens=1),
    "Drift fix (small deadzone)":  dict(shape="Circle", inner=6, outer=98, anti=0, linear=0, magnet=0, sens=1),
    "Precise (relaxed curve)":     dict(shape="Circle", inner=8, outer=95, anti=0, linear=-4, magnet=0, sens=1),
    "Snappy (aggressive curve)":   dict(shape="Circle", inner=8, outer=92, anti=0.05, linear=4, magnet=0, sens=1),
    "Straight lines (cross)":      dict(shape="Cross", inner=12, outer=95, anti=0, linear=0, magnet=0, sens=1),
    "Full diagonals (square)":     dict(shape="Square", inner=8, outer=95, anti=0, linear=0, magnet=0, sens=1),
    "Soft axis snap (hybrid)":     dict(shape="Hybrid", inner=10, outer=95, anti=0, linear=0, magnet=70, sens=1),
    "Freestyle (star snap)":       dict(shape="Star", inner=8, outer=95, anti=0, linear=2, magnet=100, sens=1),
}

# ---------------------------------------------------------------------------
# Stick motion: speed and acceleration, measured live
# ---------------------------------------------------------------------------

class MotionTracker:
    """Speed = how fast the stick moves (stick widths per second; centre to
    edge = 1). Acceleration = how fast that speed is changing (stick/s^2).
    Both come from two back-to-back time windows, so one noisy sample
    can't spike them. `radial` is the part of the speed that points away
    from the centre (positive = pushing out, negative = springing back)."""

    def __init__(self):
        self.h = collections.deque()
        self.radial = 0.0

    def reset(self):
        self.h.clear()
        self.radial = 0.0

    def _at(self, t):
        best = self.h[0]
        for sample in self.h:
            if sample[0] <= t:
                best = sample
            else:
                break
        return best

    def update(self, t, x, y, window):
        h = self.h
        h.append((t, x, y))
        while len(h) > 1 and h[1][0] <= t - 2 * window:
            h.popleft()
        t1, x1, y1 = self._at(t - window)
        t2, x2, y2 = self._at(t - 2 * window)
        d_new, d_old = t - t1, t1 - t2
        if d_new < 0.004 or d_old < 0.004:
            self.radial = 0.0
            return 0.0, 0.0  # not enough history yet
        v_new = math.hypot(x - x1, y - y1) / d_new
        v_old = math.hypot(x1 - x2, y1 - y2) / d_old
        self.radial = (math.hypot(x, y) - math.hypot(x1, y1)) / d_new
        return v_new, (v_new - v_old) / (0.5 * (d_new + d_old))


# ---------------------------------------------------------------------------
# Global hotkey + tray icon (Windows API through ctypes, no extra packages)
# ---------------------------------------------------------------------------

def _win_types(ctypes, wchar):
    from ctypes import Structure, c_void_p, c_uint, c_int, c_int32, c_uint32, \
        c_size_t, c_ssize_t, c_wchar_p, c_ubyte

    class WNDCLASSW(Structure):
        _fields_ = [("style", c_uint32), ("lpfnWndProc", c_void_p),
                    ("cbClsExtra", c_int), ("cbWndExtra", c_int),
                    ("hInstance", c_void_p), ("hIcon", c_void_p),
                    ("hCursor", c_void_p), ("hbrBackground", c_void_p),
                    ("lpszMenuName", c_wchar_p), ("lpszClassName", c_wchar_p)]

    class POINT(Structure):
        _fields_ = [("x", c_int32), ("y", c_int32)]

    class MSG(Structure):
        _fields_ = [("hwnd", c_void_p), ("message", c_uint), ("wParam", c_size_t),
                    ("lParam", c_ssize_t), ("time", c_uint32), ("pt", POINT)]

    class NOTIFYICONDATAW(Structure):
        _fields_ = [("cbSize", c_uint32), ("hWnd", c_void_p), ("uID", c_uint),
                    ("uFlags", c_uint), ("uCallbackMessage", c_uint),
                    ("hIcon", c_void_p), ("szTip", wchar * 128),
                    ("dwState", c_uint32), ("dwStateMask", c_uint32),
                    ("szInfo", wchar * 256), ("uVersion", c_uint),
                    ("szInfoTitle", wchar * 64), ("dwInfoFlags", c_uint32),
                    ("guidItem", c_ubyte * 16), ("hBalloonIcon", c_void_p)]

    return WNDCLASSW, POINT, MSG, NOTIFYICONDATAW


class WinShell(threading.Thread):
    """Runs a hidden window on its own thread to receive the global hotkey
    and the tray icon's clicks. It only ever puts short command strings in
    cmd_q; the UI thread does the actual work."""

    WM_TRAY = 0x0401

    def __init__(self, cmd_q, hotkey_text, hotkey, tray, tip, log, icon_path=None):
        super().__init__(daemon=True)
        self.cmd_q, self.log = cmd_q, log
        self.icon_path = icon_path
        self.hotkey_text, self.hotkey = hotkey_text, hotkey
        self.tray, self.tip = tray, tip
        self.tray_ok = False
        self.hwnd = None
        self._user32 = None
        self._nid = None
        self._shell32 = None
        self._ct = None
        self._proc = None
        self.ready = threading.Event()

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.log(f"Tray/hotkey unavailable: {e}")
        finally:
            self.tray_ok = False
            self.ready.set()

    def _run(self):
        import ctypes
        from ctypes import (byref, c_int, c_size_t, c_ssize_t, c_uint, c_ushort,
                            c_void_p, c_wchar_p, c_uint32, POINTER, sizeof)
        self._ct = ctypes
        WNDCLASSW, POINT, MSG, NID = _win_types(ctypes, ctypes.c_wchar)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32, self._shell32 = user32, shell32

        user32.DefWindowProcW.argtypes = [c_void_p, c_uint, c_size_t, c_ssize_t]
        user32.DefWindowProcW.restype = c_ssize_t
        user32.RegisterClassW.argtypes = [POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = c_ushort
        user32.UnregisterClassW.argtypes = [c_wchar_p, c_void_p]
        user32.CreateWindowExW.argtypes = [c_uint32, c_wchar_p, c_wchar_p, c_uint32,
                                           c_int, c_int, c_int, c_int,
                                           c_void_p, c_void_p, c_void_p, c_void_p]
        user32.CreateWindowExW.restype = c_void_p
        user32.DestroyWindow.argtypes = [c_void_p]
        user32.GetMessageW.argtypes = [POINTER(MSG), c_void_p, c_uint, c_uint]
        user32.GetMessageW.restype = c_int
        user32.TranslateMessage.argtypes = [POINTER(MSG)]
        user32.DispatchMessageW.argtypes = [POINTER(MSG)]
        user32.DispatchMessageW.restype = c_ssize_t
        user32.PostQuitMessage.argtypes = [c_int]
        user32.PostMessageW.argtypes = [c_void_p, c_uint, c_size_t, c_ssize_t]
        user32.RegisterHotKey.argtypes = [c_void_p, c_int, c_uint, c_uint]
        user32.RegisterHotKey.restype = c_int
        user32.UnregisterHotKey.argtypes = [c_void_p, c_int]
        user32.LoadIconW.argtypes = [c_void_p, c_void_p]
        user32.LoadIconW.restype = c_void_p
        user32.CreatePopupMenu.restype = c_void_p
        user32.AppendMenuW.argtypes = [c_void_p, c_uint, c_size_t, c_wchar_p]
        user32.TrackPopupMenu.argtypes = [c_void_p, c_uint, c_int, c_int, c_int,
                                          c_void_p, c_void_p]
        user32.TrackPopupMenu.restype = c_int
        user32.DestroyMenu.argtypes = [c_void_p]
        user32.GetCursorPos.argtypes = [POINTER(POINT)]
        user32.SetForegroundWindow.argtypes = [c_void_p]
        kernel32.GetModuleHandleW.argtypes = [c_wchar_p]
        kernel32.GetModuleHandleW.restype = c_void_p
        shell32.Shell_NotifyIconW.argtypes = [c_uint32, POINTER(NID)]
        shell32.Shell_NotifyIconW.restype = c_int

        cmd_q = self.cmd_q
        WNDPROC = ctypes.WINFUNCTYPE(c_ssize_t, c_void_p, c_uint, c_size_t, c_ssize_t)

        def show_menu(hwnd):
            pt = POINT()
            user32.GetCursorPos(byref(pt))
            menu = user32.CreatePopupMenu()
            user32.AppendMenuW(menu, 0, 1, "Show window")
            user32.AppendMenuW(menu, 0, 2, "Start / Stop engine")
            user32.AppendMenuW(menu, 0, 3, "Toggle mode ON/OFF")
            user32.AppendMenuW(menu, 0x800, 0, None)  # separator
            user32.AppendMenuW(menu, 0, 4, "Quit")
            user32.SetForegroundWindow(hwnd)
            choice = user32.TrackPopupMenu(menu, 0x0102, pt.x, pt.y, 0, hwnd, None)
            user32.PostMessageW(hwnd, 0, 0, 0)
            user32.DestroyMenu(menu)
            name = {1: "show", 2: "toggle_engine", 3: "toggle_mode", 4: "quit"}.get(choice)
            if name:
                cmd_q.put(name)

        def remove_icon():
            if self._nid is not None and self.tray_ok:
                shell32.Shell_NotifyIconW(2, byref(self._nid))  # NIM_DELETE
                self.tray_ok = False

        def wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == 0x0312:                       # WM_HOTKEY
                    cmd_q.put("hotkey")
                    return 0
                if msg == self.WM_TRAY:
                    event = lparam & 0xFFFF
                    if event in (0x0202, 0x0203):       # left click / double click
                        cmd_q.put("show")
                    elif event == 0x0205:               # right click
                        show_menu(hwnd)
                    return 0
                if msg == 0x0010:                       # WM_CLOSE
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == 0x0002:                       # WM_DESTROY
                    remove_icon()
                    user32.UnregisterHotKey(hwnd, 1)
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                pass
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = WNDPROC(wndproc)          # keep a reference so it isn't freed
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"CancelBoosterShell{id(self)}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._proc, c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        if not user32.RegisterClassW(byref(wc)):
            raise OSError(f"RegisterClass failed ({ctypes.get_last_error()})")
        hwnd = user32.CreateWindowExW(0, cls_name, "CancelBoosterShell", 0,
                                      0, 0, 0, 0, None, None, hinst, None)
        if not hwnd:
            raise OSError(f"CreateWindow failed ({ctypes.get_last_error()})")
        self.hwnd = hwnd

        if self.hotkey:
            mods, vk = self.hotkey
            if user32.RegisterHotKey(hwnd, 1, mods | 0x4000, vk):   # MOD_NOREPEAT
                self.log(f"Hotkey {self.hotkey_text} ready.")
            else:
                self.log(f"Could not register hotkey {self.hotkey_text} "
                         "(another program may already use it).")

        if self.tray:
            nid = NID()
            nid.cbSize = sizeof(NID)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = 0x7                        # message + icon + tip
            nid.uCallbackMessage = self.WM_TRAY
            icon = None
            if self.icon_path:
                try:
                    user32.LoadImageW.argtypes = [c_void_p, c_wchar_p, c_uint, c_int, c_int, c_uint]
                    user32.LoadImageW.restype = c_void_p
                    user32.GetSystemMetrics.argtypes = [c_int]
                    user32.GetSystemMetrics.restype = c_int
                    size = user32.GetSystemMetrics(49) or 16       # SM_CXSMICON
                    icon = user32.LoadImageW(None, self.icon_path, 1, size, size, 0x10)
                except Exception:
                    icon = None
            nid.hIcon = icon or user32.LoadIconW(None, 32512)   # logo, else default icon
            nid.szTip = self.tip[:127]
            self._nid = nid
            if shell32.Shell_NotifyIconW(0, byref(nid)):            # NIM_ADD
                self.tray_ok = True
                self.log("Tray icon ready. Minimising the window now hides it in the tray.")
            else:
                self.log("Could not add the tray icon.")
        self.ready.set()

        msg = MSG()
        while user32.GetMessageW(byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))

        remove_icon()
        try:
            user32.UnregisterHotKey(hwnd, 1)
            user32.UnregisterClassW(cls_name, hinst)
        except Exception:
            pass

    def set_tip(self, text):
        if not self.tray_ok or self._nid is None:
            return
        try:
            self._nid.szTip = text[:127]
            self._shell32.Shell_NotifyIconW(1, self._ct.byref(self._nid))   # NIM_MODIFY
        except Exception:
            pass

    def stop(self):
        try:
            if self.hwnd and self._user32 is not None:
                self._user32.PostMessageW(self.hwnd, 0x0010, 0, 0)          # WM_CLOSE
        except Exception:
            pass
        self.join(timeout=1.5)


# ---------------------------------------------------------------------------
# Engine (runs in a background thread)
# ---------------------------------------------------------------------------

class Engine(threading.Thread):
    def __init__(self, cfg, log_q, state):
        super().__init__(daemon=True)
        self.cfg = cfg          # shared dict, updated live by the UI
        self.log_q = log_q
        self.state = state      # shared dict for status display
        self.stop_event = threading.Event()
        self.sounds = {}
        self.rec = None
        self.rec_path = ""
        self.rec_rows = 0
        self.rec_t0 = 0.0
        self.rec_last = 0.0
        self.real_guid = None   # remembered so we only re-attach to the same kind of pad
        self._last_strace = 0.0

    def log(self, msg):
        self.log_q.put(msg)

    def stick_active(self, x, y):
        selected = self.cfg["stick_directions"]
        if not selected:
            return False
        # Stick must be pushed far enough from centre
        if math.hypot(x, y) < self.cfg["stick_threshold"]:
            return False
        # Work out which of the 8 sectors the stick is pointing into
        angle = math.degrees(math.atan2(y, x))
        sector = int(round(angle / 45.0))
        return SECTOR_NAMES.get(sector) in selected

    def dpad(self, js):
        d = vg.DS4_DPAD_DIRECTIONS
        up, down = js.get_button(11), js.get_button(12)
        left, right = js.get_button(13), js.get_button(14)
        if up and left:
            return d.DS4_BUTTON_DPAD_NORTHWEST
        if up and right:
            return d.DS4_BUTTON_DPAD_NORTHEAST
        if down and left:
            return d.DS4_BUTTON_DPAD_SOUTHWEST
        if down and right:
            return d.DS4_BUTTON_DPAD_SOUTHEAST
        if up:
            return d.DS4_BUTTON_DPAD_NORTH
        if down:
            return d.DS4_BUTTON_DPAD_SOUTH
        if left:
            return d.DS4_BUTTON_DPAD_WEST
        if right:
            return d.DS4_BUTTON_DPAD_EAST
        return d.DS4_BUTTON_DPAD_NONE

    def forward(self, js, pad, auto_press):
        lx, ly = js.get_axis(0), js.get_axis(1)
        rx, ry = js.get_axis(2), js.get_axis(3)
        st = self.state
        st["l_raw"], st["r_raw"] = (lx, ly), (rx, ry)
        cfg = self.cfg
        if cfg["sp_enabled"]:
            pl = cfg["sp_left"]
            pr = pl if cfg["sp_link"] else cfg["sp_right"]
            if cfg["sp_apply_left"]:
                lx, ly = process_stick(lx, ly, pl)
            if cfg["sp_apply_right"]:
                rx, ry = process_stick(rx, ry, pr)
        st["l_out"], st["r_out"] = (lx, ly), (rx, ry)
        now = time.perf_counter()
        if now - self._last_strace >= 0.004:              # 250 Hz path trail for the previews
            self._last_strace = now
            for key, raw, out in (("strace_l", st["l_raw"], (lx, ly)),
                                  ("strace_r", st["r_raw"], (rx, ry))):
                tr = st.get(key)
                if tr is not None:
                    tr.append((now, raw[0], raw[1], out[0], out[1]))
        lt = (js.get_axis(4) + 1.0) / 2.0
        rt = (js.get_axis(5) + 1.0) / 2.0

        pad.reset()
        pad.left_joystick_float(x_value_float=lx, y_value_float=ly)
        pad.right_joystick_float(x_value_float=rx, y_value_float=ry)
        pad.left_trigger_float(value_float=max(0.0, min(1.0, lt)))
        pad.right_trigger_float(value_float=max(0.0, min(1.0, rt)))

        for phys, virt in PASS_THROUGH_MAP.items():
            if js.get_button(phys):
                pad.press_button(button=virt)

        if js.get_button(5):
            pad.press_special_button(
                special_button=vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_PS)
        if js.get_button(15):
            pad.press_special_button(
                special_button=vg.DS4_SPECIAL_BUTTONS.DS4_SPECIAL_BUTTON_TOUCHPAD)

        pad.directional_pad(direction=self.dpad(js))

        if auto_press:
            pad.press_button(button=VIRTUAL_JUMP.get(
                self.cfg["jump_button"], vg.DS4_BUTTONS.DS4_BUTTON_CROSS))

        pad.update()

    # -- sound cues ---------------------------------------------------------

    def make_sounds(self):
        try:
            pygame.mixer.quit()
            pygame.mixer.init(frequency=SOUND_RATE, size=-16, channels=1, buffer=512)
        except Exception as e:
            self.log(f"Sound unavailable: {e}")
            return {}
        plan = (
            ("on", "huss_on.wav", lambda: build_huss(breaths=3, pitch=120)),
            ("off", "huss_off.wav", lambda: build_huss(breaths=3, pitch=90)),
            ("tick", "huss_tick.wav", lambda: build_huss(breaths=1, pitch=140, dur=0.12)),
        )
        sounds = {}
        for name, fname, fallback in plan:
            snd = None
            path = asset("sounds", fname)
            if path:
                try:
                    snd = pygame.mixer.Sound(file=path)
                except Exception:
                    snd = None
            if snd is None:
                try:
                    snd = pygame.mixer.Sound(buffer=fallback())
                except Exception:
                    snd = None
            if snd is not None:
                sounds[name] = snd
        return sounds

    def beep(self, name):
        snd = self.sounds.get(name)
        if snd is None or not self.cfg["sound_enabled"]:
            return
        try:
            snd.set_volume(max(0.0, min(1.0, float(self.cfg["sound_volume"]) / 100.0)))
            snd.play()
        except Exception:
            pass

    # -- session recorder ---------------------------------------------------

    def rec_start(self):
        try:
            folder = os.path.join(app_dir(), "recordings")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, time.strftime("session_%Y%m%d_%H%M%S.csv"))
            f = open(path, "w", encoding="utf-8")
            f.write("t_s,x,y,speed,accel,in_zone,latched,spam_active,mode_on,interval_ms\n")
        except Exception as e:
            self.log(f"Could not start recording: {e}")
            return
        self.rec, self.rec_path = f, path
        self.rec_rows, self.rec_last = 0, 0.0
        self.rec_t0 = time.perf_counter()
        self.state["rec_active"] = True
        self.log(f"Recording to {path}")

    def rec_stop(self):
        if self.rec is None:
            return
        try:
            self.rec.close()
        except Exception:
            pass
        self.rec = None
        self.state["rec_active"] = False
        self.state["rec_info"] = ""
        self.log(f"Recording saved: {self.rec_path} ({self.rec_rows} rows)")

    # -- controller handling ------------------------------------------------

    def find_joystick(self):
        """Re-scan for controllers. Once we know our real pad's GUID we only
        accept that kind, so we never read our own virtual controller."""
        pygame.joystick.quit()
        pygame.joystick.init()
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            j.init()
            try:
                guid = j.get_guid()
            except Exception:
                guid = None
            if self.real_guid is None or guid is None or guid == self.real_guid:
                self.real_guid = guid
                return j
        return None

    def run(self):
        pad = None
        js = None
        st = self.state
        try:
            try:
                import ctypes
                ctypes.windll.winmm.timeBeginPeriod(1)  # finer sleep timing
            except Exception:
                pass

            pygame.init()
            pygame.joystick.init()
            self.sounds = self.make_sounds()
            removed_type = getattr(pygame, "JOYDEVICEREMOVED", -1)

            tracker = MotionTracker()
            mode_on = bool(self.cfg["start_with_mode_on"])
            prev_mode = mode_on
            prev_toggle = prev_spam = prev_pb = False
            auto_down = False
            flicked = False
            last_hit = -1e9
            gate = False
            last_trace = 0.0
            release_at = next_at = 0.0
            ep_on, ep_s, ep_a, quiet_since = False, 0.0, 0.0, None
            iid = None
            last_scan = 0.0
            announced = False
            force_lost = False
            last_rec_info = 0.0
            interval_ms = self.cfg["spam_interval_ms"]
            st["waiting"] = True

            while not self.stop_event.is_set():
                now = time.perf_counter()

                # ---- commands from the UI ---------------------------------
                cmd = st.get("rec_cmd")
                if cmd:
                    st["rec_cmd"] = None
                    if cmd == "start" and self.rec is None:
                        self.rec_start()
                    elif cmd == "stop":
                        self.rec_stop()
                play = st.get("play")
                if play:
                    st["play"] = None
                    self.beep(play)

                # ---- controller connected? --------------------------------
                lost = force_lost
                force_lost = False
                try:
                    pygame.event.pump()
                    for ev in pygame.event.get():
                        if (js is not None and ev.type == removed_type and
                                (iid is None or getattr(ev, "instance_id", iid) == iid)):
                            lost = True
                except Exception:
                    pass
                if js is not None and not lost:
                    attached = getattr(js, "get_attached", None)
                    try:
                        if attached is not None and not attached():
                            lost = True
                    except Exception:
                        lost = True

                if lost:
                    self.log("Controller disconnected. Waiting for it to come back...")
                    try:
                        if pad is not None:
                            pad.reset()
                            pad.update()
                    except Exception:
                        pass
                    pad = None        # drops the virtual pad so we can't read it by mistake
                    js = None
                    gc.collect()
                    auto_down = flicked = prev_spam = False
                    ep_on = False
                    st["spam"] = False
                    st["waiting"] = True
                    announced = True
                    last_scan = now
                    continue

                if js is None:
                    st["waiting"] = True
                    if now - last_scan >= 0.5:
                        last_scan = now
                        js = self.find_joystick()
                        if js is not None:
                            try:
                                iid = js.get_instance_id()
                            except Exception:
                                iid = None
                            try:
                                pad = vg.VDS4Gamepad()
                            except Exception as e:
                                self.log(f"ERROR creating virtual controller: {e}")
                                self.log("Is the ViGEmBus driver installed?")
                                st["error"] = True
                                return
                            self.log(f"Controller: {js.get_name()}")
                            st["pad_name"] = js.get_name()
                            self.log("Virtual PlayStation controller ready. Running.")
                            st["waiting"] = False
                            announced = False
                            tracker.reset()
                            mode_on = prev_mode = bool(self.cfg["start_with_mode_on"])
                            prev_toggle = prev_pb = False
                        elif not announced:
                            self.log("No controller found. Waiting for one... "
                                     "(if HidHide hides it, use the HidHide tab)")
                            announced = True
                    time.sleep(0.05)
                    continue

                # ---- read the controller ----------------------------------
                try:
                    x, y = js.get_axis(0), js.get_axis(1)
                    tb = PHYSICAL_BUTTONS.get(self.cfg["toggle_button"], 3)
                    toggle_state = bool(js.get_button(tb))
                    pbn = self.cfg["profile_button"]
                    pb_state = bool(js.get_button(PHYSICAL_BUTTONS[pbn])) \
                        if pbn in PHYSICAL_BUTTONS else False
                except pygame.error:
                    force_lost = True
                    continue

                # ---- mode on/off ------------------------------------------
                if self.cfg["activation_mode"] == "Toggle":
                    if toggle_state and not prev_toggle:
                        mode_on = not mode_on
                    if st["cmd_mode_toggle"]:
                        st["cmd_mode_toggle"] = False
                        mode_on = not mode_on
                else:  # Hold
                    st["cmd_mode_toggle"] = False
                    if toggle_state != mode_on:
                        mode_on = toggle_state
                prev_toggle = toggle_state
                if mode_on != prev_mode:
                    self.log("Mode ON" if mode_on else "Mode OFF")
                    self.beep("on" if mode_on else "off")
                    prev_mode = mode_on

                if pb_state and not prev_pb:
                    st["cmd_profile_next"] = True
                prev_pb = pb_state

                # ---- live motion: speed and acceleration of the stick -----
                speed, accel = tracker.update(
                    now, x, y, self.cfg["motion_window_ms"] / 1000.0)
                st["speed"], st["accel"] = speed, accel
                if speed > st["peak_speed"]:
                    st["peak_speed"] = speed
                if accel > st["peak_accel"]:
                    st["peak_accel"] = accel
                if now - last_trace >= 0.004:
                    st["trace"].append((now, speed, accel))
                    last_trace = now

                # ---- calibration: record the peak of each outward flick ---
                if st["calibrating"]:
                    outward = tracker.radial > 0.5 * speed
                    if not ep_on:
                        if speed > 4.0 and outward:
                            ep_on, ep_s, ep_a, quiet_since = True, speed, accel, None
                    else:
                        if outward:
                            ep_s = max(ep_s, speed)
                            ep_a = max(ep_a, accel)
                        if speed < 1.5:
                            if quiet_since is None:
                                quiet_since = now
                            elif now - quiet_since > 0.15:
                                ep_on = False
                                if ep_s >= 6.0:
                                    st["cal_events"].append((ep_s, ep_a))
                                    self.beep("tick")
                        else:
                            quiet_since = None
                else:
                    ep_on = False

                # ---- flick detection (speed and/or acceleration) ----------
                need_s, need_a = self.cfg["flick_speed"], self.cfg["flick_accel"]
                if (need_s > 0 and speed >= need_s) or (need_a > 0 and accel >= need_a):
                    last_hit = now
                in_zone = mode_on and self.stick_active(x, y)
                if not in_zone:
                    flicked = False
                elif (need_s <= 0 and need_a <= 0) or now - last_hit <= FLICK_MEMORY:
                    flicked = True  # stays latched until the stick leaves the zone
                if flicked != prev_spam:
                    self.log("Spam ON" if flicked else "Spam OFF")
                    prev_spam = flicked

                # ---- motion response: change behaviour with stick speed ---
                spam_active = flicked
                interval_ms = self.cfg["spam_interval_ms"]
                mode = self.cfg["motion_mode"]
                ref = max(0.1, self.cfg["motion_speed"])
                if mode == MOTION_MODES[1]:      # faster stick -> faster spam
                    slow = max(interval_ms, self.cfg["slow_interval_ms"])
                    interval_ms = slow + (interval_ms - slow) * min(1.0, speed / ref)
                elif mode == MOTION_MODES[2]:    # spam only while moving fast
                    if not flicked:
                        gate = False
                    elif speed >= ref:
                        gate = True
                    elif speed < 0.5 * ref:
                        gate = False
                    spam_active = flicked and gate
                if st["calibrating"]:
                    spam_active = False          # no spam while calibrating

                st["mode_on"] = mode_on
                st["spam"] = spam_active

                interval = interval_ms / 1000.0
                press = self.cfg["press_duration_ms"] / 1000.0

                if spam_active:
                    if auto_down:
                        if now >= release_at:
                            auto_down = False
                            next_at = now + interval
                    elif now >= next_at:
                        auto_down = True
                        release_at = now + press
                else:
                    auto_down = False
                    next_at = now

                # ---- recorder ---------------------------------------------
                if self.rec is not None and now - self.rec_last >= 0.004:
                    self.rec_last = now
                    try:
                        self.rec.write(
                            "%.4f,%.4f,%.4f,%.3f,%.1f,%d,%d,%d,%d,%.1f\n" % (
                                now - self.rec_t0, x, y, speed, accel, in_zone,
                                flicked, spam_active, mode_on, interval_ms))
                        self.rec_rows += 1
                    except Exception:
                        self.rec_stop()
                    if now - last_rec_info >= 0.25:
                        last_rec_info = now
                        st["rec_info"] = "Recording %.0fs, %d rows" % (
                            now - self.rec_t0, self.rec_rows)

                try:
                    self.forward(js, pad, auto_down)
                except pygame.error:
                    force_lost = True
                    continue
                time.sleep(0.001)

        except Exception as e:
            self.log(f"ERROR: {e}")
            st["error"] = True
        finally:
            self.rec_stop()
            try:
                if pad is not None:
                    pad.reset()
                    pad.update()
            except Exception:
                pass
            try:
                pygame.mixer.quit()
            except Exception:
                pass
            try:
                pygame.quit()
            except Exception:
                pass
            st["calibrating"] = False
            st["mode_on"] = False
            st["spam"] = False
            st["waiting"] = False
            st["running"] = False
            self.log("Stopped.")

# ---------------------------------------------------------------------------
# Animation engine
# ---------------------------------------------------------------------------

def _ease_out(t):
    return 1 - (1 - t) ** 3


def _ease_inout(t):
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _linear(t):
    return t


def _overshoot(t):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


EASE = {"Ease out": _ease_out, "Ease in-out": _ease_inout,
        "Linear": _linear, "Overshoot": _overshoot}


class Animator:
    """One shared ~60 fps clock. Every animation is a time-based task, so it
    takes the same wall-clock time on slow and fast PCs. A task whose effect
    is switched off jumps straight to its end state."""

    def __init__(self, app):
        self.app = app
        self.tasks = {}
        self.job = None

    def speed(self):
        try:
            return max(0.1, float(self.app.cfg["anim_speed"]))
        except (TypeError, ValueError):
            return 1.0

    def run(self, key, base_ms, step, fx=None, done=None):
        cfg = self.app.cfg
        if fx is not None and not cfg.get(fx, True):
            self.tasks.pop(key, None)
            self._call(step, 1.0)
            if done:
                self._call(done)
            return
        ease = EASE.get(cfg.get("anim_ease"), _ease_out)
        self.tasks[key] = (time.perf_counter(), base_ms / 1000.0 / self.speed(),
                           step, ease, done)
        if self.job is None:
            self.job = self.app.after(16, self._tick)

    @staticmethod
    def _call(fn, *args):
        try:
            fn(*args)
        except tk.TclError:
            pass  # widget was destroyed mid-animation

    def _tick(self):
        self.job = None
        now = time.perf_counter()
        for key, task in list(self.tasks.items()):
            if self.tasks.get(key) is not task:
                continue
            t0, dur, step, ease, done = task
            p = (now - t0) / dur
            if p >= 1.0:
                self.tasks.pop(key, None)
                self._call(step, ease(1.0))
                if done:
                    self._call(done)
            else:
                self._call(step, ease(max(0.0, p)))
        if self.tasks and self.job is None:
            self.job = self.app.after(16, self._tick)


def rrect_points(x1, y1, x2, y2, r):
    """Points for a smooth-polygon rounded rectangle."""
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


class AnimMixin:
    """Tween a numeric attribute (0..1) and repaint on every frame."""

    def _go(self, attr, target, ms, fx="fx_hover", clamp=True):
        start = getattr(self, attr)

        def step(p):
            v = start + (target - start) * p
            if clamp:
                v = max(0.0, min(1.0, v))
            setattr(self, attr, v)
            self._paint()

        self.app.anim.run((id(self), attr), ms, step, fx=fx)


# ---------------------------------------------------------------------------
# Custom widgets
# ---------------------------------------------------------------------------

class AnimButton(AnimMixin, tk.Canvas):
    """Rounded button with a smooth hover / press colour fade."""

    def __init__(self, parent, app, text, command=None, height=32, primary=False):
        tk.Canvas.__init__(self, parent, height=height, highlightthickness=0, bd=0,
                           cursor="hand2", takefocus=1)
        self.app, self.command, self.primary = app, command, primary
        self._state = "normal"
        self.hv = self.pr = self.fc = 0.0
        self._bg = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._tx = self.create_text(0, 0, text=text, anchor="center",
                                    font=app.font_bold if primary else app.font)
        bb = self.bbox(self._tx)
        tk.Canvas.configure(self, width=(bb[2] - bb[0]) + 36)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Configure>", lambda e: self._paint())
        self.bind("<FocusIn>", lambda e: self._focus(1.0))
        self.bind("<FocusOut>", lambda e: self._focus(0.0))
        self.bind("<space>", lambda e: self._key())
        self.bind("<Return>", lambda e: self._key())
        app.themed.append(self)
        self.retheme()

    # -- API like ttk.Button
    def config(self, cnf=None, **kw):
        kw.update(cnf or {})
        if "text" in kw:
            self.itemconfigure(self._tx, text=kw.pop("text"))
        if "state" in kw:
            self._state = kw.pop("state")
            tk.Canvas.configure(self, cursor="hand2" if self._state == "normal" else "arrow")
            self.hv = self.pr = 0.0
        if "command" in kw:
            self.command = kw.pop("command")
        if kw:
            tk.Canvas.configure(self, **kw)
        self._paint()

    configure = config

    def cget(self, key):
        if key == "text":
            return self.itemcget(self._tx, "text")
        if key == "state":
            return self._state
        return tk.Canvas.cget(self, key)

    def invoke(self):
        if self._state == "normal" and self.command:
            self.command()

    # -- events
    def _enter(self, _e):
        if self._state == "normal":
            self._go("hv", 1.0, 130)

    def _leave(self, _e):
        self._go("hv", 0.0, 220)
        self._go("pr", 0.0, 120)

    def _press(self, _e):
        if self._state == "normal":
            self._go("pr", 1.0, 70)

    def _release(self, e):
        if self._state != "normal":
            return
        self._go("pr", 0.0, 180)
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.invoke()

    def _key(self):
        if self._state != "normal":
            return
        self._go("pr", 1.0, 50)
        self.after(110, lambda: self._go("pr", 0.0, 160))
        self.invoke()

    def _focus(self, v):
        self.fc = v
        self._paint()

    # -- drawing
    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            w, h = max(self.winfo_width(), 4), max(self.winfo_height(), 4)
            if self._state == "disabled":
                fill, out, tc = pal["panel"], pal["border"], pal["dim"]
            else:
                if self.primary:
                    s0, s1, s2 = mix(pal["btn"], pal["acc"], .6), pal["acc"], pal["acc_hi"]
                else:
                    s0, s1, s2 = pal["btn"], mix(pal["btn"], pal["acc"], .5), pal["acc"]
                fill = mix(mix(s0, s1, self.hv), s2, self.pr)
                out = mix(mix(pal["border"], pal["acc_hi"], self.hv), pal["acc_hi"], self.fc)
                tc = mix(pal["fg"], "#ffffff", max(self.hv, self.pr))
            self.coords(self._bg, *rrect_points(1, 1, w - 1, h - 1, 8))
            self.itemconfigure(self._bg, fill=fill, outline=out, width=1)
            self.coords(self._tx, w / 2, h / 2 + (1 if self.pr > 0.5 else 0))
            self.itemconfigure(self._tx, fill=tc)
        except tk.TclError:
            pass


class AnimToggle(AnimMixin, tk.Canvas):
    """Pill switch whose knob slides when its BooleanVar changes."""
    W, H = 46, 24

    def __init__(self, parent, app, variable, command=None):
        tk.Canvas.__init__(self, parent, width=self.W, height=self.H, highlightthickness=0,
                           bd=0, cursor="hand2", takefocus=1)
        self.app, self.var, self.command = app, variable, command
        self.t = 1.0 if variable.get() else 0.0
        self.hv = self.fc = 0.0
        self._track = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._halo = self.create_oval(0, 0, 0, 0)
        self._knob = self.create_oval(0, 0, 0, 0, width=0)
        self.bind("<Enter>", lambda e: self._go("hv", 1.0, 130))
        self.bind("<Leave>", lambda e: self._go("hv", 0.0, 200))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<FocusIn>", lambda e: self._focus(1.0))
        self.bind("<FocusOut>", lambda e: self._focus(0.0))
        self.bind("<space>", lambda e: self._toggle())
        variable.trace_add("write", self._on_var)
        app.themed.append(self)
        self.retheme()

    def _on_var(self, *_):
        self._go("t", 1.0 if self.var.get() else 0.0, 170, fx="fx_toggle", clamp=False)

    def _click(self, e):
        if 0 <= e.x <= self.W and 0 <= e.y <= self.H:
            self._toggle()

    def _toggle(self):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _focus(self, v):
        self.fc = v
        self._paint()

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            t = max(0.0, min(1.0, self.t))
            hot = max(self.hv, self.fc)
            self.coords(self._track, *rrect_points(2, 3, self.W - 2, self.H - 3, (self.H - 6) / 2))
            self.itemconfigure(self._track, fill=mix(pal["btn"], pal["acc"], t),
                               outline=mix(pal["border"], pal["acc_hi"], hot), width=1)
            cx = 13 + (self.W - 26) * self.t
            cy = self.H / 2
            self.coords(self._knob, cx - 8, cy - 8, cx + 8, cy + 8)
            self.itemconfigure(self._knob, fill=mix(pal["dim"], "#ffffff", t))
            self.coords(self._halo, cx - 11, cy - 11, cx + 11, cy + 11)
            self.itemconfigure(self._halo, outline=mix(pal["bg"], pal["acc_hi"], self.hv * .55),
                               width=2)
        except tk.TclError:
            pass


class AnimCheck(AnimMixin, tk.Canvas):
    """Checkbox with a label. The tick draws itself and the box fills smoothly."""
    CHECK = [(5.0, 12.0), (8.5, 15.5), (15.0, 8.5)]

    def __init__(self, parent, app, text, variable, command=None):
        tk.Canvas.__init__(self, parent, height=24, highlightthickness=0, bd=0,
                           cursor="hand2", takefocus=1)
        self.app, self.var, self.command = app, variable, command
        self.t = 1.0 if variable.get() else 0.0
        self.hv = self.fc = 0.0
        self._box = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._chk = self.create_line(0, 0, 0, 0, width=2, capstyle="round", joinstyle="round")
        self._tx = self.create_text(26, 12, text=text, anchor="w", font=app.font)
        bb = self.bbox(self._tx)
        tk.Canvas.configure(self, width=bb[2] + 8)
        self.bind("<Enter>", lambda e: self._go("hv", 1.0, 130))
        self.bind("<Leave>", lambda e: self._go("hv", 0.0, 200))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<FocusIn>", lambda e: self._focus(1.0))
        self.bind("<FocusOut>", lambda e: self._focus(0.0))
        self.bind("<space>", lambda e: self._toggle())
        variable.trace_add("write", self._on_var)
        app.themed.append(self)
        self.retheme()

    def _on_var(self, *_):
        self._go("t", 1.0 if self.var.get() else 0.0, 170, fx="fx_toggle")

    def _click(self, e):
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= 24:
            self._toggle()

    def _toggle(self):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _focus(self, v):
        self.fc = v
        self._paint()

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            t = max(0.0, min(1.0, self.t))
            self.coords(self._box, *rrect_points(2, 4, 20, 22, 5))
            hot = max(self.hv, self.fc, t * .5)
            self.itemconfigure(self._box, fill=mix(pal["field"], pal["acc"], t),
                               outline=mix(pal["border"], pal["acc_hi"], hot), width=1)
            # draw the tick progressively along its path
            (x0, y0), (x1, y1), (x2, y2) = self.CHECK
            l1 = math.hypot(x1 - x0, y1 - y0)
            l2 = math.hypot(x2 - x1, y2 - y1)
            d = t * (l1 + l2)
            if t < 0.03:
                self.itemconfigure(self._chk, state="hidden")
            else:
                if d <= l1:
                    f = d / l1
                    pts = [x0, y0, x0 + (x1 - x0) * f, y0 + (y1 - y0) * f]
                else:
                    f = (d - l1) / l2
                    pts = [x0, y0, x1, y1, x1 + (x2 - x1) * f, y1 + (y2 - y1) * f]
                self.coords(self._chk, *pts)
                self.itemconfigure(self._chk, state="normal", fill="#ffffff")
            self.itemconfigure(self._tx, fill=mix(pal["dim"], pal["fg"], max(self.hv, t * .9)))
        except tk.TclError:
            pass


class TabBar(tk.Frame):
    """Tab strip with a sliding underline, hover fades and a slide-in page change."""
    SLIDE = 26

    def __init__(self, parent, app):
        tk.Frame.__init__(self, parent, bd=0, highlightthickness=0)
        self.app = app
        self.pages, self.names, self.spans, self.texts = [], [], [], []
        self.hv = []
        self.current = 0
        self.hot = -1
        self.ind = [0.0, 0.0]
        self.W = self.H = 0
        self.strip = tk.Canvas(self, height=40, bd=0, highlightthickness=0)
        self.strip.pack(fill="x")
        self.body = tk.Frame(self, bd=0, highlightthickness=0)
        self.body.pack()
        self.strip.bind("<Motion>", self._motion)
        self.strip.bind("<Leave>", lambda e: self._set_hot(-1))
        self.strip.bind("<ButtonRelease-1>", self._click)
        app.themed.append(self)

    @property
    def current_page(self):
        return self.pages[self.current]

    def new_page(self, name):
        page = ttk.Frame(self.body)
        self.pages.append(page)
        self.names.append(name)
        self.hv.append(0.0)
        return page

    def finalize(self):
        self.update_idletasks()
        x = 6
        pad = 13
        for name in self.names:
            t = self.strip.create_text(x + pad, 19, text=name, anchor="w", font=self.app.font)
            bb = self.strip.bbox(t)
            self.texts.append(t)
            self.spans.append((bb[0], bb[2], x, bb[2] + pad))
            x = bb[2] + pad + 2
        self.need = x + 6
        self.W, self.H = self._measure()
        self.body.configure(width=self.W, height=self.H)
        self.strip.configure(width=self.W)
        self.base = self.strip.create_line(0, 39, self.W, 39)
        self.line = self.strip.create_rectangle(0, 36, 0, 39, width=0)
        self.ind = [self.spans[0][0], self.spans[0][1]]
        self.pages[self.current].place(x=0, y=0, width=self.W, height=self.H)
        self.retheme()

    def _measure(self):
        self.update_idletasks()
        return (max(max(p.winfo_reqwidth() for p in self.pages), self.need),
                max(p.winfo_reqheight() for p in self.pages))

    def fit(self):
        """Re-measure the pages (fonts and styles can change their size)."""
        W, H = self._measure()
        if (W, H) == (self.W, self.H):
            return
        self.W, self.H = W, H
        self.body.configure(width=W, height=H)
        self.strip.configure(width=W)
        self.strip.coords(self.base, 0, 39, W, 39)
        self.pages[self.current].place_configure(width=W, height=H)

    # -- selection
    def select(self, which=None):
        if which is None:
            return str(self.pages[self.current])
        i = self.pages.index(which) if not isinstance(which, int) else which
        if i == self.current:
            return
        direction = 1 if i > self.current else -1
        self.pages[self.current].place_forget()
        self.current = i
        self._slide(self.pages[i], direction)
        s0, s1 = self.ind
        t0, t1 = self.spans[i][0], self.spans[i][1]

        def step(p):
            self.ind = [s0 + (t0 - s0) * p, s1 + (t1 - s1) * p]
            self._paint()

        self.app.anim.run(("tabind", id(self)), 260, step, fx="fx_tabs")

    def _slide(self, page, direction):
        page.place(x=direction * self.SLIDE, y=0, width=self.W, height=self.H)

        def step(p):
            page.place_configure(x=int(direction * self.SLIDE * (1 - p)))

        self.app.anim.run(("tabslide", id(self)), 230, step, fx="fx_tabs",
                          done=lambda: page.place_configure(x=0))

    def replay(self):
        self._slide(self.pages[self.current], 1)

    # -- hover / click
    def _index_at(self, x):
        for i, (_a, _b, s0, s1) in enumerate(self.spans):
            if s0 <= x <= s1:
                return i
        return -1

    def _motion(self, e):
        self._set_hot(self._index_at(e.x))

    def _set_hot(self, i):
        if i == self.hot:
            return
        for j in {self.hot, i}:
            if j >= 0:
                self._hover_to(j, 1.0 if j == i else 0.0)
        self.hot = i
        self.strip.configure(cursor="hand2" if i >= 0 else "")

    def _hover_to(self, j, target):
        start = self.hv[j]

        def step(p):
            self.hv[j] = max(0.0, min(1.0, start + (target - start) * p))
            self._paint()

        self.app.anim.run(("tabhv", id(self), j), 140, step, fx="fx_hover")

    def _click(self, e):
        i = self._index_at(e.x)
        if i >= 0:
            self.select(i)

    # -- drawing
    def retheme(self):
        pal = self.app.pal
        for w in (self, self.body, self.strip):
            w.configure(bg=pal["bg"])
        self._paint()

    def _paint(self):
        if not self.spans:
            return
        try:
            pal = self.app.pal
            for i, t in enumerate(self.texts):
                lit = max(self.hv[i], 1.0 if i == self.current else 0.0)
                self.strip.itemconfigure(t, fill=mix(pal["dim"], pal["fg"], lit))
            self.strip.itemconfigure(self.base, fill=pal["border"])
            self.strip.coords(self.line, self.ind[0], 36, self.ind[1], 39)
            self.strip.itemconfigure(self.line, fill=pal["acc_hi"])
        except tk.TclError:
            pass


class Segmented(AnimMixin, tk.Canvas):
    """Row of options with a highlight that slides to the selected one."""

    def __init__(self, parent, app, items, command=None, height=34):
        tk.Canvas.__init__(self, parent, height=height, highlightthickness=0, bd=0,
                           cursor="hand2")
        self.app, self.items, self.command = app, list(items), command
        self.sel, self.pos, self.hot = 0, 0.0, -1
        self.hv = [0.0] * len(self.items)
        self._bg = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._pill = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._tx = [self.create_text(0, 0, text=t, font=app.font) for t in self.items]
        need = sum(self.bbox(t)[2] - self.bbox(t)[0] for t in self._tx) + 26 * len(self.items)
        tk.Canvas.configure(self, width=need)
        self.bind("<Motion>", lambda e: self._set_hot(self._index_at(e.x)))
        self.bind("<Leave>", lambda e: self._set_hot(-1))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Configure>", lambda e: self._paint())
        app.themed.append(self)
        self.retheme()

    def get(self):
        return self.items[self.sel]

    def set(self, which, animate=True):
        i = which if isinstance(which, int) else self.items.index(which)
        if i == self.sel:
            return
        self.sel = i
        if animate:
            self._go("pos", float(i), 230, fx="fx_tabs", clamp=False)
        else:
            self.pos = float(i)
            self._paint()

    def _seg(self):
        return max(self.winfo_width() - 8, 8) / len(self.items)

    def _index_at(self, x):
        return max(0, min(len(self.items) - 1, int((x - 4) // self._seg())))

    def _click(self, e):
        i = self._index_at(e.x)
        if 0 <= e.y <= self.winfo_height() and i != self.sel:
            self.set(i)
            if self.command:
                self.command(self.items[i])

    def _set_hot(self, i):
        if i == self.hot:
            return
        for j in {self.hot, i}:
            if j >= 0:
                self._hover_to(j, 1.0 if j == i else 0.0)
        self.hot = i

    def _hover_to(self, j, target):
        start = self.hv[j]

        def step(p):
            self.hv[j] = max(0.0, min(1.0, start + (target - start) * p))
            self._paint()

        self.app.anim.run(("seghv", id(self), j), 140, step, fx="fx_hover")

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            w, h = max(self.winfo_width(), 8), int(self["height"])
            seg = self._seg()
            self.coords(self._bg, *rrect_points(1, 1, w - 1, h - 1, h / 2.6))
            self.itemconfigure(self._bg, fill=pal["field"], outline=pal["border"], width=1)
            x1 = 4 + self.pos * seg
            self.coords(self._pill, *rrect_points(x1, 4, x1 + seg, h - 4, (h - 8) / 2.6))
            self.itemconfigure(self._pill, fill=pal["acc"], outline="")
            for i, t in enumerate(self._tx):
                self.coords(t, 4 + (i + .5) * seg, h / 2)
                near = max(0.0, 1.0 - abs(self.pos - i))
                base = mix(pal["dim"], pal["fg"], self.hv[i])
                self.itemconfigure(t, fill=mix(base, "#ffffff", near))
        except tk.TclError:
            pass


class AnimSlider(AnimMixin, tk.Canvas):
    """Title and value on one line, a filled slider under them."""

    def __init__(self, parent, app, title, lo, hi, step, value, fmt, command=None):
        tk.Canvas.__init__(self, parent, height=50, width=260, highlightthickness=0, bd=0,
                           cursor="hand2")
        self.app, self.lo, self.hi, self.step = app, float(lo), float(hi), float(step)
        self.fmt, self.command = fmt, command
        self.value = float(value)
        self.hv = 0.0
        self.enabled = True
        self._title = self.create_text(2, 3, text=title, anchor="nw", font=app.font)
        self._val = self.create_text(0, 3, anchor="ne", font=app.font_bold)
        self._groove = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._fill = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True)
        self._halo = self.create_oval(0, 0, 0, 0)
        self._knob = self.create_oval(0, 0, 0, 0)
        self.bind("<Enter>", lambda e: self.enabled and self._go("hv", 1.0, 130))
        self.bind("<Leave>", lambda e: self._go("hv", 0.0, 200))
        self.bind("<ButtonPress-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Configure>", lambda e: self._paint())
        app.themed.append(self)
        self.retheme()

    def set(self, v):
        self.value = max(self.lo, min(self.hi, float(v)))
        self._paint()

    def set_enabled(self, flag):
        self.enabled = bool(flag)
        tk.Canvas.configure(self, cursor="hand2" if flag else "arrow")
        self._paint()

    def _x(self, v):
        w = max(self.winfo_width(), 60)
        return 10 + (v - self.lo) / (self.hi - self.lo) * (w - 20)

    def _drag(self, e):
        if not self.enabled:
            return
        w = max(self.winfo_width(), 60)
        f = max(0.0, min(1.0, (e.x - 10) / (w - 20)))
        v = self.lo + f * (self.hi - self.lo)
        v = round((v - self.lo) / self.step) * self.step + self.lo
        v = max(self.lo, min(self.hi, round(v, 6)))
        if v != self.value:
            self.value = v
            self._paint()
            if self.command:
                self.command(v)

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            w = max(self.winfo_width(), 60)
            on = self.enabled
            acc = pal["acc"] if on else pal["border"]
            cy, x = 36, self._x(self.value)
            self.coords(self._val, w - 2, 3)
            self.itemconfigure(self._val, text=self.fmt % self.value,
                               fill=pal["fg"] if on else pal["dim"])
            self.itemconfigure(self._title, fill=pal["fg"] if on else pal["dim"])
            self.coords(self._groove, *rrect_points(8, cy - 3, w - 8, cy + 3, 3))
            self.itemconfigure(self._groove, fill=pal["field"], outline=pal["border"])
            self.coords(self._fill, *rrect_points(8, cy - 3, max(x, 12), cy + 3, 3))
            self.itemconfigure(self._fill, fill=acc, outline="")
            r = 8 + 1.5 * self.hv
            self.coords(self._knob, x - r, cy - r, x + r, cy + r)
            self.itemconfigure(self._knob, fill="#ffffff" if on else pal["dim"],
                               outline=acc, width=2)
            self.coords(self._halo, x - 13, cy - 13, x + 13, cy + 13)
            self.itemconfigure(self._halo, outline=mix(pal["bg"], pal["acc_hi"], self.hv * .5),
                               width=2)
        except tk.TclError:
            pass


class RangeSlider(AnimMixin, tk.Canvas):
    """Two handles: inner deadzone and outer (where output reaches 100 %).
    The track shows NO OUTPUT / OUTPUT RAMP / MAX OUTPUT in three colours."""
    INNER_MAX, MIN_GAP = 70.0, 10.0

    def __init__(self, parent, app, command=None):
        tk.Canvas.__init__(self, parent, height=96, width=260, highlightthickness=0, bd=0,
                           cursor="hand2")
        self.app, self.command = app, command
        self.a, self.b = 10.0, 95.0          # inner, outer in percent
        self.hva = self.hvb = 0.0
        self.grab = None
        self.cv_ids = {}
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "grab", None))
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda e: (self._go("hva", 0.0, 180), self._go("hvb", 0.0, 180)))
        self.bind("<Configure>", lambda e: self._paint())
        app.themed.append(self)
        self.retheme()

    def set(self, inner, outer):
        self.a = max(0.0, min(self.INNER_MAX, float(inner)))
        self.b = max(self.a + self.MIN_GAP, min(100.0, float(outer)))
        self._paint()

    def _x(self, v):
        w = max(self.winfo_width(), 100)
        return 16 + v / 100.0 * (w - 32)

    def _val(self, x):
        w = max(self.winfo_width(), 100)
        return max(0.0, min(100.0, (x - 16) / (w - 32) * 100.0))

    def _nearest(self, x):
        return "a" if abs(x - self._x(self.a)) <= abs(x - self._x(self.b)) else "b"

    def _press(self, e):
        self.grab = self._nearest(e.x)
        self._move(e)

    def _move(self, e):
        if not self.grab:
            return
        v = round(self._val(e.x))
        if self.grab == "a":
            a = max(0.0, min(self.INNER_MAX, min(v, self.b - self.MIN_GAP)))
            b = self.b
        else:
            a = self.a
            b = max(a + self.MIN_GAP, min(100.0, v))
        if (a, b) != (self.a, self.b):
            self.a, self.b = float(a), float(b)
            self._paint()
            if self.command:
                self.command(self.a, self.b)

    def _hover(self, e):
        if self.grab:
            return
        near = self._nearest(e.x)
        for h in ("a", "b"):
            hot = h == near and abs(e.x - self._x(self.a if h == "a" else self.b)) < 18
            self._go("hv" + h, 1.0 if hot else 0.0, 140)

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            self.delete("all")
            w = max(self.winfo_width(), 100)
            xa, xb, x0, x1, ty = self._x(self.a), self._x(self.b), self._x(0), self._x(100), 56
            grey = mix(pal["border"], pal["dim"], .55)
            self.create_line(x0, ty, x1, ty, width=10, fill=grey, capstyle="round")
            self.create_line(xb, ty, x1, ty, width=10, fill=pal["acc_hi"], capstyle="round")
            self.create_line(xa, ty, xb, ty, width=10, fill=pal["acc"], capstyle="butt")
            for x, v, hv in ((xa, self.a, self.hva), (xb, self.b, self.hvb)):
                r = 9 + 1.5 * hv
                self.create_oval(x - r - 4, ty - r - 4, x + r + 4, ty + r + 4, width=2,
                                 outline=mix(pal["bg"], pal["acc_hi"], hv * .5))
                self.create_oval(x - r, ty - r, x + r, ty + r, fill="#ffffff",
                                 outline=pal["acc"], width=2)
                px = max(22, min(w - 22, x))
                self.create_polygon(*rrect_points(px - 20, 8, px + 20, 30, 7), smooth=True,
                                    fill=pal["field"], outline=mix(pal["border"], pal["acc_hi"], hv))
                self.create_text(px, 19, text=str(int(round(v))), fill=pal["acc_hi"],
                                 font=self.app.font_bold)
            lx = 16
            for colour, label in ((grey, "NO OUTPUT"), (pal["acc"], "OUTPUT RAMP"),
                                  (pal["acc_hi"], "MAX OUTPUT")):
                self.create_rectangle(lx, 82, lx + 9, 91, fill=colour, outline="")
                t = self.create_text(lx + 14, 86, text=label, anchor="w", fill=pal["dim"],
                                     font=("Segoe UI", 8))
                lx = self.bbox(t)[2] + 18
        except tk.TclError:
            pass


class TraceView:
    """A scrolling line graph. Its canvas items are created once and only their
    coordinates change each frame, so it stays smooth at 60+ fps."""

    def __init__(self, app, cv, title, fmt):
        self.app, self.cv, self.title, self.fmt = app, cv, title, fmt
        self.sig = None
        self.zero = cv.create_line(0, 0, 0, 0, state="hidden")
        self.marks = [cv.create_line(0, 0, 0, 0, dash=(4, 3), state="hidden") for _ in range(2)]
        self.g2 = cv.create_line(0, 0, 0, 0, width=8, capstyle="round", joinstyle="round",
                                 state="hidden")
        self.g1 = cv.create_line(0, 0, 0, 0, width=5, capstyle="round", joinstyle="round",
                                 state="hidden")
        self.ln = cv.create_line(0, 0, 0, 0, width=2, state="hidden")
        self.txt = cv.create_text(6, 4, anchor="nw")
        self.hl = cv.create_line(0, 0, 0, 0, state="hidden")
        self.hd = cv.create_oval(0, 0, 0, 0, state="hidden")
        self.ht = cv.create_text(0, 0, anchor="ne", state="hidden")

    def _style(self, color):
        pal, cv = self.app.pal, self.cv
        cv.itemconfigure(self.zero, fill=pal["border"])
        for m in self.marks:
            cv.itemconfigure(m, fill=pal["dim"])
        cv.itemconfigure(self.g2, fill=mix(color, pal["field"], .78))
        cv.itemconfigure(self.g1, fill=mix(color, pal["field"], .5))
        cv.itemconfigure(self.ln, fill=color)
        cv.itemconfigure(self.txt, fill=pal["dim"])
        cv.itemconfigure(self.hl, fill=pal["dim"])
        cv.itemconfigure(self.hd, outline=color)
        cv.itemconfigure(self.ht, fill=pal["acc_hi"])

    def update(self, series, lo, hi, color, marks, now, frozen=False, hover_x=None):
        cv, pal = self.cv, self.app.pal
        w, h = max(cv.winfo_width(), 40), max(cv.winfo_height(), 30)
        glow = bool(self.app.cfg["fx_glow"])
        sig = (pal["acc"], pal["field"], color)
        if sig != self.sig:
            self.sig = sig
            self._style(color)
        span = (hi - lo) or 1.0
        scale, base = (h - 6) / span, h - 3

        def Y(v):
            return base - (max(lo, min(hi, v)) - lo) * scale

        k = w / GRAPH_SECONDS
        flat, kept = [], []
        for t, v in series:
            x = w - (now - t) * k
            if x >= -2:
                flat.append(x)
                flat.append(Y(v))
                kept.append((t, v))
        if series and not frozen and flat:        # hold the last value up to "now"
            flat.append(w)
            flat.append(flat[-2])
        shown = len(flat) >= 4
        for item, extra in ((self.g2, glow), (self.g1, glow), (self.ln, True)):
            if shown:
                cv.coords(item, *flat)
            cv.itemconfigure(item, state="normal" if (shown and extra) else "hidden")
        if lo < 0:
            cv.coords(self.zero, 0, Y(0), w, Y(0))
            cv.itemconfigure(self.zero, state="normal")
        else:
            cv.itemconfigure(self.zero, state="hidden")
        for i, m in enumerate(self.marks):
            v = marks[i] if i < len(marks) else 0
            if v and v > 0:
                cv.coords(m, 0, Y(v), w, Y(v))
                cv.itemconfigure(m, state="normal")
            else:
                cv.itemconfigure(m, state="hidden")
        cv.itemconfigure(self.txt, text=f"{self.title}   scale {hi:.0f}")
        if frozen and hover_x is not None and shown:
            pts = list(zip(flat[0::2], flat[1::2]))
            x, y = min(pts, key=lambda p: abs(p[0] - hover_x))
            idx = pts.index((x, y))
            t_val = kept[min(idx, len(kept) - 1)]
            cv.coords(self.hl, x, 0, x, h)
            cv.coords(self.hd, x - 3, y - 3, x + 3, y + 3)
            cv.coords(self.ht, w - 6, 4)
            cv.itemconfigure(self.ht, text=("%.2fs  " % (t_val[0] - now)) + (self.fmt % t_val[1]))
            for it in (self.hl, self.hd, self.ht):
                cv.itemconfigure(it, state="normal")
        else:
            for it in (self.hl, self.hd, self.ht):
                cv.itemconfigure(it, state="hidden")


class StickView:
    """The three Stick-tab previews. Static parts (deadzone shape, snap arms, gate,
    curve) are only rebuilt when a setting changes; each frame only the stick dots,
    their path trails and the curve marker move."""
    C, R, H = 75, 64, 65

    def __init__(self, app, cv_phys, cv_out, cv_curve):
        self.app = app
        self.cvp, self.cvo, self.cvc = cv_phys, cv_out, cv_curve
        self.sig = self.style_sig = None
        mk = lambda cv: [cv.create_line(0, 0, 0, 0, width=w, capstyle="round", joinstyle="round",
                                        state="hidden", tags="dyn") for w in (2, 3, 4)]
        self.trail_p, self.trail_o = mk(cv_phys), mk(cv_out)
        self.halo_p = cv_phys.create_oval(0, 0, 0, 0, width=0, tags="dyn")
        self.dot_p = cv_phys.create_oval(0, 0, 0, 0, width=0, tags="dyn")
        self.halo_o = cv_out.create_oval(0, 0, 0, 0, width=0, tags="dyn")
        self.dot_o = cv_out.create_oval(0, 0, 0, 0, width=0, tags="dyn")
        self.msg = cv_phys.create_text(self.C, 140, text="Press Start", tags="dyn",
                                       state="hidden", font=("Segoe UI", 8))
        self.mark = cv_curve.create_oval(0, 0, 0, 0, width=2, tags="dyn", state="hidden")

    # -- static parts ------------------------------------------------------
    def build(self, p):
        pal = self.app.pal
        c, R, H = self.C, self.R, self.H
        for cv in (self.cvp, self.cvo, self.cvc):
            cv.delete("st")
        cv = self.cvp
        shape, inner = p["shape"], p["inner"] / 100.0
        dead = mix(pal["field"], pal["border"], .8)
        arm = mix(pal["field"], pal["acc"], .12 + .30 * p["magnet"] / 100.0)
        spokes = MAGNET_SPOKES.get(shape, 0)
        if spokes:                                    # snap arms: wedges, drawn first
            half = MAGNET_WIDTH[spokes]
            for i in range(spokes):
                a0 = i * 360.0 / spokes
                pts = [c, c]
                for j in range(9):
                    a = math.radians(a0 - half + 2 * half * j / 8)
                    pts += [c + math.cos(a) * R, c + math.sin(a) * R]
                cv.create_polygon(*pts, fill=arm, outline="", tags="st")
        if shape == "Cross":                          # plus-shaped arms (per-axis deadzones)
            L = math.sqrt(max(0.0, 1 - inner * inner)) * R
            cv.create_rectangle(c - inner * R, c - L, c + inner * R, c + L, fill=dead,
                                outline="", tags="st")
            cv.create_rectangle(c - L, c - inner * R, c + L, c + inner * R, fill=dead,
                                outline="", tags="st")
        elif shape == "Square":
            cv.create_rectangle(c - inner * R, c - inner * R, c + inner * R, c + inner * R,
                                fill=dead, outline="", tags="st")
        else:
            cv.create_oval(c - inner * R, c - inner * R, c + inner * R, c + inner * R,
                           fill=dead, outline="", tags="st")
        cv.create_oval(c - R, c - R, c + R, c + R, outline=pal["fg"], width=2, tags="st")
        cv.tag_lower("st")

        cv = self.cvo                                  # output gate
        square = shape in ("Square", "Cross")
        faint = mix(pal["field"], pal["border"], .9)
        if square:
            cv.create_oval(c - H, c - H, c + H, c + H, outline=faint, dash=(3, 4), tags="st")
            cv.create_rectangle(c - H, c - H, c + H, c + H, outline=pal["fg"], width=2, tags="st")
        else:
            cv.create_rectangle(c - H, c - H, c + H, c + H, outline=faint, dash=(3, 4), tags="st")
            cv.create_oval(c - H, c - H, c + H, c + H, outline=pal["fg"], width=2, tags="st")
        cv.create_line(c - H, c, c + H, c, fill=pal["border"], tags="st")
        cv.create_line(c, c - H, c, c + H, fill=pal["border"], tags="st")
        cv.tag_lower("st")

        cv = self.cvc                                  # response curve
        w, hh, pad = 306, 150, 10
        gx = lambda m: pad + m * (w - 2 * pad)
        gy = lambda v: hh - pad - v * (hh - 2 * pad)
        grid = mix(pal["field"], pal["border"], .5)
        for i in range(5):
            f = i / 4.0
            cv.create_line(gx(f), pad, gx(f), hh - pad, fill=grid, tags="st")
            cv.create_line(pad, gy(f), w - pad, gy(f), fill=grid, tags="st")
        pts = [(gx(0), gy(0))] + [(gx(i / 80.0), gy(stick_response(i / 80.0, p)))
                                  for i in range(1, 81)]
        cv.create_polygon(*([gx(0), gy(0)] + [v for pt in pts for v in pt] + [gx(1), gy(0)]),
                          fill=mix(pal["field"], pal["acc"], .22), outline="", tags="st")
        cv.create_line(gx(0), gy(0), gx(1), gy(1), fill=pal["dim"], dash=(4, 4), tags="st")
        flat = [v for pt in pts for v in pt]
        if self.app.cfg["fx_glow"]:
            cv.create_line(*flat, fill=mix(pal["acc"], pal["field"], .6), width=6,
                           capstyle="round", joinstyle="round", tags="st")
        cv.create_line(*flat, fill=pal["acc"], width=2, tags="st")
        cv.tag_lower("st")

    def _style(self, live):
        pal = self.app.pal
        for tr, base in ((self.trail_p, pal["acc"]), (self.trail_o, pal["acc"] if live else pal["dim"])):
            cv = self.cvp if tr is self.trail_p else self.cvo
            for item, f in zip(tr, (.22, .5, .9)):
                cv.itemconfigure(item, fill=mix(pal["field"], base, f))
        self.cvp.itemconfigure(self.halo_p, fill=mix(pal["field"], pal["acc"], .55))
        self.cvp.itemconfigure(self.dot_p, fill="#ffffff")
        dot = pal["acc"] if live else pal["dim"]
        self.cvo.itemconfigure(self.halo_o, fill=mix(pal["field"], dot, .45))
        self.cvo.itemconfigure(self.dot_o, fill=dot)
        self.cvp.itemconfigure(self.msg, fill=pal["dim"])
        self.cvc.itemconfigure(self.mark, fill="#ffffff", outline=pal["acc"])

    # -- every frame -------------------------------------------------------
    def update(self, p, raw, out, trail, live, running, now):
        pal, cfg = self.app.pal, self.app.cfg
        sig = (p["shape"], p["inner"], p["outer"], p["linear"], p["anti"], p["magnet"],
               pal["acc"], pal["field"], cfg["fx_glow"])
        if sig != self.sig:
            self.sig = sig
            self.build(p)
        ssig = (pal["acc"], pal["field"], live)
        if ssig != self.style_sig:
            self.style_sig = ssig
            self._style(live)
        c, R, H = self.C, self.R, self.H
        px, py = c + raw[0] * R, c + raw[1] * R
        ox, oy = c + out[0] * H, c + out[1] * H
        self.cvp.coords(self.halo_p, px - 9, py - 9, px + 9, py + 9)
        self.cvp.coords(self.dot_p, px - 5, py - 5, px + 5, py + 5)
        self.cvo.coords(self.halo_o, ox - 9, oy - 9, ox + 9, oy + 9)
        self.cvo.coords(self.dot_o, ox - 5, oy - 5, ox + 5, oy + 5)
        self.cvp.itemconfigure(self.msg, state="hidden" if running else "normal")

        # path trails (last half second, three brightness steps)
        cut = now - 0.5
        pts = [e for e in trail if e[0] >= cut]
        for tr, cv, (ix, iy), cx, sc in ((self.trail_p, self.cvp, (1, 2), c, R),
                                         (self.trail_o, self.cvo, (3, 4), c, H)):
            n = len(pts)
            for seg, item in enumerate(tr):
                a, b = (seg * n) // 3, ((seg + 1) * n) // 3 + 1
                part = pts[a:b]
                if len(part) >= 2:
                    flat = []
                    for e in part:
                        flat.append(cx + e[ix] * sc)
                        flat.append(cx + e[iy] * sc)
                    cv.coords(item, *flat)
                    cv.itemconfigure(item, state="normal")
                else:
                    cv.itemconfigure(item, state="hidden")
        m = stick_m(raw[0], raw[1], p)
        if m > 0:
            pad, w, hh = 10, 306, 150
            mx, my = pad + m * (w - 2 * pad), hh - pad - stick_response(m, p) * (hh - 2 * pad)
            self.cvc.coords(self.mark, mx - 5, my - 5, mx + 5, my + 5)
            self.cvc.itemconfigure(self.mark, state="normal")
        else:
            self.cvc.itemconfigure(self.mark, state="hidden")
        for cv in (self.cvp, self.cvo, self.cvc):
            cv.tag_raise("dyn")


class StatusDot(tk.Canvas):
    """Small status light. Pulses while the engine runs, faster while spamming."""
    MODES = ("stopped", "waiting", "idle", "on", "spam", "error")

    def __init__(self, parent, app, pulse=True):
        tk.Canvas.__init__(self, parent, width=26, height=26, bd=0, highlightthickness=0)
        self.app = app
        self.pulse = pulse
        self.mode = "stopped"
        self.phase = 0.0
        self._job = None
        self._ring = self.create_oval(0, 0, 0, 0, width=2)
        self._core = self.create_oval(8, 8, 18, 18, width=0)
        app.themed.append(self)
        self.retheme()

    def colour(self):
        pal = self.app.pal
        return {"stopped": pal["dim"], "waiting": pal["warn"], "idle": pal["acc"],
                "on": pal["good"], "spam": pal["acc_hi"], "error": pal["bad"]}[self.mode]

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self._paint()
        self.refresh()

    def refresh(self):
        pulsing = (self.pulse and self.app.cfg["fx_pulse"]
                   and self.mode not in ("stopped", "error"))
        if pulsing and self._job is None:
            self._job = self.after(33, self._loop)
        elif not pulsing:
            if self._job is not None:
                self.after_cancel(self._job)
                self._job = None
            self.phase = 0.0
            self._paint()

    def _loop(self):
        self._job = None
        period = 0.55 if self.mode == "spam" else 1.7
        self.phase = (self.phase + 0.033 / period) % 1.0
        self._paint()
        self.refresh()

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        self._paint()

    def _paint(self):
        try:
            pal = self.app.pal
            c = self.colour()
            self.itemconfigure(self._core, fill=c)
            if self.pulse and self.app.cfg["fx_pulse"] and self.mode not in ("stopped", "error"):
                r = 5 + self.phase * 8
                self.coords(self._ring, 13 - r, 13 - r, 13 + r, 13 + r)
                self.itemconfigure(self._ring, outline=mix(c, pal["bg"], self.phase), state="normal")
            else:
                self.itemconfigure(self._ring, state="hidden")
        except tk.TclError:
            pass


class AccentLine(tk.Canvas):
    """Thin gradient line under the header. Optionally a light sweeps across it."""
    N = 120

    def __init__(self, parent, app):
        tk.Canvas.__init__(self, parent, height=3, bd=0, highlightthickness=0)
        self.app = app
        self.items, self.base, self.lit = [], [], set()
        self.pos = -1.0
        self.clock = 0.0
        self._job = None
        self.bind("<Configure>", self._layout)
        app.themed.append(self)

    def _layout(self, _e=None):
        w = max(self.winfo_width(), 2)
        self.delete("all")
        self.items = []
        sw = w / self.N
        for i in range(self.N):
            self.items.append(self.create_rectangle(i * sw, 0, (i + 1) * sw + 1, 3,
                                                    width=0, fill="#000000"))
        self._colours()

    def _colours(self):
        pal = self.app.pal
        self.base = [mix(pal["acc"], pal["alt"], i / (self.N - 1)) for i in range(self.N)]
        for it, c in zip(self.items, self.base):
            self.itemconfigure(it, fill=c)
        self.lit = set()

    def retheme(self):
        tk.Canvas.configure(self, bg=self.app.pal["bg"])
        if self.items:
            self._colours()

    def refresh(self):
        if self.app.cfg["fx_shimmer"] and self._job is None:
            self._job = self.after(33, self._loop)
        elif not self.app.cfg["fx_shimmer"]:
            if self._job is not None:
                self.after_cancel(self._job)
                self._job = None
            self.pos = -1.0
            self._draw_glow()

    def sweep_once(self):
        self.clock = 0.0
        if self._job is None:
            self._job = self.after(33, self._loop)

    def _loop(self):
        self._job = None
        self.clock += 0.033
        cycle = self.clock % 4.2
        self.pos = -0.15 + cycle / 1.5 * 1.3 if cycle < 1.5 else -1.0
        self._draw_glow()
        if self.app.cfg["fx_shimmer"] or self.clock < 1.6:
            self._job = self.after(33, self._loop)

    def _draw_glow(self):
        if not self.items:
            return
        new = set()
        try:
            for i in range(self.N):
                d = (i / (self.N - 1) - self.pos) / 0.09
                b = max(0.0, 1 - abs(d)) ** 2 * .8
                if b > 0.01:
                    new.add(i)
                    self.itemconfigure(self.items[i], fill=mix(self.base[i], "#ffffff", b))
            for i in self.lit - new:
                self.itemconfigure(self.items[i], fill=self.base[i])
        except tk.TclError:
            return
        self.lit = new

# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.resizable(False, False)

        self.cfg = load_settings()
        self.log_q = queue.Queue()
        self.cmd_q = queue.Queue()
        self.state = {"running": False, "mode_on": False, "spam": False, "error": False,
                      "waiting": False, "speed": 0.0, "accel": 0.0,
                      "peak_speed": 0.0, "peak_accel": 0.0,
                      "trace": collections.deque(maxlen=1000),
                      "calibrating": False, "cal_events": [],
                      "rec_cmd": None, "rec_active": False, "rec_info": "",
                      "play": None, "cmd_mode_toggle": False, "cmd_profile_next": False,
                      "l_raw": (0.0, 0.0), "r_raw": (0.0, 0.0),
                      "l_out": (0.0, 0.0), "r_out": (0.0, 0.0), "pad_name": "",
                      "strace_l": collections.deque(maxlen=300),
                      "strace_r": collections.deque(maxlen=300)}
        self.engine = None
        self.shell = None
        self._shell_job = None
        self._last_tip = ""
        self._tip_at = 0.0

        self.vars = {}
        self.toggles = {}
        self.dir_vars = {}
        self.tk_widgets = []   # plain tk widgets that need manual recolouring
        self.combos = []
        self.canvases = []
        self.themed = []       # custom widgets with a retheme() method
        self._inputs = []      # ttk inputs with an animated border
        self._imgs = []        # keep PhotoImages alive
        self.pal = {}
        self.hh_devices = []
        self.hh_state = {"cloak": None, "hidden": 0}
        self.sp_side = "Left"
        self._curve_custom = False
        self._badge_text = ""
        self._hi_s, self._hi_a = 12.0, 300.0
        self._frames = 0
        self._next_frame = time.perf_counter()
        self.profiles = load_profiles()

        self.frozen = False
        self.frozen_data = []
        self.frozen_now = 0.0
        self.hover_x = None

        self.cal_active = False
        self.cal_result = None
        self._bar_val = 0.0

        self._hue_job = None
        self._loading_preset = False

        self.font = ("Segoe UI", 9)
        self.font_bold = ("Segoe UI", 9, "bold")
        self.anim = Animator(self)
        self.style = ttk.Style(self)
        self.style.theme_use("clam")
        self.make_palette()
        self.setup_icon()
        if self.cfg["fx_intro"]:
            try:
                self.attributes("-alpha", 0.0)   # invisible until the intro plays
            except tk.TclError:
                pass

        self.build_ui()
        self.apply_theme()
        self.tabs.fit()
        self.refresh_stick_ui()
        self.refresh_profiles()
        self.update_title()
        self.update_anim_info()
        self.hh_refresh()
        self.restart_shell()
        self.bind("<Unmap>", self.on_unmap)
        self.after(30, self.play_intro)
        self.after(2500, self._ensure_visible)
        self.after(100, self.poll)
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)      # 1 ms timers: steady 60+ fps
        except Exception:
            pass
        self._next_frame = time.perf_counter()
        self.after(20, self.render_loop)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # -- icon / branding ----------------------------------------------------

    def setup_icon(self):
        ico = asset("kon_altz.ico")
        try:
            if ico and os.name == "nt":
                self.iconbitmap(ico)
            else:
                imgs = [tk.PhotoImage(file=p) for p in
                        (asset("logo_32.png"), asset("logo_64.png"), asset("logo_256.png")) if p]
                if imgs:
                    self._imgs += imgs
                    self.iconphoto(True, *imgs)
        except Exception:
            pass

    def _ensure_visible(self):
        try:
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def play_intro(self):
        self.tabs.fit()

        def step(p):
            self.attributes("-alpha", max(0.0, min(1.0, p)))

        try:
            self.attributes("-alpha", 0.0 if self.cfg["fx_intro"] else 1.0)
            self.anim.run(("intro",), 480, step, fx="fx_intro", done=self._ensure_visible)
        except tk.TclError:
            return
        self.tabs.replay()
        self.accent.sweep_once()

    # -- UI construction ----------------------------------------------------

    def btn(self, parent, text, command, primary=False, height=32):
        return AnimButton(parent, self, text, command, height=height, primary=primary)

    def build_ui(self):
        # header: logo, title, brand
        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        logo = asset("logo_40.png")
        if logo:
            img = tk.PhotoImage(file=logo)
            self._imgs.append(img)
            ttk.Label(head, image=img).pack(side="left", padx=(0, 10))
        titles = ttk.Frame(head)
        titles.pack(side="left")
        self.title_lbl = ttk.Label(titles, text=APP_NAME, style="Title.TLabel")
        self.title_lbl.pack(anchor="w")
        ttk.Label(titles, text=BRAND, style="Brand.TLabel").pack(anchor="w")
        badge = ttk.Frame(head)
        badge.pack(side="right")
        brow = ttk.Frame(badge)
        brow.pack(anchor="e")
        self.badge_dot = StatusDot(brow, self, pulse=False)
        self.badge_dot.pack(side="left")
        self.badge_lbl = ttk.Label(brow, text="Controller: engine stopped")
        self.badge_lbl.pack(side="left", padx=(2, 0))
        self.head_info = ttk.Label(badge, text="", style="Brand.TLabel")
        self.head_info.pack(anchor="e")

        self.accent = AccentLine(self, self)
        self.accent.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 6))

        self.tabs = TabBar(self, self)
        self.tabs.grid(row=2, column=0, padx=10, pady=(0, 4))
        tab_set = self.tabs.new_page("Settings")
        self.tab_stick = self.tabs.new_page("Stick")
        self.tab_motion = self.tabs.new_page("Motion")
        tab_learn = self.tabs.new_page("Learning")
        tab_extra = self.tabs.new_page("Extras")
        tab_anim = self.tabs.new_page("Animations")
        tab_hh = self.tabs.new_page("HidHide")

        self.build_settings_tab(tab_set)
        self.build_stick_tab(self.tab_stick)
        self.build_motion_tab(self.tab_motion)
        self.build_learning_tab(tab_learn)
        self.build_extras_tab(tab_extra)
        self.build_anim_tab(tab_anim)
        self.build_hidhide_tab(tab_hh)
        self.tabs.finalize()

        btns = ttk.Frame(self)
        btns.grid(row=3, column=0, sticky="ew", padx=10, pady=4)
        self.start_btn = self.btn(btns, "Start", self.toggle_engine, primary=True, height=36)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=2)
        self.btn(btns, "Save", self.save, height=36).pack(
            side="left", expand=True, fill="x", padx=2)
        self.btn(btns, "Reset to defaults", self.reset, height=36).pack(
            side="left", expand=True, fill="x", padx=2)

        st = ttk.LabelFrame(self, text="Status")
        st.grid(row=4, column=0, sticky="ew", padx=10, pady=(4, 12))
        srow = ttk.Frame(st)
        srow.pack(fill="x", padx=8, pady=(4, 2))
        self.dot = StatusDot(srow, self)
        self.dot.pack(side="left")
        self.status_lbl = ttk.Label(srow, text="Stopped")
        self.status_lbl.pack(side="left", padx=(4, 0))

        self.log_box = tk.Text(st, height=8, width=10, state="disabled",
                               relief="flat", highlightthickness=1, font=self.font)
        self.log_box.pack(padx=8, pady=(0, 4), fill="x")
        self.log_box.tag_configure("fresh")
        self.tk_widgets.append(self.log_box)
        self.btn(st, "Clear log", self.clear_log, height=28).pack(
            anchor="e", padx=8, pady=(0, 8))

    # -- small widget helpers (grid rows inside a LabelFrame) ---------------

    def _fancy(self, widget, base):
        """Give a ttk input a border that fades to the accent on hover and focus."""
        rec = {"w": widget, "name": f"A{len(self._inputs)}.{base}", "hv": 0.0, "fc": False}
        self._inputs.append(rec)
        widget.configure(style=rec["name"])

        def go(target):
            start = rec["hv"]

            def step(p):
                rec["hv"] = max(0.0, min(1.0, start + (target - start) * p))
                self._paint_input(rec)

            self.anim.run(("input", rec["name"]), 140, step, fx="fx_hover")

        def focus(flag):
            rec["fc"] = flag
            self._paint_input(rec)

        widget.bind("<Enter>", lambda e: go(1.0), add="+")
        widget.bind("<Leave>", lambda e: go(0.0), add="+")
        widget.bind("<FocusIn>", lambda e: focus(True), add="+")
        widget.bind("<FocusOut>", lambda e: focus(False), add="+")
        self._paint_input(rec)

    def _paint_input(self, rec):
        pal = self.pal
        if not pal:
            return
        c = mix(pal["border"], pal["acc_hi"], max(rec["hv"] * .75, 1.0 if rec["fc"] else 0.0))
        try:
            self.style.configure(rec["name"], bordercolor=c, lightcolor=c, darkcolor=c)
        except tk.TclError:
            pass

    def _label(self, frm, row, key):
        ttk.Label(frm, text=LABELS[key]).grid(row=row, column=0, sticky="w", padx=8, pady=4)

    def _combo(self, frm, row, key, values):
        self._label(frm, row, key)
        v = tk.StringVar(value=str(self.cfg[key]))
        cb = ttk.Combobox(frm, textvariable=v, values=values, state="readonly", width=24)
        cb.grid(row=row, column=1, sticky="ew", padx=8, pady=4)
        v.trace_add("write", lambda *_: self.apply(key, v.get()))
        self.vars[key] = v
        self.combos.append(cb)
        self._fancy(cb, "TCombobox")

    def _spin(self, frm, row, key, lo, hi, step, cast, fmt=None):
        self._label(frm, row, key)
        v = tk.StringVar(value=str(self.cfg[key]))
        sp = ttk.Spinbox(frm, from_=lo, to=hi, increment=step,
                         textvariable=v, width=26, format=fmt or "")
        sp.grid(row=row, column=1, sticky="ew", padx=8, pady=4)
        v.trace_add("write", lambda *_: self.apply(key, v.get(), cast, lo, hi))
        self.vars[key] = v
        self._fancy(sp, "TSpinbox")

    def _check(self, frm, row, key):
        self._label(frm, row, key)
        v = tk.BooleanVar(value=bool(self.cfg[key]))
        tg = AnimToggle(frm, self, v, command=lambda: self.apply(key, v.get()))
        tg.grid(row=row, column=1, sticky="w", padx=8, pady=4)
        self.vars[key] = v
        self.toggles[key] = tg

    # -- tabs ---------------------------------------------------------------

    def build_settings_tab(self, tab):
        pad = {"padx": 8, "pady": 4}
        frm = ttk.LabelFrame(tab, text="Settings")
        frm.pack(fill="x", padx=6, pady=6)

        ttk.Label(frm, text=LABELS["stick_directions"]).grid(row=0, column=0, sticky="w", **pad)
        box = ttk.Frame(frm)
        box.grid(row=0, column=1, sticky="w", **pad)
        for r, cells in enumerate(DIRECTION_GRID):
            for c, name in enumerate(cells):
                if name is None:
                    ttk.Label(box, text="(stick)").grid(row=r, column=c, padx=6, pady=2)
                    continue
                v = tk.BooleanVar(value=name in self.cfg["stick_directions"])
                AnimCheck(box, self, name, v, command=self.update_directions
                          ).grid(row=r, column=c, sticky="w", padx=4, pady=1)
                self.dir_vars[name] = v

        self._spin(frm, 1, "stick_threshold", 0.05, 0.95, 0.05, float, "%.2f")
        self._spin(frm, 2, "spam_interval_ms", 1, 500, 1, float, "%.0f")
        self._spin(frm, 3, "press_duration_ms", 1, 200, 1, float, "%.0f")
        self._combo(frm, 4, "toggle_button", list(PHYSICAL_BUTTONS.keys()))
        self._combo(frm, 5, "activation_mode", ACTIVATION_MODES)
        self._combo(frm, 6, "jump_button", JUMP_BUTTONS)
        self._check(frm, 7, "start_with_mode_on")

    def build_motion_tab(self, tab):
        live = ttk.LabelFrame(tab, text="Live stick motion (units: stick widths per second)")
        live.pack(fill="x", padx=6, pady=(6, 3))

        info = ttk.Frame(live)
        info.pack(fill="x", padx=8, pady=(6, 2))
        self.lbl_speed = ttk.Label(info, text="Speed: 0.0", width=18)
        self.lbl_accel = ttk.Label(info, text="Accel: 0", width=18)
        self.lbl_peaks = ttk.Label(info, text="Peak: 0.0  /  0")
        self.lbl_speed.grid(row=0, column=0, sticky="w")
        self.lbl_accel.grid(row=0, column=1, sticky="w")
        self.lbl_peaks.grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.btn(info, "Reset peaks", self.reset_peaks, height=28).grid(
            row=0, column=3, padx=(12, 0))

        self.cv_speed = tk.Canvas(live, width=540, height=75, highlightthickness=1)
        self.cv_accel = tk.Canvas(live, width=540, height=75, highlightthickness=1)
        self.cv_speed.pack(padx=8, pady=(4, 2))
        self.cv_accel.pack(padx=8, pady=(2, 4))
        self.canvases += [self.cv_speed, self.cv_accel]
        self.view_speed = TraceView(self, self.cv_speed, "Speed", "%.1f")
        self.view_accel = TraceView(self, self.cv_accel, "Acceleration", "%.0f")
        for cv in (self.cv_speed, self.cv_accel):
            cv.bind("<Motion>", lambda e: setattr(self, "hover_x", e.x))
            cv.bind("<Leave>", lambda e: setattr(self, "hover_x", None))

        tools = ttk.Frame(live)
        tools.pack(fill="x", padx=8, pady=(0, 8))
        self.freeze_btn = self.btn(tools, "Freeze graphs", self.toggle_freeze, height=28)
        self.freeze_btn.pack(side="left", padx=(0, 4))
        self.rec_btn = self.btn(tools, "Record CSV", self.toggle_record, height=28)
        self.rec_btn.pack(side="left", padx=4)
        self.btn(tools, "Open folder", self.open_recordings, height=28).pack(
            side="left", padx=4)
        self.rec_lbl = ttk.Label(tools, text="")
        self.rec_lbl.pack(side="left", padx=8)

        box = ttk.LabelFrame(tab, text="Motion response")
        box.pack(fill="x", padx=6, pady=(3, 6))
        self._spin(box, 0, "flick_speed", 0, 30, 0.5, float, "%.1f")
        self._spin(box, 1, "flick_accel", 0, 5000, 50, float, "%.0f")
        self._spin(box, 2, "motion_window_ms", 10, 60, 1, float, "%.0f")
        self._combo(box, 3, "motion_mode", MOTION_MODES)
        self._spin(box, 4, "motion_speed", 0.5, 30, 0.5, float, "%.1f")
        self._spin(box, 5, "slow_interval_ms", 1, 500, 1, float, "%.0f")

    def build_learning_tab(self, tab):
        cal = ttk.LabelFrame(tab, text="Calibration wizard")
        cal.pack(fill="x", padx=6, pady=(6, 3))
        ttk.Label(
            cal, justify="left", wraplength=540,
            text=(f"Flick the stick outward hard, {CAL_FLICKS} times, the way you want the "
                  "spam to trigger. The wizard sets Flick speed and Flick acceleration from "
                  "your weakest flick. Spam is paused while it runs, and it starts the "
                  "engine if it isn't running.")
        ).pack(anchor="w", padx=8, pady=(6, 2))
        self.cal_step = ttk.Label(cal, text="Press Start calibration.")
        self.cal_step.pack(anchor="w", padx=8, pady=2)
        self.cal_bar = ttk.Progressbar(cal, maximum=CAL_FLICKS, length=300)
        self.cal_bar.pack(anchor="w", padx=8, pady=2)
        self.cal_text = ttk.Label(cal, text="", justify="left")
        self.cal_text.pack(anchor="w", padx=8, pady=2)

        mrow = ttk.Frame(cal)
        mrow.pack(fill="x", pady=2)
        self._spin(mrow, 0, "cal_margin_pct", 30, 95, 5, float, "%.0f")

        b = ttk.Frame(cal)
        b.pack(fill="x", padx=8, pady=(2, 8))
        self.btn(b, "Start calibration", self.cal_start).pack(
            side="left", expand=True, fill="x", padx=2)
        self.btn(b, "Cancel", self.cal_cancel).pack(
            side="left", expand=True, fill="x", padx=2)
        self.cal_apply_btn = self.btn(b, "Apply results", self.cal_apply)
        self.cal_apply_btn.config(state="disabled")
        self.cal_apply_btn.pack(side="left", expand=True, fill="x", padx=2)

        prof = ttk.LabelFrame(tab, text="Profiles")
        prof.pack(fill="x", padx=6, pady=(3, 6))
        ttk.Label(prof, text="Profile name").grid(row=0, column=0, sticky="w", padx=8, pady=4)
        self.prof_var = tk.StringVar(value=self.cfg["active_profile"])
        self.prof_cb = ttk.Combobox(prof, textvariable=self.prof_var, width=24)
        self.prof_cb.grid(row=0, column=1, sticky="ew", padx=8, pady=4)
        self.combos.append(self.prof_cb)
        self._fancy(self.prof_cb, "TCombobox")

        pb = ttk.Frame(prof)
        pb.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=2)
        self.btn(pb, "Save current as profile", self.profile_save).pack(
            side="left", expand=True, fill="x", padx=2)
        self.btn(pb, "Load", self.profile_load).pack(
            side="left", expand=True, fill="x", padx=2)
        self.btn(pb, "Delete", self.profile_delete).pack(
            side="left", expand=True, fill="x", padx=2)

        self._combo(prof, 2, "profile_button", PROFILE_BUTTONS)
        self.prof_info = ttk.Label(prof, justify="left", wraplength=540, text="")
        self.prof_info.grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(2, 8))

    def build_extras_tab(self, tab):
        snd = ttk.LabelFrame(tab, text="Sound cue")
        snd.pack(fill="x", padx=6, pady=(6, 3))
        self._check(snd, 0, "sound_enabled")
        self._spin(snd, 1, "sound_volume", 0, 100, 5, float, "%.0f")
        self.btn(snd, "Test sound", self.test_sound, height=28).grid(
            row=2, column=1, sticky="w", padx=8, pady=(2, 8))
        ttk.Label(snd, justify="left", wraplength=540,
                  text="Plays your \u201chuss huss huss\u201d clip when the mode turns ON, a "
                       "lower, slower version when it turns OFF, and a single huss for "
                       "calibration flicks and profile switches. Never louder than half "
                       "of full scale."
                  ).grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))

        sh = ttk.LabelFrame(tab, text="Hotkey and tray")
        sh.pack(fill="x", padx=6, pady=(3, 6))
        self._combo(sh, 0, "hotkey", HOTKEYS)
        self._combo(sh, 1, "hotkey_action", HOTKEY_ACTIONS)
        self._check(sh, 2, "tray_icon")
        ttk.Label(sh, justify="left", wraplength=540,
                  text="The hotkey works even when another window is in front. With the tray "
                       "icon on, minimising the window hides it in the system tray: click "
                       "the icon to bring it back, right-click for a menu."
                  ).grid(row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))

    def build_anim_tab(self, tab):
        left = ttk.Frame(tab)
        left.pack(side="left", fill="both", expand=True, padx=(8, 4), pady=8)
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True, padx=(4, 8), pady=8)

        box = ttk.LabelFrame(left, text="Animation preset")
        box.pack(fill="x")
        self._combo(box, 0, "anim_preset", list(ANIM_PRESETS) + ["Custom"])
        self.anim_info = ttk.Label(box, justify="left", wraplength=330, text="")
        self.anim_info.grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        bb = ttk.Frame(box)
        bb.grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))
        self.btn(bb, "Replay intro", self.play_intro, height=28).pack(side="left", padx=(0, 4))
        self.btn(bb, "Reset animations", self.reset_anim, height=28).pack(side="left", padx=4)

        feel = ttk.LabelFrame(left, text="Feel")
        feel.pack(fill="x", pady=(8, 0))
        self._spin(feel, 0, "anim_speed", 0.25, 3.0, 0.25, float, "%.2f")
        self._combo(feel, 1, "anim_ease", EASE_NAMES)
        self._combo(feel, 2, "ui_fps", ["30", "60", "120"])

        col = ttk.LabelFrame(left, text="Colour")
        col.pack(fill="x", pady=(8, 0))
        ttk.Label(col, text="UI colour (hue)").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        self.hue_var = tk.DoubleVar(value=float(self.cfg["ui_hue"]))
        ttk.Scale(col, from_=0, to=359, orient="horizontal", length=150,
                  variable=self.hue_var, command=self.on_hue_drag
                  ).grid(row=0, column=1, padx=8, pady=8)
        self.hue_lbl = ttk.Label(col, text=str(int(self.cfg["ui_hue"])), width=4)
        self.hue_lbl.grid(row=0, column=2, padx=2)
        self.swatch = tk.Frame(col, width=28, height=18)
        self.swatch.grid(row=0, column=3, padx=(2, 8))
        self.btn(col, "Reset colour", self.reset_hue, height=28).grid(
            row=1, column=0, columnspan=4, sticky="w", padx=8, pady=(0, 8))

        fx = ttk.LabelFrame(right, text="Effects")
        fx.pack(fill="x")
        for i, key in enumerate(FX_KEYS):
            self._check(fx, i, key)

    # -- Stick tab: deadzone shape, curve, anti-deadzone, snap arms, sensitivity ---

    def build_stick_tab(self, tab):
        left = ttk.Frame(tab)
        left.pack(side="left", fill="y", padx=(8, 4), pady=8)
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True, padx=(4, 8), pady=8)

        # ---- left: live previews, curve graph, presets
        pv = ttk.Frame(left)
        pv.pack(anchor="w")
        self.cv_phys = tk.Canvas(pv, width=150, height=150, highlightthickness=1)
        self.cv_out = tk.Canvas(pv, width=150, height=150, highlightthickness=1)
        self.cv_phys.grid(row=0, column=0, padx=(0, 6))
        self.cv_out.grid(row=0, column=1)
        self.lbl_phys = ttk.Label(pv, text="Physical position  0 %", style="Brand.TLabel")
        self.lbl_outp = ttk.Label(pv, text="Output  0 %", style="Brand.TLabel")
        self.lbl_phys.grid(row=1, column=0, pady=(3, 6))
        self.lbl_outp.grid(row=1, column=1, pady=(3, 6))
        self.cv_curve = tk.Canvas(left, width=306, height=150, highlightthickness=1)
        self.cv_curve.pack(anchor="w")
        ttk.Label(left, text="Response curve (from the end of the deadzone to max output)",
                  style="Brand.TLabel", wraplength=300, justify="left").pack(anchor="w", pady=(3, 6))
        self.canvases += [self.cv_phys, self.cv_out, self.cv_curve]
        self.stick_view = StickView(self, self.cv_phys, self.cv_out, self.cv_curve)

        ttk.Label(left, text="Preset").pack(anchor="w")
        self.sp_preset_var = tk.StringVar(value=list(STICK_PRESETS)[1])
        pc = ttk.Combobox(left, textvariable=self.sp_preset_var, values=list(STICK_PRESETS),
                          state="readonly", width=32)
        pc.pack(anchor="w", pady=(2, 4), fill="x")
        self.combos.append(pc)
        self._fancy(pc, "TCombobox")
        pb = ttk.Frame(left)
        pb.pack(fill="x")
        self.btn(pb, "Apply preset", self.sp_preset_apply, height=28).pack(
            side="left", expand=True, fill="x", padx=(0, 3))
        self.btn(pb, "Reset stick", self.sp_reset, height=28).pack(
            side="left", expand=True, fill="x", padx=(3, 0))
        self.sp_info = ttk.Label(left, wraplength=300, justify="left", text="")
        self.sp_info.pack(anchor="w", pady=(8, 0))
        self.sp_hint = ttk.Label(left, style="Brand.TLabel", wraplength=300, justify="left",
                                 text="")
        self.sp_hint.pack(anchor="w", pady=(6, 0))

        # ---- right: controls
        top = ttk.Frame(right)
        top.pack(fill="x", pady=(0, 6))
        v = tk.BooleanVar(value=bool(self.cfg["sp_enabled"]))
        tg = AnimToggle(top, self, v, command=lambda: self.apply("sp_enabled", v.get()))
        tg.pack(side="left")
        self.vars["sp_enabled"], self.toggles["sp_enabled"] = v, tg
        ttk.Label(top, text="Stick processing", font=self.font_bold).pack(side="left", padx=(8, 8))
        self.sp_state = ttk.Label(top, text="")
        self.sp_state.pack(side="left")

        ttk.Label(right, text="Deadzone shape", font=self.font_bold).pack(anchor="w")
        self.seg_shape = Segmented(right, self, SHAPES, command=lambda v: self.sp_edit(shape=v))
        self.seg_shape.pack(fill="x", pady=(3, 6))

        hdr = ttk.Frame(right)
        hdr.pack(fill="x")
        self.sp_title = ttk.Label(hdr, text="Deadzone", font=self.font_bold)
        self.sp_title.pack(side="left")
        self.seg_side = Segmented(hdr, self, ["Left", "Right"], command=self.sp_set_side,
                                  height=28)
        self.seg_side.pack(side="right")
        self.rng = RangeSlider(right, self, command=lambda a, b: self.sp_edit(inner=a, outer=b))
        self.rng.pack(fill="x", pady=(0, 2))

        ttk.Label(right, text="Response curve", font=self.font_bold).pack(anchor="w")
        self.seg_curve = Segmented(right, self, ["Relaxed", "Linear", "Aggressive", "Custom"],
                                   command=self.sp_curve_preset)
        self.seg_curve.pack(fill="x", pady=(3, 0))
        self.sl_lin = AnimSlider(right, self, "Linearity", -10, 10, 0.5, 0, "%+.1f",
                                 command=self.sp_linearity)
        self.sl_lin.pack(fill="x")
        self.sl_anti = AnimSlider(right, self, "Anti-deadzone", 0, 0.6, 0.01, 0, "%.2f",
                                  command=lambda v: self.sp_edit(anti=v))
        self.sl_anti.pack(fill="x")
        self.sl_mag = AnimSlider(right, self, "Snap strength (Hybrid, Star)", 0, 100,
                                 5, 100, "%d %%", command=lambda v: self.sp_edit(magnet=v))
        self.sl_mag.pack(fill="x")
        self.sl_sens = AnimSlider(right, self, "Sensitivity", 0.5, 3.0, 0.05, 1.0, "x%.2f",
                                  command=lambda v: self.sp_edit(sens=v))
        self.sl_sens.pack(fill="x")

        tgl = ttk.Frame(right)
        tgl.pack(fill="x", pady=(4, 0))
        for i, key in enumerate(("sp_apply_left", "sp_apply_right", "sp_link")):
            self._inline_toggle(tgl, key, i // 2, i % 2)

    def _inline_toggle(self, parent, key, row, col):
        v = tk.BooleanVar(value=bool(self.cfg[key]))
        cell = ttk.Frame(parent)
        cell.grid(row=row, column=col, sticky="w", padx=(0, 18), pady=3)
        tg = AnimToggle(cell, self, v, command=lambda: self.apply(key, v.get()))
        tg.pack(side="left")
        ttk.Label(cell, text=LABELS[key]).pack(side="left", padx=(6, 0))
        self.vars[key] = v
        self.toggles[key] = tg

    def sp_params(self):
        """Settings of the stick being edited (right follows left while linked)."""
        if self.sp_side == "Right" and not self.cfg["sp_link"]:
            return self.cfg["sp_right"]
        return self.cfg["sp_left"]

    def sp_turn_on(self):
        """Touching any stick control means you want it: switch processing on."""
        if not self.cfg["sp_enabled"]:
            self.cfg["sp_enabled"] = True
            self.vars["sp_enabled"].set(True)
            self.write_log("Stick processing turned on.")

    def sp_edit(self, **changes):
        self.sp_turn_on()
        if self.sp_side == "Right" and self.cfg["sp_link"]:
            # editing the right stick gives it its own settings (copied from the left)
            self.cfg["sp_right"] = dict(self.cfg["sp_left"])
            self.cfg["sp_link"] = False
            self.vars["sp_link"].set(False)
            self.write_log("Right stick now has its own settings.")
        key = "sp_left" if self.sp_side == "Left" else "sp_right"
        self.cfg[key] = clean_stick({**self.cfg[key], **changes})   # engine reads this live
        self.refresh_stick_ui()

    def sp_set_side(self, name):
        self.sp_side = name
        self._curve_custom = False
        self.refresh_stick_ui()

    def sp_curve_preset(self, name):
        values = {"Relaxed": -4.0, "Linear": 0.0, "Aggressive": 4.0}
        self._curve_custom = name == "Custom"
        if name in values:
            self.sp_edit(linear=values[name])
        else:
            self.refresh_stick_ui()

    def sp_linearity(self, v):
        self._curve_custom = True
        self.sp_edit(linear=v)

    def sp_preset_apply(self):
        preset = STICK_PRESETS.get(self.sp_preset_var.get())
        if not preset:
            return
        self.sp_turn_on()
        if self.cfg["sp_link"] or self.sp_side == "Left":
            self.cfg["sp_left"] = clean_stick(preset)
        else:
            self.cfg["sp_right"] = clean_stick(preset)
        self._curve_custom = False
        self.write_log(f"Stick preset: {self.sp_preset_var.get()}")
        self.refresh_stick_ui()

    def sp_reset(self):
        for key in STICK_KEYS:
            d = DEFAULTS[key]
            self.cfg[key] = dict(d) if isinstance(d, dict) else d
        self._curve_custom = False
        self.write_log("Stick settings reset.")
        self.refresh_stick_ui()

    def refresh_stick_ui(self):
        if not hasattr(self, "seg_shape"):
            return
        p = self.sp_params()
        self.seg_shape.set(p["shape"])
        self.rng.set(p["inner"], p["outer"])
        names = {-4.0: "Relaxed", 0.0: "Linear", 4.0: "Aggressive"}
        lin = p["linear"]
        self.seg_curve.set("Custom" if self._curve_custom or lin not in names else names[lin])
        self.sl_lin.set(lin)
        self.sl_anti.set(p["anti"])
        self.sl_mag.set(p["magnet"])
        self.sl_mag.set_enabled(p["shape"] in MAGNET_SPOKES)
        self.sl_sens.set(p["sens"])
        linked = self.sp_side == "Right" and self.cfg["sp_link"]
        self.sp_title.config(text=f"Deadzone  -  {self.sp_side} stick" +
                             ("  (same as left)" if linked else ""))
        for key in ("sp_enabled", "sp_apply_left", "sp_apply_right", "sp_link"):
            self.vars[key].set(bool(self.cfg[key]))
        self.sp_info.config(text=SHAPE_INFO[p["shape"]])
        self.update_stick_hint()

    def update_badge(self):
        """Header: controller name with a dot. Green = read and hidden from the game."""
        st = self.state
        if not st["running"]:
            mode, text = "stopped", "Controller: engine stopped"
        elif st["waiting"]:
            mode, text = "waiting", "Waiting for controller..."
        else:
            name = st.get("pad_name") or "controller"
            hidden = self.hh_state["cloak"] is True and self.hh_state["hidden"] > 0
            mode = "on" if hidden else "waiting"
            text = f"Controller: {name}" + ("" if hidden else "  (not hidden)")
        self.badge_dot.set_mode(mode)
        if text != self._badge_text:
            self._badge_text = text
            self.badge_lbl.config(text=text)

    def update_stick_hint(self):
        on = self.cfg["sp_enabled"]
        self.sp_state.config(
            text="ON - the game gets the processed stick" if on
            else "OFF - the stick passes straight through",
            foreground=self.pal["good"] if on else self.pal["dim"])
        if not on:
            text = "Change any control and processing turns on by itself."
        else:
            hh = self.hh_state
            if hh["cloak"] is True and hh["hidden"] > 0:
                text = "HidHide is hiding your real controller, so the game only sees the processed one."
            else:
                text = ("Hide your real controller in the HidHide tab, otherwise the game also "
                        "sees the unprocessed one.")
        self.sp_hint.config(text=text)

    def update_stick_labels(self):
        st = self.state
        left = self.sp_side == "Left"
        raw, out = (st["l_raw"], st["l_out"]) if left else (st["r_raw"], st["r_out"])
        self.lbl_phys.config(text="Physical position  %d %%" % min(100, round(math.hypot(*raw) * 100)))
        self.lbl_outp.config(text="Output  %d %%" % min(100, round(math.hypot(*out) * 100)))

    # -- fast render loop: stick previews and live graphs ----------------------

    def render_loop(self):
        t0 = time.perf_counter()
        try:
            if self.winfo_viewable():
                page = self.tabs.current_page
                if page is self.tab_stick:
                    self.render_stick(t0)
                elif page is self.tab_motion:
                    self.render_motion(t0)
                self._frames += 1
        except tk.TclError:
            pass
        try:
            fps = max(10, min(240, int(float(self.cfg["ui_fps"]))))
        except (TypeError, ValueError):
            fps = 60
        self._next_frame += 1.0 / fps
        now = time.perf_counter()
        if self._next_frame < now:
            self._next_frame = now           # fell behind: don't try to catch up
        self.after(max(1, int((self._next_frame - now) * 1000)), self.render_loop)

    def render_stick(self, now):
        st, cfg = self.state, self.cfg
        left = self.sp_side == "Left"
        raw, out = (st["l_raw"], st["l_out"]) if left else (st["r_raw"], st["r_out"])
        try:
            trail = list(st["strace_l" if left else "strace_r"])
        except RuntimeError:
            trail = []
        live = bool(cfg["sp_enabled"] and cfg["sp_apply_left" if left else "sp_apply_right"])
        self.stick_view.update(self.sp_params(), raw, out, trail, live,
                               st["running"] and not st["waiting"], now)

    def render_motion(self, now):
        st = self.state
        if self.frozen:
            data, ref = self.frozen_data, self.frozen_now
        else:
            try:
                data = list(st["trace"])
            except RuntimeError:
                return
            ref = now
            data = [d for d in data if d[0] >= ref - GRAPH_SECONDS - 0.05]
        # autoscale: grow at once, shrink slowly, so the axis doesn't jitter
        tgt_s = max(12.0, 1.2 * max((d[1] for d in data), default=0.0))
        tgt_a = max(300.0, 1.2 * max((abs(d[2]) for d in data), default=0.0))
        self._hi_s = tgt_s if tgt_s > self._hi_s else self._hi_s + (tgt_s - self._hi_s) * 0.06
        self._hi_a = tgt_a if tgt_a > self._hi_a else self._hi_a + (tgt_a - self._hi_a) * 0.06
        marks_s = [self.cfg["flick_speed"]]
        if self.cfg["motion_mode"] != MOTION_MODES[0]:
            marks_s.append(self.cfg["motion_speed"])
        hx = self.hover_x if self.frozen else None
        self.view_speed.update([(d[0], d[1]) for d in data], 0, self._hi_s, self.pal["acc_hi"],
                               marks_s, ref, self.frozen, hx)
        self.view_accel.update([(d[0], d[2]) for d in data], -self._hi_a, self._hi_a,
                               self.pal["alt"], [self.cfg["flick_accel"]], ref, self.frozen, hx)

    def refresh_motion_labels(self):
        st = self.state
        self.lbl_speed.config(text=f"Speed: {st['speed']:.1f}")
        self.lbl_accel.config(text=f"Accel: {st['accel']:.0f}")
        self.lbl_peaks.config(text=f"Peak: {st['peak_speed']:.1f}  /  {st['peak_accel']:.0f}")
        self.rec_btn.config(text="Stop recording" if st["rec_active"] else "Record CSV")
        self.rec_lbl.config(text=st["rec_info"])

    def build_hidhide_tab(self, tab):
        box = ttk.LabelFrame(tab, text="HidHide - hide your real controller from Steam")
        box.pack(fill="x", padx=6, pady=6)

        ttk.Label(
            box, justify="left", wraplength=540,
            text=("1. Press Stop (so the virtual controller isn't in the list), then Refresh.\n"
                  "2. Select your REAL controller and press Hide. This also allows this app "
                  "to keep seeing it.\n"
                  "3. Unplug and replug the controller (or turn it off and on).\n"
                  "4. Press Start. Steam now only sees the virtual controller.\n"
                  "Close the HidHide Configuration Client first, it blocks this.")
        ).pack(anchor="w", padx=8, pady=(6, 2))

        self.hh_status = ttk.Label(box, text="")
        self.hh_status.pack(anchor="w", padx=8, pady=2)

        prow = ttk.Frame(box)
        prow.pack(fill="x", padx=8, pady=2)
        ttk.Label(prow, text="HidHideCLI.exe path").pack(side="left")
        self.hh_path = tk.StringVar(value=self.cfg["hidhide_cli_path"])
        ent = ttk.Entry(prow, textvariable=self.hh_path, width=34)
        ent.pack(side="left", padx=6, fill="x", expand=True)
        self._fancy(ent, "TEntry")
        self.hh_path.trace_add(
            "write", lambda *_: self.cfg.__setitem__("hidhide_cli_path", self.hh_path.get().strip()))

        lrow = ttk.Frame(box)
        lrow.pack(fill="x", padx=8, pady=4)
        self.hh_list = tk.Listbox(lrow, height=6, width=62, exportselection=False,
                                  activestyle="none", relief="flat", highlightthickness=1,
                                  font=self.font)
        sb = ttk.Scrollbar(lrow, orient="vertical", command=self.hh_list.yview)
        self.hh_list.configure(yscrollcommand=sb.set)
        self.hh_list.pack(side="left", fill="x", expand=True)
        sb.pack(side="left", fill="y")
        self.tk_widgets.append(self.hh_list)

        b1 = ttk.Frame(box)
        b1.pack(fill="x", padx=8, pady=(2, 2))
        self.btn(b1, "Refresh", self.hh_refresh).pack(side="left", expand=True, fill="x", padx=2)
        self.btn(b1, "Hide selected", self.hh_hide).pack(side="left", expand=True, fill="x", padx=2)
        self.btn(b1, "Unhide selected", self.hh_unhide).pack(
            side="left", expand=True, fill="x", padx=2)

        b2 = ttk.Frame(box)
        b2.pack(fill="x", padx=8, pady=(2, 8))
        self.btn(b2, "Hiding ON", lambda: self.hh_cloak(True)).pack(
            side="left", expand=True, fill="x", padx=2)
        self.btn(b2, "Hiding OFF", lambda: self.hh_cloak(False)).pack(
            side="left", expand=True, fill="x", padx=2)

    # -- Theme --------------------------------------------------------------

    def make_palette(self):
        h = int(self.cfg["ui_hue"]) % 360
        self.pal = {
            "bg": hsl(h, .30, .12), "panel": hsl(h, .28, .17),
            "field": hsl(h, .30, .08), "border": hsl(h, .30, .28),
            "btn": hsl(h, .30, .24), "fg": hsl(h, .20, .92), "dim": hsl(h, .15, .65),
            "acc": hsl(h, .70, .50), "acc_hi": hsl(h, .75, .65),
            "alt": hsl(h + 150, .75, .62),
            "good": "#3fb950", "warn": "#e3a008", "bad": "#f85149",
        }
        return self.pal

    def apply_theme(self):
        pal = self.make_palette()
        bg, panel, field, border = pal["bg"], pal["panel"], pal["field"], pal["border"]
        btn, fg, dim, acc, acc_hi = pal["btn"], pal["fg"], pal["dim"], pal["acc"], pal["acc_hi"]
        st = self.style

        self.configure(bg=bg)
        st.configure(".", background=bg, foreground=fg, fieldbackground=field,
                     bordercolor=border, lightcolor=border, darkcolor=border,
                     troughcolor=field, focuscolor=acc, insertcolor=fg, font=self.font)
        st.configure("TFrame", background=bg)
        st.configure("TLabel", background=bg, foreground=fg)
        st.configure("Title.TLabel", background=bg, foreground=fg, font=("Segoe UI", 15, "bold"))
        st.configure("Brand.TLabel", background=bg, foreground=dim, font=("Segoe UI", 8))
        st.configure("TLabelframe", background=bg, bordercolor=border)
        st.configure("TLabelframe.Label", background=bg, foreground=acc_hi,
                     font=self.font_bold)
        for name in ("TCombobox", "TSpinbox"):
            st.configure(name, fieldbackground=field, background=btn, foreground=fg,
                         arrowcolor=fg, bordercolor=border)
        st.map("TCombobox", fieldbackground=[("readonly", field)],
               foreground=[("readonly", fg)],
               selectbackground=[("readonly", field)],
               selectforeground=[("readonly", fg)],
               background=[("active", mix(btn, acc, .5))],
               arrowcolor=[("active", "#ffffff")])
        st.map("TSpinbox", background=[("active", mix(btn, acc, .5))],
               arrowcolor=[("active", "#ffffff")])
        st.configure("TEntry", fieldbackground=field, foreground=fg, bordercolor=border)
        st.configure("Horizontal.TScale", background=bg, troughcolor=field, bordercolor=border)
        st.configure("Horizontal.TProgressbar", background=acc, troughcolor=field,
                     bordercolor=border, lightcolor=acc, darkcolor=acc)
        st.configure("TScrollbar", background=btn, troughcolor=field,
                     arrowcolor=fg, bordercolor=border)
        st.map("TScrollbar", background=[("active", mix(btn, acc, .5))])

        self.option_add("*TCombobox*Listbox.background", field)
        self.option_add("*TCombobox*Listbox.foreground", fg)
        self.option_add("*TCombobox*Listbox.selectBackground", acc)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        for cb in self.combos:
            try:
                pop = str(self.tk.call("ttk::combobox::PopdownWindow", str(cb)))
                self.tk.call(pop + ".f.l", "configure", "-background", field,
                             "-foreground", fg, "-selectbackground", acc,
                             "-selectforeground", "#ffffff")
            except tk.TclError:
                pass

        for w in self.tk_widgets:
            w.configure(bg=field, fg=fg, selectbackground=acc, selectforeground="#ffffff",
                        highlightbackground=border, highlightcolor=acc)
        try:
            self.log_box.configure(insertbackground=fg)
            self.log_box.tag_configure("fresh", foreground=fg)
        except tk.TclError:
            pass
        for cv in self.canvases:
            cv.configure(bg=field, highlightbackground=border)
        self.swatch.configure(bg=acc)
        for rec in self._inputs:
            self._paint_input(rec)
        for w in self.themed:
            w.retheme()

    # -- Hue handling: debounced -------------------------------------------

    def on_hue_drag(self, value):
        h = int(float(value)) % 360
        self.cfg["ui_hue"] = h
        self.hue_lbl.config(text=str(h))
        self.swatch.configure(bg=hsl(h, .70, .50))
        if self._hue_job is not None:
            self.after_cancel(self._hue_job)
        self._hue_job = self.after(100, self._apply_theme_debounced)

    def _apply_theme_debounced(self):
        self._hue_job = None
        self.apply_theme()

    def reset_hue(self):
        self.hue_var.set(float(DEFAULTS["ui_hue"]))
        self.on_hue_drag(DEFAULTS["ui_hue"])

    # -- Settings handling --------------------------------------------------

    def apply(self, key, raw, cast=None, lo=None, hi=None):
        try:
            val = cast(raw) if cast else raw
            if lo is not None:
                val = max(lo, min(hi, val))
            self.cfg[key] = val
        except (ValueError, TypeError):
            return
        if key in ("hotkey", "tray_icon"):
            self.schedule_shell()
        elif key == "sp_link":
            self.refresh_stick_ui()
        elif key in ("sp_enabled", "sp_apply_left", "sp_apply_right"):
            self.update_stick_hint()
        elif key == "anim_preset":
            self.on_preset(val)
        elif key in ANIM_KEYS and not self._loading_preset:
            if self.cfg["anim_preset"] != "Custom":
                self.vars["anim_preset"].set("Custom")
            self.dot.refresh()
            self.accent.refresh()

    def update_directions(self):
        self.cfg["stick_directions"] = [
            d for d in ALL_DIRECTIONS if self.dir_vars[d].get()
        ]

    def save(self):
        ok = save_settings(self.cfg)
        self.write_log("Settings saved." if ok else "Could not save settings.")

    def reset(self):
        """Resets the Settings and Motion tabs. Colour, HidHide path, sound,
        hotkey, tray, animations and profiles are left alone."""
        for k in PROFILE_KEYS:
            self.cfg[k] = list(DEFAULTS[k]) if isinstance(DEFAULTS[k], list) else DEFAULTS[k]
            v = self.vars.get(k)
            if v is not None:
                v.set(DEFAULTS[k] if isinstance(v, tk.BooleanVar) else str(DEFAULTS[k]))
        for name, v in self.dir_vars.items():
            v.set(name in DEFAULTS["stick_directions"])
        self.write_log("Settings reset to defaults.")

    # -- Animations tab -----------------------------------------------------

    def on_preset(self, name):
        if name in ANIM_PRESETS and not self._loading_preset:
            self._loading_preset = True
            try:
                for k, val in ANIM_PRESETS[name].items():
                    self.cfg[k] = val
                    var = self.vars.get(k)
                    if var is not None:
                        var.set(bool(val) if isinstance(var, tk.BooleanVar) else str(val))
            finally:
                self._loading_preset = False
            self.dot.refresh()
            self.accent.refresh()
        self.update_anim_info()

    def update_anim_info(self):
        self.anim_info.config(text=ANIM_INFO.get(self.cfg["anim_preset"], ""))

    def reset_anim(self):
        self.on_preset("Professional")
        self.vars["anim_preset"].set("Professional")
        self.write_log("Animations reset to the Professional preset.")

    # -- Motion tab: graphs, freeze, recorder -------------------------------

    def reset_peaks(self):
        self.state["peak_speed"] = 0.0
        self.state["peak_accel"] = 0.0

    def toggle_freeze(self):
        if self.frozen:
            self.frozen = False
            self.freeze_btn.config(text="Freeze graphs")
            return
        cutoff = time.perf_counter() - GRAPH_SECONDS
        try:
            data = list(self.state["trace"])
        except RuntimeError:
            data = []
        self.frozen_data = [d for d in data if d[0] >= cutoff]
        self.frozen_now = time.perf_counter()
        self.frozen = True
        self.freeze_btn.config(text="Resume graphs")
        self.write_log("Graphs frozen. Move the mouse over a graph to read values.")

    def toggle_record(self):
        if self.state["rec_active"]:
            self.state["rec_cmd"] = "stop"
        elif self.state["running"]:
            self.state["rec_cmd"] = "start"
        else:
            self.write_log("Start the engine first, then record.")

    def open_recordings(self):
        folder = os.path.join(app_dir(), "recordings")
        os.makedirs(folder, exist_ok=True)
        try:
            os.startfile(folder)
        except Exception:
            self.write_log(f"Recordings are saved in: {folder}")

    # -- Learning tab: calibration wizard -----------------------------------

    def set_bar(self, value):
        """Move the progress bar smoothly to `value`."""
        start, target = self._bar_val, float(value)
        self._bar_val = target
        if abs(target - start) < 1e-6:
            return

        def step(p):
            self.cal_bar["value"] = start + (target - start) * max(0.0, min(1.0, p))

        self.anim.run(("calbar",), 260, step, fx="fx_toggle")

    def cal_start(self):
        if not self.state["running"]:
            self.toggle_engine()
        self.state["cal_events"] = []
        self.state["calibrating"] = True
        self.cal_active = True
        self.cal_result = None
        self.cal_apply_btn.config(state="disabled")
        self.set_bar(0)
        self.cal_text.config(text="")
        self.cal_step.config(text=f"Flick the stick outward, hard (1 of {CAL_FLICKS})...")

    def cal_cancel(self):
        if self.cal_active:
            self.cal_active = False
            self.state["calibrating"] = False
            self.cal_step.config(text="Calibration cancelled.")

    def cal_poll(self):
        if not self.cal_active:
            return
        if not self.state["running"]:
            self.cal_cancel()
            self.cal_step.config(text="The engine stopped, calibration cancelled.")
            return
        events = list(self.state["cal_events"])
        n = len(events)
        self.set_bar(n)
        if self.state["waiting"]:
            self.cal_step.config(text="Waiting for the controller...")
        elif n < CAL_FLICKS:
            self.cal_step.config(
                text=f"Flick the stick outward, hard ({n + 1} of {CAL_FLICKS})...")
        self.cal_text.config(text="\n".join(
            f"Flick {i + 1}: speed {s:.1f}, acceleration {a:.0f}"
            for i, (s, a) in enumerate(events)))
        if n >= CAL_FLICKS:
            self.cal_finish(events[:CAL_FLICKS])

    def cal_finish(self, events):
        self.cal_active = False
        self.state["calibrating"] = False
        margin = float(self.cfg["cal_margin_pct"]) / 100.0
        speeds = [e[0] for e in events]
        accels = [e[1] for e in events]
        thr_s = max(0.5, min(30.0, round(min(speeds) * margin * 2) / 2))
        thr_a = max(0.0, min(5000.0, round(min(accels) * margin / 50.0) * 50.0))
        self.cal_result = (thr_s, thr_a)
        spread = max(speeds) / max(0.1, min(speeds))
        note = ("\nYour flicks varied a lot. Try to flick the same way each time, "
                "or lower the margin." if spread > 2.0 else "")
        self.cal_step.config(text="Done. Press Apply results to use these values.")
        self.cal_text.config(text=self.cal_text.cget("text") + (
            f"\nWeakest flick x {margin * 100:.0f}%  ->  Flick speed {thr_s:.1f}, "
            f"Flick acceleration {thr_a:.0f}" + note))
        self.cal_apply_btn.config(state="normal")
        self.state["play"] = "on"

    def cal_apply(self):
        if not self.cal_result:
            return
        thr_s, thr_a = self.cal_result
        self.vars["flick_speed"].set(f"{thr_s:.1f}")
        self.vars["flick_accel"].set(f"{thr_a:.0f}")
        self.write_log(f"Calibration applied: flick speed {thr_s:.1f}, acceleration {thr_a:.0f}.")
        self.cal_step.config(text="Applied. You can tune the values on the Motion tab.")

    # -- Learning tab: profiles ---------------------------------------------

    def refresh_profiles(self):
        names = sorted(self.profiles, key=str.lower)
        self.prof_cb["values"] = names
        active = self.cfg["active_profile"]
        self.prof_info.config(
            text=(f"Active profile: {active}. " if active else "No profile loaded. ") +
                 (f"{len(names)} saved." if names else "None saved yet."))
        self.head_info.config(text=f"Profile: {active}" if active else "")

    def update_title(self):
        active = self.cfg["active_profile"]
        self.title(f"{APP_NAME} - {active}" if active else APP_NAME)

    def profile_save(self):
        name = self.prof_var.get().strip()
        if not name:
            self.write_log("Type a profile name first.")
            return
        values = {}
        for k in PROFILE_SAVE_KEYS:
            v = self.cfg[k]
            values[k] = list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v)
        self.profiles[name] = values
        self.cfg["active_profile"] = name
        ok = save_profiles(self.profiles)
        self.write_log(f"Profile '{name}' saved." if ok else "Could not save profiles.")
        self.refresh_profiles()
        self.update_title()

    def profile_apply(self, name):
        p = self.profiles.get(name)
        if not p:
            return False
        for k in PROFILE_SAVE_KEYS:
            if k not in p:
                continue
            val = p[k]
            if k in ("sp_left", "sp_right"):
                self.cfg[k] = clean_stick(val)
            elif k == "stick_directions":
                dirs = [d for d in val if d in ALL_DIRECTIONS] if isinstance(val, list) else []
                self.cfg[k] = dirs
                for n, var in self.dir_vars.items():
                    var.set(n in dirs)
            else:
                self.cfg[k] = val
                var = self.vars.get(k)
                if var is not None:
                    var.set(bool(val) if isinstance(var, tk.BooleanVar) else str(val))
        self.cfg["active_profile"] = name
        self.prof_var.set(name)
        self._curve_custom = False
        self.refresh_stick_ui()
        self.refresh_profiles()
        self.update_title()
        return True

    def profile_load(self):
        name = self.prof_var.get().strip()
        if self.profile_apply(name):
            self.write_log(f"Profile '{name}' loaded.")
        else:
            self.write_log("No profile with that name.")

    def profile_delete(self):
        name = self.prof_var.get().strip()
        if name in self.profiles:
            del self.profiles[name]
            save_profiles(self.profiles)
            if self.cfg["active_profile"] == name:
                self.cfg["active_profile"] = ""
            self.prof_var.set("")
            self.write_log(f"Profile '{name}' deleted.")
            self.refresh_profiles()
            self.update_title()
        else:
            self.write_log("No profile with that name.")

    def profile_next(self):
        names = sorted(self.profiles, key=str.lower)
        if not names:
            self.write_log("No profiles saved to switch between.")
            return
        cur = self.cfg["active_profile"]
        nxt = names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]
        if self.profile_apply(nxt):
            self.write_log(f"Profile: {nxt}")
            self.state["play"] = "tick"

    # -- Extras: sound, hotkey, tray ----------------------------------------

    def test_sound(self):
        if self.state["running"]:
            self.state["play"] = "on"
        else:
            self.write_log("Start the engine first to test the sound.")

    def schedule_shell(self):
        if self._shell_job is not None:
            self.after_cancel(self._shell_job)
        self._shell_job = self.after(500, self.restart_shell)

    def restart_shell(self):
        self._shell_job = None
        if self.shell is not None:
            self.shell.stop()
            self.shell = None
        hk = parse_hotkey(self.cfg["hotkey"])
        tray = bool(self.cfg["tray_icon"])
        if not (hk or tray):
            return
        if os.name != "nt":
            self.write_log("Hotkey and tray icon only work on Windows.")
            return
        self.shell = WinShell(self.cmd_q, self.cfg["hotkey"], hk, tray,
                              APP_NAME, self.log_q.put, icon_path=asset("kon_altz.ico"))
        self.shell.start()

    def handle_cmd(self, cmd):
        if cmd == "hotkey":
            if self.cfg["hotkey_action"] == HOTKEY_ACTIONS[1]:
                self.handle_cmd("toggle_mode")
            else:
                self.toggle_engine()
        elif cmd == "toggle_engine":
            self.toggle_engine()
        elif cmd == "toggle_mode":
            if self.state["running"]:
                self.state["cmd_mode_toggle"] = True
            else:
                self.write_log("Start the engine first.")
        elif cmd == "show":
            self.show_window()
        elif cmd == "quit":
            self.on_close()

    def show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def on_unmap(self, event):
        if (event.widget is self and self.cfg["tray_icon"] and self.shell is not None
                and self.shell.tray_ok and self.wm_state() == "iconic"):
            self.withdraw()

    # -- HidHide ------------------------------------------------------------

    def hh_cli(self):
        return find_hidhide_cli(self.cfg.get("hidhide_cli_path", ""))

    def hh_run(self, *args):
        cli = self.hh_cli()
        if not cli:
            self.write_log("HidHideCLI.exe not found. Install HidHide or set the path.")
            return None
        try:
            rc, out, err = run_cli(cli, *args)
        except Exception as e:
            self.write_log(f"HidHide error: {e}")
            return None
        if rc != 0:
            self.write_log(f"HidHide error ({rc}): {(err or out).strip()[:200]}")
            self.write_log("Is the HidHide Configuration Client closed?")
            return None
        return out

    def hh_refresh(self):
        self.hh_list.delete(0, "end")
        self.hh_devices = []
        self.hh_state = {"cloak": None, "hidden": 0}
        if not self.hh_cli():
            self.hh_status.config(text="HidHide not found. Install it, or enter the path below.")
            return
        out = self.hh_run("--dev-gaming")
        info = self.hh_run("--cloak-state", "--dev-list")
        if out is None or info is None:
            self.hh_status.config(text="Could not talk to HidHide (see log).")
            return
        hidden, cloak = parse_hidden_and_cloak(info)
        self.hh_state = {"cloak": cloak, "hidden": len(hidden)}
        self.hh_devices = parse_gaming_devices(out)
        for d in self.hh_devices:
            tag = "[HIDDEN] " if d["path"].lower() in hidden else ""
            self.hh_list.insert("end", f"{tag}{d['name']}  -  ...{d['path'][-28:]}")
        state = {True: "ON", False: "OFF", None: "unknown"}[cloak]
        self.hh_status.config(
            text=f"HidHide found. Hiding is {state}. {len(self.hh_devices)} controller(s) listed.")
        self.update_stick_hint()

    def hh_selected(self):
        sel = self.hh_list.curselection()
        if not sel:
            self.write_log("Select a controller in the list first.")
            return None
        return self.hh_devices[sel[0]]

    def hh_paths(self, dev):
        paths = [dev["path"]]
        if dev["xusb"]:
            paths.append(dev["xusb"])
            if dev["base"]:
                paths.append(dev["base"])
        return paths

    def hh_hide(self):
        if self.state["running"]:
            self.write_log("Press Stop first, so the virtual controller isn't hidden by mistake.")
            return
        dev = self.hh_selected()
        if not dev:
            return
        args = ["--app-reg", sys.executable]
        for p in self.hh_paths(dev):
            args += ["--dev-hide", p]
        args.append("--cloak-on")
        if self.hh_run(*args) is not None:
            self.write_log(f"Hidden: {dev['name']}. Now unplug and replug it.")
        self.hh_refresh()

    def hh_unhide(self):
        dev = self.hh_selected()
        if not dev:
            return
        args = []
        for p in self.hh_paths(dev):
            args += ["--dev-unhide", p]
        if self.hh_run(*args) is not None:
            self.write_log(f"Unhidden: {dev['name']}. Unplug and replug it.")
        self.hh_refresh()

    def hh_cloak(self, on):
        if self.hh_run("--cloak-on" if on else "--cloak-off") is not None:
            self.write_log("HidHide hiding is ON." if on else "HidHide hiding is OFF.")
        self.hh_refresh()

    # -- Engine control -----------------------------------------------------

    def toggle_engine(self):
        if self.state["running"]:
            self.engine.stop_event.set()
            self.start_btn.config(state="disabled")
            return
        save_settings(self.cfg)
        if self.hh_cli():
            self.hh_refresh()            # so the header badge knows if the pad is hidden
        self.state.update(running=True, error=False, mode_on=False, spam=False,
                          waiting=False, speed=0.0, accel=0.0, peak_speed=0.0,
                          peak_accel=0.0, rec_cmd=None, play=None,
                          cmd_mode_toggle=False, cmd_profile_next=False)
        self.state["trace"].clear()
        self.state["strace_l"].clear()
        self.state["strace_r"].clear()
        self.engine = Engine(self.cfg, self.log_q, self.state)
        self.engine.start()
        self.start_btn.config(text="Stop")

    # -- Log ----------------------------------------------------------------

    def write_log(self, msg):
        box = self.log_box
        box.config(state="normal")
        box.tag_remove("fresh", "1.0", "end")
        start = box.index("end-1c")
        box.insert("end", msg + "\n")
        box.tag_add("fresh", start, "end-1c")
        box.see("end")
        box.config(state="disabled")
        pal = self.pal

        def step(p):
            box.tag_configure("fresh", foreground=mix(pal["acc_hi"], pal["fg"], p))

        self.anim.run(("logfresh",), 900, step, fx="fx_log")

    def clear_log(self):
        self.log_box.config(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.config(state="disabled")

    # -- Periodic UI refresh ------------------------------------------------

    def poll(self):
        while True:
            try:
                self.write_log(self.log_q.get_nowait())
            except queue.Empty:
                break
        while True:
            try:
                self.handle_cmd(self.cmd_q.get_nowait())
            except queue.Empty:
                break

        if self.state["cmd_profile_next"]:
            self.state["cmd_profile_next"] = False
            self.profile_next()

        if self.state["running"]:
            mode = "ON" if self.state["mode_on"] else "OFF"
            spam = "ACTIVE" if self.state["spam"] else "idle"
            if self.state["waiting"]:
                text, dot = "Running  |  Waiting for controller...", "waiting"
            else:
                text = f"Running  |  Mode: {mode}  |  Spam: {spam}"
                dot = "spam" if self.state["spam"] else ("on" if self.state["mode_on"] else "idle")
            self.status_lbl.config(text=text)
        else:
            err = self.state["error"]
            text = "Error - see log" if err else "Stopped"
            dot = "error" if err else "stopped"
            self.status_lbl.config(text=text)
            self.start_btn.config(text="Start", state="normal")
        self.dot.set_mode(dot)
        self.update_badge()

        if self.shell is not None and self.shell.tray_ok:
            now = time.perf_counter()
            tip = f"{APP_NAME} - " + text
            if tip != self._last_tip and now - self._tip_at > 1.0:
                self._last_tip, self._tip_at = tip, now
                self.shell.set_tip(tip)

        self.cal_poll()
        self.refresh_motion_labels()
        self.update_stick_labels()
        self.after(50, self.poll)

    def on_close(self):
        if self.shell is not None:
            self.shell.stop()
            self.shell = None
        if self.engine and self.engine.is_alive():
            self.engine.stop_event.set()
            self.engine.join(timeout=1.0)
        save_settings(self.cfg)
        try:
            import ctypes
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass
        self.destroy()


def set_app_id():
    """Lets Windows show our own icon on the taskbar instead of Python's."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


if __name__ == "__main__":
    set_app_id()
    App().mainloop()
