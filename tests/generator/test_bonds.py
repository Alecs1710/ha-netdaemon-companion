"""A bond's effect survives interruptions: late reports and changes by hand do not end it.

Home Assistant is not needed: its few imports are stubbed, and the bond is driven through its own methods."""

import asyncio
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2] / "custom_components"
sys.path.insert(0, str(ROOT))


def _stub(name, **attrs):
    mod = sys.modules.get(name) or types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


if "homeassistant" not in sys.modules:
    _stub("homeassistant")
    _stub("homeassistant.const", EVENT_STATE_CHANGED="state_changed")
    _stub("homeassistant.core", Event=object, HomeAssistant=object, callback=lambda f: f)
    _stub("homeassistant.helpers")
    _stub("homeassistant.helpers.storage", Store=object)
    pkg = types.ModuleType("companion")
    pkg.__path__ = [str(ROOT / "companion")]
    sys.modules.setdefault("companion", pkg)

from companion import bonds  # noqa: E402
from companion import effects as fx  # noqa: E402

FIREPLACE = fx.normalize_effect(next(e for e in fx.BUILT_IN if e["id"] == "fireplace"))
BREATHE = fx.normalize_effect(next(e for e in fx.BUILT_IN if e["id"] == "breathe"))


class Ctx:
    def __init__(self, user_id=None, id="c"):
        self.user_id, self.id = user_id, id


class State:
    def __init__(self, state="on", user_id=None, **attrs):
        self.state, self.attributes, self.context = state, attrs, Ctx(user_id)


class Driver:
    def __init__(self, look):
        self.look, self.ours, self.expect = look, [], None

    def current(self):
        return dict(self.look)

    def is_echo(self, context, actual):
        return False


class Pass:
    def to_reference(self, look, entity_id):
        return dict(look)

    def to_member(self, look, entity_id):
        return dict(look)


class TestBond(bonds.Bond):
    transform = Pass()
    kind = "light"


def bond(effect, member_look):
    b = TestBond.__new__(TestBond)
    b.effect = effect
    b.look = {"on": True, "brightness": 200, "hs_color": [20, 100]}
    b.hub = types.SimpleNamespace(effects={"fireplace": FIREPLACE, "breathe": BREATHE}, driver=lambda e: driver)
    driver = Driver(member_look)
    b._fx = [object()] if effect else []
    b._pending, b._kept, b._applies, b._apply_paused_until = {}, {}, __import__("collections").deque(maxlen=bonds.LOOP_LIMIT), 0
    b.d = {"manual": "apply"}
    b.hass = types.SimpleNamespace(loop=types.SimpleNamespace(call_later=lambda *a: types.SimpleNamespace(cancel=lambda: None)),
                                   async_create_task=lambda c: c.close())
    b._friendly = lambda e: e
    b.trace = lambda *a, **k: None
    b.changes = []

    async def set_look(change, source=None, why=""):
        b.changes.append(change)
    b.set_look = set_look
    return b


class BondEffectTests(unittest.TestCase):
    def test_late_reports_during_an_effect_are_not_changes_by_hand(self):
        b = bond("fireplace", {"on": True, "brightness": 90, "hs_color": [200, 100]})
        b.member_changed("light.a", State(brightness=90, hs_color=(200, 100), color_mode="hs", supported_color_modes=["hs"]))
        self.assertEqual({}, b._pending)  # nothing scheduled: the next frame puts the effect back

    def test_a_persons_change_during_an_effect_is_still_noticed(self):
        b = bond("fireplace", {"on": True, "brightness": 90})
        b.member_changed("light.a", State(user_id="me", brightness=90, color_mode="brightness", supported_color_modes=["brightness"]))
        self.assertIn("light.a", b._pending)

    def test_applying_a_change_keeps_an_effect_with_colours_of_its_own(self):
        b = bond("fireplace", {"on": True, "brightness": 90, "hs_color": [200, 100], "effect": None})
        asyncio.run(b.resolve("light.a", "apply", "setting: apply"))
        self.assertEqual([{"on": True, "brightness": 90}], b.changes)  # no colour, no "effect": None

    def test_applying_a_change_gives_a_colour_effect_its_new_colour(self):
        b = bond("breathe", {"on": True, "brightness": 90, "hs_color": [200, 100], "effect": "None"})
        asyncio.run(b.resolve("light.a", "apply", "setting: apply"))
        self.assertEqual([{"on": True, "brightness": 90, "hs_color": [200, 100]}], b.changes)

    def test_a_bulbs_own_effect_takes_over(self):
        b = bond("fireplace", {"on": True, "brightness": 90, "effect": "Candle (bulb)"})
        asyncio.run(b.resolve("light.a", "apply", "setting: apply"))
        self.assertEqual("Candle (bulb)", b.changes[0]["effect"])

    def test_without_an_effect_the_members_effect_still_applies(self):
        b = bond(None, {"on": True, "brightness": 90, "effect": "None"})
        asyncio.run(b.resolve("light.a", "apply", "setting: apply"))
        self.assertIn("effect", b.changes[0])


if __name__ == "__main__":
    unittest.main()
