"""Removing a light removes its Companion light and archives its settings. Companion must not take its own light
(which still reports while it is being removed) for a new one.

Home Assistant is replaced by small stand-ins for its registry, states and events."""
import asyncio
import enum
import importlib
import pathlib
import sys
import types
import unittest
from unittest import mock

PKG = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"
LIMIT = 30  # more Companion lights than this is the endless loop


class Hider(enum.Enum):
    INTEGRATION = "integration"


class Entry(types.SimpleNamespace):
    def __init__(self, entity_id, platform, unique_id, **more):
        super().__init__(**{"entity_id": entity_id, "platform": platform, "unique_id": unique_id, "domain": "light", "disabled_by": None,
                            "hidden_by": None, "name": None, "original_name": None, "device_id": None, "icon": None, "has_entity_name": False, **more})


class Registry:
    def __init__(self, hass):
        self.hass, self.entities = hass, {}

    def async_get(self, entity_id):
        return self.entities.get(entity_id)

    def async_remove(self, entity_id):
        self.entities.pop(entity_id)
        self.hass.entry_removed(entity_id)

    def async_update_entity(self, entity_id, **change):
        vars(self.entities[entity_id]).update(change)


class LightEntity:
    hass = None
    capability_attributes = {}

    def async_write_ha_state(self):
        self.hass.report(self.entity_id, {**self.capability_attributes, **self.extra_state_attributes})



def load():
    core = {"Context": object, "Event": object, "HomeAssistant": object, "callback": lambda f: f}
    names = {
        "homeassistant": {}, "homeassistant.components": {},
        "homeassistant.components.light": {
            **{f"ATTR_{k}": k.lower() for k in ("BRIGHTNESS", "COLOR_TEMP_KELVIN", "EFFECT", "HS_COLOR", "RGB_COLOR", "TRANSITION", "XY_COLOR")},
            "ColorMode": enum.Enum("ColorMode", {"HS": "hs", "ONOFF": "onoff", "COLOR_TEMP": "color_temp"}),
            "LightEntity": LightEntity, "LightEntityFeature": types.SimpleNamespace(EFFECT=4, TRANSITION=32)},
        "homeassistant.config_entries": {"ConfigEntry": object},
        "homeassistant.const": {"EVENT_STATE_CHANGED": "state_changed"},
        "homeassistant.core": core,
        "homeassistant.helpers": {},
        "homeassistant.helpers.device_registry": {"EVENT_DEVICE_REGISTRY_UPDATED": "device", "async_get": lambda h: types.SimpleNamespace(async_get=lambda i: None)},
        "homeassistant.helpers.entity_registry": {"EVENT_ENTITY_REGISTRY_UPDATED": "registry", "async_get": lambda h: h.reg, "RegistryEntryHider": Hider},
        "homeassistant.helpers.entity_platform": {"AddEntitiesCallback": object},
        "homeassistant.helpers.storage": {"Store": lambda *a, **k: types.SimpleNamespace(async_delay_save=lambda *a: None)},
        "homeassistant.util": {}, "homeassistant.util.color": {},
    }
    modules = {}
    for name, values in names.items():
        modules[name] = types.ModuleType(name)
        vars(modules[name]).update(values)
    for name, module in modules.items():
        if "." in name:
            parent, child = name.rsplit(".", 1)
            setattr(modules[parent], child, module)
    package = types.ModuleType("companion_removal")
    package.__path__ = [str(PKG)]
    modules["companion_removal"] = package
    return modules, package


MODULES, _ = load()
with mock.patch.dict(sys.modules, MODULES):
    light = importlib.import_module("companion_removal.light")
    lights = importlib.import_module("companion_removal.lights")
    bonds = importlib.import_module("companion_removal.bonds")


class Hass:
    """Registry, states and events; what is added or removed happens a moment later, as in Home Assistant."""
    def __init__(self, *originals):
        self.is_running = True
        self.reg, self.data, self.listeners, self.state, self.entities, self.later = Registry(self), {}, {}, {}, {}, []
        self.states = types.SimpleNamespace(get=self.state.get, async_all=lambda d: list(self.state.values()))
        self.bus = types.SimpleNamespace(async_listen=self.listen, async_fire=lambda *a: None)
        self.hub = lights.LightHub(self, pathlib.Path("."))
        self.data[light.DOMAIN] = types.SimpleNamespace(lights=self.hub, hass=self, bonds=types.SimpleNamespace(bond_of=lambda e: None))
        for o in originals:
            self.reg.entities[o] = Entry(o, "matter", o)
            self.state[o] = types.SimpleNamespace(entity_id=o, state="on", attributes={}, context=None)

    def listen(self, event, func):
        self.listeners[event] = func
        return lambda: None

    def start(self):
        entry = types.SimpleNamespace(async_on_unload=lambda f: None)
        asyncio.run(light.async_setup_entry(self, entry, lambda new: self.later.extend((self.added, w) for w in new)))
        self.run()

    def run(self):
        for _ in range(500):
            if not self.later:
                return
            func, arg = self.later.pop(0)
            func(arg)
            if len(self.entities) > LIMIT:
                raise AssertionError("Companion lights of Companion lights, without end")

    def added(self, w):
        w.hass = self
        self.entities[w.entity_id] = w
        self.reg.entities.setdefault(w.entity_id, Entry(w.entity_id, "companion", w._attr_unique_id))
        asyncio.run(w.async_added_to_hass())
        w.async_write_ha_state()

    def report(self, entity_id, attributes):
        self.state[entity_id] = st = types.SimpleNamespace(entity_id=entity_id, state="on", attributes=attributes, context=None)
        self.hub._on_state(types.SimpleNamespace(data={"entity_id": entity_id, "new_state": st, "old_state": st}))

    def entry_removed(self, entity_id):
        self.listeners.get("registry", lambda e: None)(types.SimpleNamespace(data={"action": "remove", "entity_id": entity_id}))
        if entity_id in self.entities:
            self.entities[entity_id].async_write_ha_state()  # one more report before it is taken away
        elif entity_id in self.state:
            self.report(entity_id, {})
        self.later.append((self.take_away, entity_id))

    def take_away(self, entity_id):
        self.state.pop(entity_id, None)
        if (w := self.entities.pop(entity_id, None)) is not None:
            asyncio.run(w.async_will_remove_from_hass())


class LightRemovalTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(sys.modules, MODULES)
        patch.start()
        self.addCleanup(patch.stop)

    def ours(self, hass):
        return sorted(e.entity_id for e in hass.reg.entities.values() if e.platform == "companion")

    def test_removing_a_light_removes_its_companion_light_and_adds_nothing(self):
        hass = Hass("light.a", "light.b")
        hass.start()
        self.assertEqual(["light.a_companion", "light.b_companion"], self.ours(hass))
        hass.reg.async_remove("light.a")
        hass.run()
        self.assertEqual(["light.b_companion"], self.ours(hass))
        self.assertEqual(["light.b"], list(hass.hub.wrappers))
        self.assertEqual({}, hass.hub.archive.entries)

    def test_a_light_that_is_added_again_gets_a_companion_light_again(self):
        hass = Hass("light.a")
        hass.start()
        hass.reg.async_remove("light.a")
        hass.run()
        hass.reg.entities["light.a"] = Entry("light.a", "matter", "new")
        hass.state["light.a"] = types.SimpleNamespace(entity_id="light.a", state="on", attributes={}, context=None)
        hass.listeners["registry"](types.SimpleNamespace(data={"action": "create", "entity_id": "light.a"}))
        hass.run()
        self.assertEqual(["light.a_companion"], self.ours(hass))

    def test_leftovers_are_removed_at_start(self):
        hass = Hass("light.a")
        chain = ["light.a_companion", "light.a_companion_companion", "light.x_companion_companion"]
        for e, orig in zip(chain, ["light.a", "light.a_companion", "light.x_companion"]):
            hass.reg.entities[e] = Entry(e, "companion", f"light_{orig}", hidden_by=Hider.INTEGRATION, name="A (base)")
        hass.hub.hidden = ["light.a", *chain]
        hass.hub.renamed = {"light.a_companion": {"prev": None, "applied": "A (base)"}}
        hass.start()
        self.assertEqual(["light.a_companion"], self.ours(hass))
        self.assertIsNone(hass.reg.async_get("light.a_companion").hidden_by)
        self.assertIsNone(hass.reg.async_get("light.a_companion").name)
        self.assertEqual(["light.a"], hass.hub.hidden)

    def test_a_removed_light_is_forgotten_but_keeps_its_calibration(self):
        hass = Hass("light.a", "light.b")
        hass.start()
        hass.hub.settings["no_effects"] = ["light.a", "light.b"]
        hass.hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 1}]})
        self.assertTrue(hass.hub.exists("light.a"))
        hass.reg.async_remove("light.a")
        hass.run()
        self.assertFalse(hass.hub.exists("light.a"))
        self.assertTrue(hass.hub.exists("light.b"))
        self.assertEqual(["light.b"], hass.hub.settings["no_effects"])
        self.assertEqual(1, len(hass.hub.pairs))

    def test_calibration_follows_a_new_entity_id(self):
        hass = Hass("light.a", "light.b")
        hass.hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 1}]})
        hass.hub.save_pair({"a": "light.c", "b": "light.b", "bright": [{"a": 2, "b": 2}]})  # an earlier light's
        hass.hub.renamed_light("light.a", "light.c")
        self.assertEqual([("light.c", "light.b", [{"a": 1, "b": 1}])], [(p["a"], p["b"], p["bright"]) for p in hass.hub.pairs])


class BondMembersTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(sys.modules, MODULES)
        patch.start()
        self.addCleanup(patch.stop)
        self.hass = Hass("light.a", "light.b", "light.c")
        self.hass.loop = types.SimpleNamespace(call_soon=lambda f: f())
        self.hass.async_create_task = lambda c: asyncio.run(c)
        self.manager = bonds.BondManager(self.hass, pathlib.Path("."), self.hass.hub)
        self.manager.trace = lambda *a, **k: None

    def load(self, *members, **more):
        async def saved():
            return {"bonds": {"x": {"members": list(members), "look": {"on": False}, **more}}}

        self.manager._state.async_load = saved
        asyncio.run(self.manager.async_load())
        for b in self.manager.bonds.values():
            b.refresh = lambda: None
        return self.manager.bonds.get("x")

    def registry(self, **data):
        self.hass.listeners["entity_registry_updated"](types.SimpleNamespace(data=data))

    def remove_light(self, entity_id):
        # The bond listener is registered before the light platform's listener.
        self.registry(action="remove", entity_id=entity_id)
        self.hass.reg.async_remove(entity_id)
        self.hass.run()
        return next(k for k, v in self.hass.hub.archive.entries.items() if v["entity_id"] == entity_id)

    def restore(self, key, target):
        with mock.patch.object(bonds.Bond, "refresh"):
            asyncio.run(self.hass.hub.archive.import_to(key, target, self.manager))

    def test_reused_id_inherits_nothing_until_import(self):
        hub = self.hass.hub
        self.hass.reg.entities["light.a"].name = "Lamp"
        self.hass.start()
        self.load("light.a", "light.b", settings={"effect_speed": 3})
        hub.settings["no_effects"] = ["light.a"]
        hub.set_light_effect_settings("light.a", 2, "reverse")
        hub.driver("light.a").modes = {"": {"hs_color": [30, 50]}}
        hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 2}]})
        key = self.remove_light("light.a")
        self.assertEqual({}, self.manager.bonds)
        self.assertEqual([], hub.calibration.pairs)
        self.assertFalse(hub.exists(key))
        self.assertEqual([key, "light.b"], hub.archive.entries[key]["bond"]["members"])
        self.assertEqual("Lamp", hub.archive.info()[0]["name"])
        self.hass.reg.entities["light.a"] = Entry("light.a", "matter", "new")
        self.hass.listeners["registry"](types.SimpleNamespace(data={"action": "create", "entity_id": "light.a"}))
        self.hass.run()
        self.assertEqual("light.a", hub.archive.info()[0]["match"])
        self.assertEqual(1, hub.driver("light.a").effect_speed)
        self.assertEqual({}, hub.driver("light.a").modes)
        self.assertIsNone(hub.pair("light.a", "light.b"))
        self.assertEqual([], hub.settings["no_effects"])
        self.restore(key, "light.a")
        self.assertEqual({}, hub.archive.entries)
        self.assertEqual(3, self.manager.bond_of("light.a").d["effect_speed"])
        self.assertEqual(["light.a"], hub.settings["no_effects"])
        self.assertEqual(2, hub.driver("light.a").effect_speed)
        self.assertEqual("reverse", hub.driver("light.a").effect_direction)
        self.assertEqual([30, 50], hub.driver("light.a").modes[""]["hs_color"])
        self.assertEqual([{"a": 1, "b": 2}], hub.pair("light.a", "light.b")["bright"])

    def test_both_removed_then_imported_into_different_lights(self):
        self.hass.start()
        self.load("light.a", "light.b")
        hub = self.hass.hub
        hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 2}]})
        a, b = self.remove_light("light.a"), self.remove_light("light.b")
        self.assertEqual([a, b], hub.archive.entries[b]["bond"]["members"])
        self.assertIsNotNone(hub.pair(a, b))
        self.restore(b, "light.c")
        self.assertEqual({}, self.manager.bonds)
        self.hass.reg.entities["light.d"] = Entry("light.d", "matter", "new")
        self.hass.listeners["registry"](types.SimpleNamespace(data={"action": "create", "entity_id": "light.d"}))
        self.hass.run()
        self.restore(a, "light.d")
        self.assertIsNotNone(hub.pair("light.d", "light.c"))
        self.assertEqual({"light.d", "light.c"}, set(self.manager.bond_of("light.c").members))

    def test_delete_removes_only_that_lights_references(self):
        self.hass.start()
        self.load("light.a", "light.b")
        hub = self.hass.hub
        hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 2}]})
        a, b = self.remove_light("light.a"), self.remove_light("light.b")
        hub.archive.delete(a)
        self.assertEqual([], hub.pairs)
        self.assertEqual([b], list(hub.archive.entries))
        self.assertEqual([b], hub.archive.entries[b]["bond"]["members"])
        with self.assertRaises(ValueError):
            hub.archive.delete("light.c")

    def test_exclusions_alone_are_saved_and_restored(self):
        self.hass.start()
        self.load("light.b", "light.c")
        hub = self.hass.hub
        hub.settings["no_bonds"] = ["light.a"]
        hub.settings["no_effects"] = ["light.a"]
        key = self.remove_light("light.a")
        self.assertEqual(["no_bonds", "no_effects"], hub.archive.info()[0]["left_out"])
        self.assertEqual([], hub.settings["no_bonds"])
        self.assertEqual([], hub.settings["no_effects"])
        self.hass.reg.entities["light.d"] = Entry("light.d", "matter", "new")
        self.hass.listeners["registry"](types.SimpleNamespace(data={"action": "create", "entity_id": "light.d"}))
        self.hass.run()
        self.restore(key, "light.d")
        self.assertEqual(["light.d"], hub.settings["no_bonds"])
        self.assertEqual(["light.d"], hub.settings["no_effects"])

    def test_both_members_missing_at_startup_share_archive_keys(self):
        self.load("light.old", "light.other", registered=["light.old", "light.other"])
        self.assertEqual({}, self.manager.bonds)
        entries = self.hass.hub.archive.entries
        self.assertEqual(2, len(entries))
        for entry in entries.values():
            self.assertEqual(set(entries), set(entry["bond"]["members"]))

    def test_import_keeps_targets_bond(self):
        self.hass.start()
        self.load("light.a", "light.b")
        key = self.remove_light("light.a")
        self.manager.bonds["new"] = bonds.Bond(self.manager, "new", {"members": ["light.b", "light.c"]})
        self.restore(key, "light.c")
        self.assertEqual(["new"], list(self.manager.bonds))
        self.assertEqual(["light.b", "light.c"], self.manager.bonds["new"].members)

    def test_offline_removal_uses_saved_identity_and_mode_colours(self):
        self.hass.start()
        hub = self.hass.hub
        self.hass.reg.entities["light.a"].name = "Lamp"
        hub.wrappers["light.a"].device_entry = types.SimpleNamespace(identifiers={("test", "one")})
        hub.archive.remember("light.a")
        hub.driver("light.a").modes = {"": {"color_temp_kelvin": 3000}}
        saved = hub._persist()
        self.hass = Hass("light.b", "light.c")
        hub = self.hass.hub
        hub._store.async_load = mock.AsyncMock(return_value=saved)
        self.hass.async_add_executor_job = mock.AsyncMock(return_value=[])
        asyncio.run(hub.async_load())
        self.manager = bonds.BondManager(self.hass, pathlib.Path("."), hub)
        self.load("light.b", "light.c")
        self.hass.start()
        hub.wrappers["light.c"].device_entry = types.SimpleNamespace(identifiers={("test", "one")})
        entry, = hub.archive.info()
        self.assertEqual(("Lamp", "light.c", 1), (entry["name"], entry["match"], entry["modes"]))
        self.assertNotIn("light.a", hub._persist()["known"])
        self.assertIn(entry["key"], hub._persist()["archive"])

    def test_legacy_missing_calibration_waits_for_startup_and_skips_disabled_lights(self):
        hub = self.hass.hub
        self.hass.is_running = False
        self.hass.reg.entities["light.b"].disabled_by = "user"
        pairs = [{"a": "light.old", "b": "light.b", "bright": [{"a": 1, "b": 2}]}]
        hub._store.async_load = mock.AsyncMock(return_value={"pairs": pairs})
        self.hass.async_add_executor_job = mock.AsyncMock(return_value=[])
        asyncio.run(hub.async_load())
        self.hass.start()
        self.assertEqual({}, hub.archive.entries)
        self.hass.listeners["homeassistant_started"](None)
        entry, = hub.archive.info()
        self.assertEqual("light.old", entry["entity_id"])
        self.assertIsNotNone(hub.pair(entry["key"], "light.b"))

    def test_import_rejoins_surviving_bond_and_preserves_unrelated_pairs(self):
        self.hass.reg.entities["light.d"] = Entry("light.d", "matter", "new")
        self.hass.start()
        hub = self.hass.hub
        bond = self.load("light.a", "light.b", "light.c")
        hub.save_pair({"a": "light.a", "b": "light.b", "bright": [{"a": 1, "b": 2}]})
        hub.save_pair({"a": "light.d", "b": "light.c", "bright": [{"a": 3, "b": 4}]})
        key = self.remove_light("light.a")
        with self.assertRaises(ValueError):
            self.restore(key, "light.missing")
        self.restore(key, "light.d")
        self.assertIs(bond, self.manager.bond_of("light.d"))
        self.assertEqual(2, len(hub.calibration.pairs))

    def test_import_does_not_join_a_former_partners_new_bond(self):
        self.hass.reg.entities["light.d"] = Entry("light.d", "matter", "new")
        self.hass.start()
        self.load("light.a", "light.b")
        key = self.remove_light("light.a")
        self.manager.bonds["new"] = bonds.Bond(self.manager, "new", {"members": ["light.b", "light.c"]})
        self.restore(key, "light.d")
        self.assertIsNone(self.manager.bond_of("light.d"))

    def test_a_removed_member_leaves_and_the_last_one_is_no_bond(self):
        bond = self.load("light.a", "light.b", "light.c")
        self.registry(action="remove", entity_id="light.a")
        self.assertEqual(["light.b", "light.c"], bond.members)
        self.registry(action="remove", entity_id="light.b")
        self.assertEqual({}, self.manager.bonds)

    def test_a_member_stays_with_its_new_entity_id(self):
        bond = self.load("light.a", "light.b", snapshots={"light.a": {"on": True}})
        self.registry(action="update", entity_id="light.new", old_entity_id="light.a")
        self.assertEqual(["light.new", "light.b"], bond.members)
        self.assertEqual({"light.new": {"on": True}}, bond.snapshots)
        self.registry(action="update", entity_id="light.b")  # another change: nothing to do
        self.assertEqual(["light.new", "light.b"], bond.members)

    def test_members_removed_while_companion_was_not_running_are_dropped_at_start(self):
        members = ["light.a", "light.gone", "light.yaml", "light.b"]
        bond = self.load(*members, registered=["light.a", "light.gone", "light.b"])
        self.assertEqual(["light.a", "light.yaml", "light.b"], bond.members)  # light.yaml never was in the registry
        self.assertEqual(["light.a", "light.b"], bond.persist()["registered"])


if __name__ == "__main__":
    unittest.main()
