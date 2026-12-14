"""Companion's light effects: editable files, not code.

An effect is a list of frames. Each frame says what a light does next and for how long: a hue (or a step from
the last hue), a saturation, a brightness (in % of the light's own brightness) or a white tone, each a single
value or a [min, max] range picked at random. Frames play in order or at random, forever, faded into each other
when "smooth" is on. "speed" makes the whole effect faster (2) or slower (0.5).

    id: fireplace
    name: Fireplace
    speed: 1
    order: random
    smooth: true
    frames:
      - {hue: [12, 30], saturation: 100, brightness: [30, 100], time: [0.6, 1.6]}

A frame without hue or white keeps the light's own colour, so "Breathe" works on any colour.

"lights" says which lights get the effect: auto (the ones that can do what its frames ask for), color, white
(white tones; colour lights can do them too) or any.
"""

from __future__ import annotations

import random

try:
    from .generator import ID, slug
except ImportError:  # tests import this file on its own
    from generator import ID, slug

ORDERS = ("random", "sequence")
LIGHTS = ("auto", "color", "white", "any")
FRAME_KEYS = ("hue", "hue_step", "saturation", "brightness", "kelvin", "time")
MIN_FRAME = 0.3  # seconds; the light driver may stretch frames further (see lights.py)
FADE = 1.0  # seconds: changing from one mode (effect, or none) to another fades at least this long
COLOR_KEYS = ("hs_color", "color_temp_kelvin")


def color_of(look: dict) -> dict:
    return {k: look[k] for k in COLOR_KEYS if look.get(k)}


def with_color(look: dict, color: dict) -> dict:
    """A look with another colour (and its brightness and the rest kept)."""
    return {**{k: v for k, v in look.items() if k not in COLOR_KEYS}, **color} if color else dict(look)


def uses_base_color(effect: dict) -> bool:
    """Whether the effect plays around the light's own colour (Breathe, Color loop), not colours of its own."""
    return any("hue" not in f and "kelvin" not in f for f in effect.get("frames") or [])


def loops_hue(effect: dict) -> bool:
    return any("hue_step" in f for f in effect.get("frames") or [])


def needs(effect: dict) -> set[str]:
    """What a light must be able to do to play it: "color", "white" (tones), "dim"; nothing for "any"."""
    lights = effect.get("lights") or "auto"
    if lights == "any":
        return set()
    if lights in ("color", "white"):
        return {lights}
    frames = effect.get("frames") or []
    out = {"dim"}  # a light that is only on or off can't show any effect
    if any("hue" in f or "hue_step" in f for f in frames):
        out.add("color")
    if any("kelvin" in f for f in frames):
        out.add("white")
    return out


def fits(effect: dict, caps: dict) -> bool:
    """Whether a light with these capabilities (bond_logic.capabilities) can play it."""
    can = {"dim": caps.get("dim"), "color": caps.get("color"), "white": caps.get("temp") or caps.get("color")}
    return all(can[n] for n in needs(effect))

BUILT_IN = [
    {"id": "fireplace", "name": "Fireplace", "speed": 1.0, "order": "random", "smooth": True,
     # Full saturation only: lower saturations look white on many bulbs (calibration fixes the rest).
     "frames": [{"hue": [12, 30], "saturation": 100, "brightness": [30, 100], "time": [0.9, 2.0]}]},
    {"id": "candle", "name": "Candle", "speed": 1.0, "order": "random", "smooth": True,
     "frames": [{"kelvin": [2000, 2300], "brightness": [55, 90], "time": [0.8, 1.8]}]},
    {"id": "breathe", "name": "Breathe", "speed": 1.0, "order": "sequence", "smooth": True,
     "frames": [{"brightness": 15, "time": 3.0}, {"brightness": 100, "time": 3.0}]},
    {"id": "colorloop", "name": "Color loop", "speed": 1.0, "order": "sequence", "smooth": True,
     "frames": [{"hue_step": 45, "saturation": 100, "brightness": 100, "time": 4.5}]},
]


def _range(v, lo, hi):
    """A value or [min, max] -> (min, max) inside lo..hi, or None."""
    if v is None or v == "" or v == []:
        return None
    if isinstance(v, (list, tuple)):
        nums = [float(x) for x in v if x not in (None, "")]
        if not nums:
            return None
        a, b = min(nums), max(nums)
    else:
        a = b = float(v)
    return max(lo, min(hi, a)), max(lo, min(hi, b))


def normalize_effect(d: dict) -> dict:
    d = dict(d or {})
    name = str(d.get("name") or "").strip()
    out = {"id": str(d.get("id") or slug(name)), "name": name,
           "speed": max(0.1, min(10.0, float(d.get("speed") or 1.0))),
           "order": d.get("order") if d.get("order") in ORDERS else "random",
           "smooth": bool(d.get("smooth", True)),
           "lights": d.get("lights") if d.get("lights") in LIGHTS else "auto", "frames": []}
    for f in d.get("frames") or []:
        if not isinstance(f, dict):
            continue
        frame = {k: f[k] for k in FRAME_KEYS if f.get(k) not in (None, "", [])}
        frame.setdefault("time", 1.0)
        out["frames"].append(frame)
    return out


def validate_effect(d: dict) -> list[str]:
    errors = []
    if not d["name"]:
        errors.append("Give the effect a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    if not d["frames"]:
        errors.append("Add at least one frame.")
    for i, f in enumerate(d["frames"], 1):
        if ("hue" in f or "hue_step" in f) and "kelvin" in f:
            errors.append(f"Frame {i}: a frame is a colour (hue) or a white (kelvin), not both.")
        for key in f:
            try:
                _range(f[key], -1e9, 1e9)
            except (TypeError, ValueError):
                errors.append(f"Frame {i}: {key} must be a number or [min, max].")
    return errors


class Player:
    """Plays an effect: next() gives (look change, seconds until the next frame, transition)."""

    def __init__(
        self,
        effect: dict,
        base: dict,
        seed: int | None = None,
        fade: float = 0.0,
        speed: float = 1.0,
        direction: int = 1,
        hue_offset: float = 0.0,
        frame_offset: int = 0,
    ) -> None:
        self.fade = fade  # the first frame fades at least this long (from the mode before)
        self.fx = effect
        self.base = dict(base or {})
        self.rng = random.Random(seed)
        self.speed = max(0.1, min(10.0, float(speed or 1.0)))
        self.direction = -1 if direction < 0 else 1
        self.i = frame_offset - self.direction
        self.hue = (float((self.base.get("hs_color") or [0, 100])[0]) + hue_offset) % 360
        self.last: dict = {}  # the look of the frame played last (what the light is fading to)

    def _pick(self, v, lo, hi):
        r = _range(v, lo, hi)
        return None if r is None else self.rng.uniform(*r) if r[0] != r[1] else r[0]

    def next(self) -> tuple[dict, float, float]:
        frames = self.fx["frames"]
        self.i = (self.i + self.direction) % len(frames) if self.fx["order"] == "sequence" else self.rng.randrange(len(frames))
        f = frames[self.i]
        look: dict = {"on": True}
        top = self.base.get("brightness") or 255
        b = self._pick(f.get("brightness"), 0, 100)
        if b is not None:
            look["brightness"] = int(max(1, min(255, round(top * b / 100))))
        elif self.base.get("brightness"):
            look["brightness"] = int(top)
        hue = self._pick(f.get("hue"), 0, 360)
        step = self._pick(f.get("hue_step"), -360, 360)
        if step is not None:
            step *= self.direction
        if hue is not None or step is not None:
            self.hue = ((hue if hue is not None else self.hue) + (step or 0)) % 360
            sat = self._pick(f.get("saturation"), 0, 100)
            base_sat = (self.base.get("hs_color") or [0, 100])[1]
            look["hs_color"] = [round(self.hue, 1), round(sat if sat is not None else base_sat, 1)]
        elif f.get("kelvin") is not None:
            look["color_temp_kelvin"] = int(self._pick(f["kelvin"], 1500, 9000))
        else:
            for k in ("hs_color", "color_temp_kelvin"):
                if self.base.get(k):
                    look[k] = self.base[k]
        t = max(MIN_FRAME, (self._pick(f.get("time"), 0, 3600) or 1.0) / (self.fx["speed"] * self.speed))
        transition = t if self.fx["smooth"] else 0.0
        if self.fade:
            t, transition, self.fade = max(t, self.fade), max(transition, self.fade), 0.0
        self.last = look
        return look, t, transition

    def color_now(self) -> dict:
        """The colour to remember when leaving this effect: a hue loop remembers where it got to."""
        c = color_of(self.base)
        if loops_hue(self.fx):
            c = {"hs_color": [round(self.hue, 1), (self.base.get("hs_color") or [0, 100])[1]]}
        return c
