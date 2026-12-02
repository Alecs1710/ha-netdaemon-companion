"""Light calibration: making different bulbs look the same.

You calibrate two lights at a time by eye: both show a colour, you move one (or both) until they match, and
the pair of commands is saved as a sample ("A at hue 20, sat 100 looks like B at hue 26, sat 82"). From the
samples of a pair Companion builds a map from A's commands to B's (hue shift, saturation scale and curve,
brightness and white tone). Maps chain: A~B and B~C give A~C (less precise, so the panel suggests calibrating
A with C too).

A bond turns its look into each member's command through these maps. Its reference is a virtual light made
from its members only: at each hue, "ceiling" is as vivid as its most vivid member can be (the union), "floor"
as vivid as its weakest (the intersection), "average" in between; the same for brightness. "none" sends the
same values to all.
"""

from __future__ import annotations

import math
from collections import deque

METHODS = ("none", "floor", "average", "ceiling")
HUES = [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330]  # what the calibration screen walks through
WHITES = [2700, 4000, 6000]
LEVELS = [64, 128, 255]


def _hdiff(a: float, b: float) -> float:
    """b - a on the colour circle, in -180..180."""
    return ((b - a + 540) % 360) - 180


def _circular(points: list[tuple[float, float]], x: float) -> float:
    """Interpolate y at x on a 0-360 circle through (x, y) points (one point: constant)."""
    if not points:
        return 0.0
    pts = sorted((p[0] % 360, p[1]) for p in points)
    if len(pts) == 1:
        return pts[0][1]
    x %= 360
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + [(pts[0][0] + 360, pts[0][1])]):
        xx = x if x >= x0 else x + 360
        if x0 <= xx <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (xx - x0) / (x1 - x0)
    return pts[0][1]


def _linear(points: list[tuple[float, float]], x: float, through_zero: bool) -> float:
    """y at x through points. Brightness (through_zero) starts at 0 and keeps the last slope beyond the last
    point; white keeps the end offset beyond either end."""
    pts = sorted(points)
    if through_zero:
        pts = [(0.0, 0.0)] + [p for p in pts if p[0] > 0]
    if not pts or (through_zero and len(pts) == 1):
        return x
    if len(pts) == 1 or x <= pts[0][0]:
        return 0.0 if through_zero and x <= 0 else x + (pts[0][1] - pts[0][0])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    return y1 + (y1 - y0) / (x1 - x0) * (x - x1) if through_zero and x1 != x0 else x + (y1 - x1)


class Map:
    """From one light's commands to another's, built from a pair's samples (a -> b)."""

    def __init__(self, samples: dict | None = None) -> None:
        s = samples or {}
        color = [c for c in s.get("color") or [] if c["a"][1] > 0 and c["b"][1] > 0]
        self.hue_pts = [(c["a"][0], _hdiff(c["a"][0], c["b"][0])) for c in color]
        # Saturation: b = 100 * r(hue) * (a / 100) ** g. r from the samples where one side is at full saturation,
        # g (how the curve bends: a bulb that only turns colourful near 100 % has g > 1) from the others.
        # Each point says which step it was saved in; older points: "full" when either light was near 100 %.
        def kind(c):
            return c.get("kind") or ("full" if max(c["a"][1], c["b"][1]) >= 95 else "pale")
        full = [c for c in color if kind(c) == "full"]
        self.ratio_pts = [(c["a"][0], c["b"][1] / c["a"][1]) for c in full]
        gs = []
        for c in color:
            if kind(c) == "pale" and self.ratio_pts:
                r = _circular(self.ratio_pts, c["a"][0])
                sa, sb = c["a"][1] / 100, c["b"][1] / (100 * r)
                if 0 < sa < 1 and sb > 0:
                    gs.append(math.log(sb) / math.log(sa))
        self.gamma = max(0.2, min(5.0, sum(gs) / len(gs))) if gs else 1.0
        self.bri_pts = [(float(x["a"]), float(x["b"])) for x in s.get("bright") or []]
        self.white_pts = [(float(x["a"]), float(x["b"])) for x in s.get("white") or []]

    def hue(self, h: float) -> float:
        return (h + _circular(self.hue_pts, h)) % 360

    def sat(self, h: float, s: float) -> float:
        """Unclamped: over 100 means the other light would need more than it has."""
        r = _circular(self.ratio_pts, h) if self.ratio_pts else 1.0
        return 100 * r * (max(0.0, s) / 100) ** self.gamma

    def bri(self, b: float) -> float:
        return _linear(self.bri_pts, b, True) if self.bri_pts else b

    def kelvin(self, k: float) -> float:
        return _linear(self.white_pts, k, False) if self.white_pts else k


class Chain:
    """Maps one after another (A -> B -> C)."""

    def __init__(self, maps: list[Map]) -> None:
        self.maps = maps

    def color(self, h: float, s: float) -> tuple[float, float]:
        for m in self.maps:
            h, s = m.hue(h), m.sat(h, s)
        return h, s

    def bri(self, b: float) -> float:
        for m in self.maps:
            b = m.bri(b)
        return b

    def kelvin(self, k: float) -> float:
        for m in self.maps:
            k = m.kelvin(k)
        return k


def flipped(samples: dict) -> dict:
    """A pair's samples seen from the other light."""
    return {"color": [{**c, "a": c["b"], "b": c["a"]} for c in samples.get("color") or []],
            "bright": [{"a": x["b"], "b": x["a"]} for x in samples.get("bright") or []],
            "white": [{"a": x["b"], "b": x["a"]} for x in samples.get("white") or []]}


class Calibration:
    """All calibrated pairs: {"a", "b", "color", "bright", "white"}."""

    def __init__(self, pairs: list[dict]) -> None:
        self.pairs = [p for p in pairs if p.get("a") and p.get("b") and p["a"] != p["b"]]
        self.edges: dict[str, dict[str, Map]] = {}
        for p in self.pairs:
            self.edges.setdefault(p["a"], {})[p["b"]] = Map(p)
            self.edges.setdefault(p["b"], {})[p["a"]] = Map(flipped(p))

    def path(self, x: str, y: str, within: set[str] | None = None) -> list[str] | None:
        """Shortest chain of calibrated pairs from x to y (through lights in `within` only, if given)."""
        if x == y:
            return [x]
        seen, queue = {x: None}, deque([x])
        while queue:
            cur = queue.popleft()
            for nxt in self.edges.get(cur, {}):
                if nxt in seen or (within is not None and nxt not in within and nxt != y):
                    continue
                seen[nxt] = cur
                if nxt == y:
                    out = [y]
                    while seen[out[-1]] is not None:
                        out.append(seen[out[-1]])
                    return out[::-1]
                queue.append(nxt)
        return None

    def chain(self, x: str, y: str, within: set[str] | None = None) -> Chain | None:
        p = self.path(x, y, within)
        return None if p is None else Chain([self.edges[a][b] for a, b in zip(p, p[1:])])


class Transform:
    """A bond's looks <-> each member's commands. The bond's look is in reference terms (see module doc)."""

    def __init__(self, cal: Calibration, members: list[str], method: str = "ceiling") -> None:
        self.method = method if method in METHODS else "none"
        self.members = list(members)
        within = set(members)
        self.pivot = None
        self.to_m: dict[str, Chain] = {}
        self.from_m: dict[str, Chain] = {}
        self.via: dict[str, list[str]] = {}
        if self.method == "none" or not members:
            return
        # The pivot is the member with the most direct pairs inside the bond; the others reach it by chains.
        self.pivot = max(sorted(members), key=lambda m: sum(1 for o in self.members if o in cal.edges.get(m, {})))
        for m in members:
            p = cal.path(self.pivot, m, within) or cal.path(self.pivot, m)
            if p is None:
                continue
            self.via[m] = p
            self.to_m[m] = Chain([cal.edges[a][b] for a, b in zip(p, p[1:])])
            self.from_m[m] = Chain([cal.edges[b][a] for a, b in reversed(list(zip(p, p[1:])))])

    def calibrated(self, m: str) -> bool:
        return m in self.to_m

    def _pick(self, values: list[float]) -> float:
        if self.method == "floor":
            return min(values)
        if self.method == "average":
            return sum(values) / len(values)
        return max(values)

    def sat_scale(self, h: float) -> float:
        """How vivid the reference is at a hue, in the pivot's saturation (100 = the pivot's full)."""
        tops = []
        for m in self.to_m:
            hm, _ = self.to_m[m].color(h, 100)
            tops.append(self.from_m[m].color(hm, 100)[1])
        return self._pick(tops) if tops else 100.0

    def bri_scale(self) -> float:
        tops = [self.from_m[m].bri(255) for m in self.to_m]
        return self._pick(tops) if tops else 255.0

    def to_member(self, look: dict, m: str) -> dict:
        if self.method == "none" or not self.calibrated(m):
            return dict(look)
        out = dict(look)
        chain = self.to_m[m]
        if look.get("hs_color"):
            h, s = look["hs_color"]
            hp, sp = float(h), float(s) / 100 * self.sat_scale(float(h))
            hm, sm = chain.color(hp, sp)
            out["hs_color"] = [round(hm, 1), round(max(0.0, min(100.0, sm)), 1)]
        if look.get("brightness") is not None:
            bp = float(look["brightness"]) / 255 * self.bri_scale()
            out["brightness"] = int(max(1, min(255, round(chain.bri(bp)))))
        if look.get("color_temp_kelvin"):
            out["color_temp_kelvin"] = int(round(chain.kelvin(float(look["color_temp_kelvin"]))))
        return out

    def to_reference(self, look: dict, m: str) -> dict:
        """A member's look (set by hand, say) in the bond's terms."""
        if self.method == "none" or not self.calibrated(m):
            return dict(look)
        out = dict(look)
        chain = self.from_m[m]
        if look.get("hs_color"):
            hp, sp = chain.color(float(look["hs_color"][0]), float(look["hs_color"][1]))
            out["hs_color"] = [round(hp, 1), round(max(0.0, min(100.0, sp / self.sat_scale(hp) * 100)), 1)]
        if look.get("brightness") is not None:
            out["brightness"] = int(max(1, min(255, round(chain.bri(float(look["brightness"])) / self.bri_scale() * 255))))
        if look.get("color_temp_kelvin"):
            out["color_temp_kelvin"] = int(round(chain.kelvin(float(look["color_temp_kelvin"]))))
        return out

    def suggestions(self, cal: Calibration) -> list[tuple[str, str]]:
        """Members only reached through other lights: calibrating them directly is more precise."""
        out = []
        for m, p in self.via.items():
            if len(p) > 2:
                out.append((p[0], m))
        return out
