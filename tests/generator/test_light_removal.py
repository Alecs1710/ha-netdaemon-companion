"""Removing a light removes its Companion light, and nothing else happens: Companion must not take its own light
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


class Hass:
    """Registry, states and events; what is added or removed happens a moment later, as in Home Assistant."""
    def __init__(self, *originals):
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


if __name__ == "__main__":
    unittest.main()
