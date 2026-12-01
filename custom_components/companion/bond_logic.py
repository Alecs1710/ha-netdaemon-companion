"""Bonds without Home Assistant: what a light's state is, what command reproduces a look on a light that may
not support all of it, whether a change was made by hand, and Companion's own effects.

A *look* is a plain dict: {"on": bool, "brightness": 0-255, "hs_color": [h, s], "color_temp_kelvin": k,
"effect": name}; missing keys mean "leave as is".
"""

from __future__ import annotations

import math
import random

MODES = ("mirror", "wave", "random", "independent")
MANUAL = ("ask", "apply", "keep", "snap", "leave")
CHOICES = ("apply", "leave", "undo", "keep")
COLOR_MODES = {"hs", "rgb", "rgbw", "rgbww", "xy"}
EFFECTS = {"fireplace": "Fireplace", "candle": "Candle", "breathe": "Breathe", "colorloop": "Color loop"}
MIN_INTERVAL = 0.3  # seconds between two commands to one light (Zigbee lights lag behind faster updates)


def look_of(state: str | None, attributes: dict) -> dict:
    """The look of an entity from its state and attributes."""
    on = state == "on"
    look: dict = {"on": on}
    if not on:
        return look
    a = attributes or {}
    if a.get("brightness") is not None:
        look["brightness"] = int(a["brightness"])
    mode = a.get("color_mode")
    if mode in COLOR_MODES and a.get("hs_color"):
        look["hs_color"] = [round(float(a["hs_color"][0]), 1), round(float(a["hs_color"][1]), 1)]
    elif mode == "color_temp" and a.get("color_temp_kelvin"):
        look["color_temp_kelvin"] = int(a["color_temp_kelvin"])
    if a.get("effect") not in (None, "", "none", "None", "off"):
        look["effect"] = a["effect"]
    return look


def capabilities(domain: str, attributes: dict) -> dict:
    a = attributes or {}
    modes = set(a.get("supported_color_modes") or [])
    return {
        "light": domain == "light",
        "color": bool(modes & COLOR_MODES),
        "temp": "color_temp" in modes,
        "dim": domain == "light" and bool(modes - {"onoff"}),
        "effects": list(a.get("effect_list") or []),
    }


def hs_to_kelvin(hs) -> int:
    """The white closest to a colour, for lights that only do white tones."""
    h, s = float(hs[0]) % 360, float(hs[1])
    warm = h <= 70 or h >= 300
    k = 6500 - (s / 100) * 4300 if warm else 4000 + (s / 100) * 2500
    return int(max(2200, min(6500, k)))


def command(look: dict, caps: dict, transition: float | None = None) -> tuple[str, str, dict]:
    """(domain, service, data) that gives an entity this look as far as it can."""
    if not caps.get("light"):
        return "homeassistant", "turn_on" if look.get("on") else "turn_off", {}
    if not look.get("on"):
        return "light", "turn_off", ({"transition": transition} if transition else {})
    data: dict = {}
    if caps.get("dim") and look.get("brightness") is not None:
        data["brightness"] = int(look["brightness"])
    if look.get("hs_color"):
        if caps.get("color"):
            data["hs_color"] = list(look["hs_color"])
        elif caps.get("temp"):
            data["color_temp_kelvin"] = hs_to_kelvin(look["hs_color"])
    elif look.get("color_temp_kelvin"):
        if caps.get("temp") or caps.get("color"):
            data["color_temp_kelvin"] = int(look["color_temp_kelvin"])
    if look.get("effect") and look["effect"] in caps.get("effects", []):
        data["effect"] = look["effect"]
    if transition:
        data["transition"] = transition
    return "light", "turn_on", data


def differs(actual: dict, expected: dict) -> bool:
    """Whether an entity looks clearly different from what was asked (small device rounding is ignored)."""
    if bool(actual.get("on")) != bool(expected.get("on")):
        return True
    if not actual.get("on"):
        return False
    if expected.get("brightness") is not None and actual.get("brightness") is not None and abs(actual["brightness"] - expected["brightness"]) > 8:
        return True
    if expected.get("hs_color") and actual.get("hs_color"):
        dh = abs(actual["hs_color"][0] - expected["hs_color"][0]) % 360
        if min(dh, 360 - dh) > 12 or abs(actual["hs_color"][1] - expected["hs_color"][1]) > 12:
            return True
    if expected.get("color_temp_kelvin") and actual.get("color_temp_kelvin") and abs(actual["color_temp_kelvin"] - expected["color_temp_kelvin"]) > 300:
        return True
    return bool(expected.get("effect")) and bool(actual.get("effect")) and actual["effect"] != expected["effect"]


def merge(base: dict, change: dict) -> dict:
    """A look after a change: turning on keeps brightness and colour unless the change sets them."""
    out = dict(base)
    if "on" in change:
        out["on"] = bool(change["on"])
    for k in ("brightness", "effect"):
        if k in change:
            if change[k] in (None, ""):
                out.pop(k, None)
            else:
                out[k] = change[k]
    if change.get("hs_color"):
        out["hs_color"] = list(change["hs_color"])
        out.pop("color_temp_kelvin", None)
    elif change.get("color_temp_kelvin"):
        out["color_temp_kelvin"] = int(change["color_temp_kelvin"])
        out.pop("hs_color", None)
    return out


def delays(mode: str, count: int, delay: float, rng: random.Random | None = None) -> list[float]:
    """When each member (in order) gets a change: all at once, one after another, or at random."""
    rng = rng or random.Random()
    if mode == "wave":
        return [i * delay for i in range(count)]
    if mode == "random":
        return [rng.uniform(0, delay) for _ in range(count)]
    return [0.0] * count


class Effect:
    """Companion's own effects: an endless series of (look, seconds until the next one)."""

    def __init__(self, name: str, base: dict, seed: int | None = None) -> None:
        self.name = name
        self.base = dict(base)
        self.rng = random.Random(seed)
        self.t = 0.0
        self.hue = float((base.get("hs_color") or [0, 0])[0])

    def _scale(self, b: float) -> int:
        top = self.base.get("brightness") or 255
        return int(max(1, min(255, b * top / 255)))

    def next(self) -> tuple[dict, float]:
        r = self.rng
        if self.name == "fireplace":
            interval = r.uniform(0.4, 1.1)
            return {"on": True, "brightness": self._scale(r.uniform(90, 255)), "hs_color": [round(r.uniform(16, 32), 1), round(r.uniform(88, 100), 1)]}, interval
        if self.name == "candle":
            interval = r.uniform(MIN_INTERVAL, 0.8)
            return {"on": True, "brightness": self._scale(r.uniform(140, 215)), "hs_color": [30.0, round(r.uniform(74, 84), 1)]}, interval
        if self.name == "breathe":
            self.t += 0.5
            b = 25 + 230 * (0.5 + 0.5 * math.sin(self.t * 2 * math.pi / 4))
            look = {"on": True, "brightness": self._scale(b)}
            for k in ("hs_color", "color_temp_kelvin"):
                if self.base.get(k):
                    look[k] = self.base[k]
            return look, 0.5
        # colorloop
        self.hue = (self.hue + 12) % 360
        return {"on": True, "brightness": self._scale(255), "hs_color": [round(self.hue, 1), 100.0]}, 0.6
