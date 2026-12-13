"""Linked entities: one per pool slot Companion fills, on the right device, gone with its pool, its value kept."""
import asyncio
import importlib
import pathlib
import sys
import types
import unittest
from unittest import mock

PKG = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"


class Registry:
    """The entity registry, with the rules linked entities rely on."""

    def __init__(self):
        self.entities, self.kept, self.live = {}, {}, {}

    def async_get(self, entity_id):
        return self.entities.get(entity_id)

    def add(self, entity_id, platform, unique_id, device_id=None, name=None):
        self.entities[entity_id] = types.SimpleNamespace(entity_id=entity_id, domain=entity_id.split(".")[0], platform=platform,
                                                         unique_id=unique_id, device_id=device_id, original_name=name)

    def async_update_entity(self, entity_id, new_unique_id=None, **changes):
        if new_unique_id:
            changes["unique_id"] = new_unique_id
        vars(self.entities[entity_id]).update(changes)

    def async_remove(self, entity_id):
        del self.entities[entity_id]
        if entity_id in self.live:
            asyncio.get_running_loop().create_task(self.live.pop(entity_id).async_will_remove_from_hass())


registry = Registry()


class Entity:
    entity_id = hass = device_entry = None
    saved = {}

    @property
    def unique_id(self):
        return self._attr_unique_id

    @property
    def name(self):
        return self._attr_name

    def async_write_ha_state(self):
        pass

    async def async_added_to_hass(self):
        pass

    async def async_get_last_state(self):
        return types.SimpleNamespace(state=self.saved[self.entity_id]) if self.entity_id in self.saved else None


class Platform:
    def __init__(self, domain):
        self.domain = domain

    async def async_add_entities(self, entities):
        for e in entities:
            known = next((x for x in registry.entities.values() if (x.domain, x.unique_id) == (self.domain, e.unique_id)), None)
            e.entity_id = known.entity_id if known else e.entity_id
            registry.add(e.entity_id, "companion", e.unique_id, e.device_entry.id if e.device_entry else None, e.name)
            registry.live[e.entity_id] = e
            e.hass = True
            await e.async_added_to_hass()


def load_linked():
    device = lambda _id: types.SimpleNamespace(id=_id)  # noqa: E731
    names = {
        "voluptuous": {"Required": str},
        "homeassistant": {}, "homeassistant.components": {}, "homeassistant.helpers": {},
        "homeassistant.components.number": {"NumberEntity": type("NumberEntity", (), {}), "NumberMode": types.SimpleNamespace(AUTO="auto")},
        "homeassistant.components.select": {"SelectEntity": type("SelectEntity", (), {})},
        "homeassistant.components.sensor": {"SensorEntity": type("SensorEntity", (), {})},
        "homeassistant.components.switch": {"SwitchEntity": type("SwitchEntity", (), {})},
        "homeassistant.const": {"EntityCategory": types.SimpleNamespace(CONFIG="config", DIAGNOSTIC="diagnostic")},
        "homeassistant.core": {"Event": object, "HomeAssistant": object, "callback": lambda f: f},
        "homeassistant.helpers.config_validation": {"string": str},
        "homeassistant.helpers.device_registry": {"async_get": lambda _h: types.SimpleNamespace(async_get=device)},
        "homeassistant.helpers.entity_platform": {},
        "homeassistant.helpers.entity_registry": {"async_get": lambda _h: registry},
        "homeassistant.helpers.restore_state": {"RestoreEntity": Entity},
    }
    modules = {}
    for name, values in names.items():
        modules[name] = types.ModuleType(name)
        vars(modules[name]).update(values)
    for name in names:
        if "." in name:
            parent, _, child = name.rpartition(".")
            setattr(modules[parent], child, modules[name])
    package = types.ModuleType("companion_linked_test")
    package.__path__ = [str(PKG)]
    modules["companion_linked_test"] = package
    with mock.patch.dict(sys.modules, modules):
        return importlib.import_module("companion_linked_test.linked")


linked = load_linked()
MODE = {"name": "mode", "label": "Mode", "make": "select", "options": ["Smart", "Manual"], "default": "Smart"}
LIMIT = {"name": "limit", "label": "Limit", "make": "number", "min": 50, "max": 100, "step": 5, "unit": "%", "default": 80}
AWAY = {"name": "away", "label": "Away", "make": "switch"}
DEVICE = {"name": "device", "label": "Device", "make": "sensor"}


class Hass:
    async def async_add_executor_job(self, func, *args):
        return func(*args)

    def async_create_task(self, coro):
        self.task = asyncio.get_running_loop().create_task(coro)


class LinkedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        registry.__init__()
        Entity.saved = {}
        registry.add("switch.desk", "zha", "1", "desk_plug")
        self.slots = {"desk": [MODE, LIMIT, AWAY, DEVICE]}
        self.unsure = set()
        self.start()

    def start(self):
        self.store = types.SimpleNamespace(linked_ids={}, linked_entities=lambda: (
            [{"pool": p, "pool_name": p.title(), "slot": s, "on": f"switch.{p}"} for p, slots in self.slots.items() for s in slots], self.unsure))
        registry.live.clear()
        self.linked = linked.LinkedEntities(Hass(), self.store)
        self.linked.platforms = {d: Platform(d) for d in linked.KINDS}

    def made(self):
        return {e.entity_id: e for e in registry.entities.values() if e.platform == "companion"}

    async def sync(self, *args):
        await self.linked.sync(*args)
        await asyncio.sleep(0)

    async def test_made_on_the_device_with_their_start_values(self):
        await self.sync()
        self.assertEqual({"select.desk_mode", "number.desk_limit", "switch.desk_away", "sensor.desk_device"}, set(self.made()))
        self.assertEqual({"desk_plug"}, {e.device_id for e in self.made().values()})
        self.assertEqual("Mode", self.made()["select.desk_mode"].original_name)
        live = registry.live
        self.assertEqual(("Smart", 80, False, None), (live["select.desk_mode"]._attr_current_option, live["number.desk_limit"]._attr_native_value,
                                                      live["switch.desk_away"]._attr_is_on, live["sensor.desk_device"]._attr_native_value))
        self.assertEqual("select.desk_mode", self.store.linked_ids[("desk", "mode")])
        await live["sensor.desk_device"].async_set_value("x" * 300)
        self.assertEqual(255, len(live["sensor.desk_device"]._attr_native_value))

    async def test_without_a_device_the_name_says_what_it_is_about(self):
        registry.entities["switch.desk"].device_id = None
        await self.sync()
        self.assertEqual(("Desk Mode", None), (self.made()["select.desk_mode"].original_name, self.made()["select.desk_mode"].device_id))
        # The entity joins a device later.
        registry.entities["switch.desk"].device_id = "desk_plug"
        self.linked.registry_changed(types.SimpleNamespace(data={"entity_id": "switch.desk", "action": "update", "changes": {"device_id": None}}))
        await self.linked.hass.task
        self.assertEqual(("Mode", "desk_plug"), (self.made()["select.desk_mode"].original_name, self.made()["select.desk_mode"].device_id))

    async def test_values_come_back_after_a_restart_if_they_still_fit(self):
        Entity.saved = {"select.desk_mode": "Manual", "number.desk_limit": "65.0", "switch.desk_away": "on", "sensor.desk_device": "Phone"}
        await self.sync()
        live = registry.live
        self.assertEqual(("Manual", 65, True, "Phone"), (live["select.desk_mode"]._attr_current_option, live["number.desk_limit"]._attr_native_value,
                                                         live["switch.desk_away"]._attr_is_on, live["sensor.desk_device"]._attr_native_value))
        Entity.saved = {"select.desk_mode": "Gone", "number.desk_limit": "500", "switch.desk_away": "unavailable", "sensor.desk_device": "unknown"}
        self.start()
        await self.sync()
        live = registry.live
        self.assertEqual(("Smart", 80, False, None), (live["select.desk_mode"]._attr_current_option, live["number.desk_limit"]._attr_native_value,
                                                      live["switch.desk_away"]._attr_is_on, live["sensor.desk_device"]._attr_native_value))

    async def test_changed_slots_keep_the_entity_and_removed_ones_take_it_away(self):
        await self.sync()
        mode, limit = registry.live["select.desk_mode"], registry.live["number.desk_limit"]
        await mode.async_select_option("Manual")
        self.slots["desk"] = [{**MODE, "options": ["Smart", "Off"], "label": "Plug mode"}, {**LIMIT, "max": 70}]
        await self.sync()
        self.assertIs(mode, registry.live["select.desk_mode"])
        self.assertEqual(("Smart", 70), (mode._attr_current_option, limit._attr_native_value))
        self.assertEqual("Plug mode", self.made()["select.desk_mode"].original_name)
        self.assertEqual({"select.desk_mode", "number.desk_limit"}, set(self.made()))
        self.slots["desk"] = [{**AWAY, "name": "mode"}]  # the same slot, now another kind
        await self.sync()
        self.assertEqual({"switch.desk_mode"}, set(self.made()))
        self.assertEqual({("desk", "mode"): "switch.desk_mode"}, self.store.linked_ids)

    async def test_a_renamed_pool_keeps_its_entities(self):
        await self.sync()
        mode = registry.live["select.desk_mode"]
        self.slots = {"office": self.slots["desk"]}
        registry.add("switch.office", "zha", "2", "desk_plug")
        await self.sync(("desk", "office"))
        self.assertIs(mode, registry.live["select.desk_mode"])
        self.assertEqual("linked:office:mode", self.made()["select.desk_mode"].unique_id)
        self.assertEqual("select.desk_mode", self.store.linked_ids[("office", "mode")])
        self.assertEqual(4, len(self.made()))

    async def test_gone_pools_are_cleaned_up_after_a_restart_but_unreadable_ones_are_not(self):
        await self.sync()
        self.slots, self.unsure = {}, {"desk"}
        await self.sync()
        self.assertEqual(4, len(self.made()))
        self.start()
        await self.sync()
        self.assertEqual(4, len(self.made()))
        self.unsure = set()
        self.start()
        await self.sync()
        self.assertEqual({}, self.made())
        self.assertIn("switch.desk", registry.entities)

    async def test_one_removed_by_hand_comes_back_with_the_next_change(self):
        await self.sync()
        registry.async_remove("select.desk_mode")
        await asyncio.sleep(0)
        self.assertNotIn(("desk", "mode"), self.linked.entities)
        await self.sync()
        self.assertIn("select.desk_mode", self.made())


if __name__ == "__main__":
    unittest.main()
