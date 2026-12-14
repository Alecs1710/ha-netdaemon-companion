"""A bond's effect survives interruptions: late reports and changes by hand do not end it.

Home Assistant is not needed: its few imports are stubbed, and the bond is driven through its own methods."""

import asyncio
import pathlib
import sys
import types
import unittest
import unittest.mock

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
    b.hub = types.SimpleNamespace(effects={"fireplace": FIREPLACE, "breathe": BREATHE}, driver=lambda e: driver, plays=lambda e, fx: True)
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


class Hub:
    """Lights by what they can do; "white" ones can't show colours."""
    def __init__(self, **lights):
        self.caps = {f"light.{k}": v for k, v in lights.items()}
        self.settings = {"no_bonds": [], "no_effects": [], "bond_keep": "group"}
        self.effects = {"fireplace": FIREPLACE, "breathe": BREATHE}
        self.calibrating, self.calibration, self.pace, self.sent, self.wrappers = set(), None, 0.01, [], {}
        self.drivers = {e: self._driver(e) for e in self.caps}

    def _driver(self, e):
        return types.SimpleNamespace(stuck=False, send=lambda look, tr=None: self.sent.append((e, look)), stop_effect=lambda: None,
                                     current=lambda: {"on": True, "brightness": 50}, effect=None, modes={}, effect_speed=1.0,
                                     effect_direction="forward", drop_waiting=lambda: None)

    def driver(self, e):
        return self.drivers[e]

    def plays(self, e, effect):
        caps = self.caps[e]
        return e not in self.settings["no_effects"] and fx.fits(effect, {"dim": True, "color": caps == "color", "temp": True})

    def effect_id(self, name):
        return next((i for i, e in self.effects.items() if name in (i, e["name"])), None)

    def bond_defaults(self):
        return {}

    def frame_shown(self, e):
        pass


class LeftOutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hub = Hub(a="color", b="color", w="white")
        m = self.m = bonds.BondManager.__new__(bonds.BondManager)
        m.hub, m.bonds, m.questions = self.hub, {}, {}
        m.hass = types.SimpleNamespace(
            states=types.SimpleNamespace(get=lambda e: None),
            async_create_task=lambda c, *a: asyncio.get_running_loop().create_task(c),
            async_create_background_task=lambda c, name: asyncio.get_running_loop().create_task(c))
        m.changed = lambda *a, **k: None
        m.trace = lambda *a, **k: None
        self.patch = unittest.mock.patch.object(bonds.Bond, "transform", Pass())
        self.patch.start()
        self.addCleanup(self.patch.stop)

    async def asyncTearDown(self):
        for b in self.m.bonds.values():
            b.stop_tasks()

    async def bonded(self, *names, **settings):
        b = await self.m.bond([f"light.{n}" for n in names], settings or None)
        await asyncio.sleep(0.02)
        self.hub.sent.clear()
        return b

    async def play(self, b, effect):
        await b.set_look({"on": True, "brightness": 200, "hs_color": [20, 100], "effect": effect})
        await asyncio.sleep(0.05)

    async def test_a_light_that_cannot_play_the_effect_keeps_the_bonds_look(self):
        for mode in ("mirror", "independent"):
            b = await self.bonded("a", "w", mode=mode)
            await self.play(b, "Fireplace")
            self.assertEqual("fireplace", b.effect)
            white = [look for e, look in self.hub.sent if e == "light.w"]
            self.assertEqual([200], [look["brightness"] for look in white])  # once, steady
            self.assertTrue([1 for e, _ in self.hub.sent if e == "light.a"])
            await self.m.unbond(b.members[:])

    async def test_an_effect_no_member_can_play_is_ignored_and_the_rest_applies(self):
        self.hub.caps["light.b"] = "white"
        b = await self.bonded("b", "w")
        await self.play(b, "Fireplace")
        self.assertIsNone(b.effect)
        self.assertEqual(200, b.look["brightness"])

    async def test_a_light_left_out_of_effects_is_steady(self):
        self.hub.settings["no_effects"] = ["light.b"]
        b = await self.bonded("a", "b")
        await self.play(b, "Breathe")
        self.assertEqual(1, len([1 for e, _ in self.hub.sent if e == "light.b"]))

    async def test_the_effect_ends_when_the_last_light_that_plays_it_leaves(self):
        self.hub.caps["light.b"] = "white"
        b = await self.bonded("a", "b", "w")
        await self.play(b, "Fireplace")
        await b.remove(["light.a"])
        self.assertIsNone(b.effect)
        self.assertEqual([], b._fx)

    async def test_a_light_left_out_of_bonds_is_not_bonded(self):
        self.hub.settings["no_bonds"] = ["light.w"]
        with self.assertRaises(bonds.BondError):
            await self.m.bond(["light.a", "light.w"], start="light.a")
        self.assertEqual({}, self.m.bonds)
        b = await self.bonded("a", "b", "w")  # the others still are
        self.assertEqual(["light.a", "light.b"], b.members)

    async def test_leaving_a_light_out_takes_it_from_its_bond(self):
        b = await self.bonded("a", "b", "w")
        self.hub.settings["no_bonds"] = ["light.w"]
        await self.m.lights_changed()
        self.assertEqual(["light.a", "light.b"], b.members)


if __name__ == "__main__":
    unittest.main()
