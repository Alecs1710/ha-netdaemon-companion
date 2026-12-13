"""Linked entities: what Companion makes for a pool's slots (a mode, a limit, a switch, a text to show), on the
device the pool is about instead of as separate helpers.

A blueprint slot with "make" says what to make and "on" names the slot whose device it goes on. There is one
entity per pool made from that blueprint; it goes away with its pool or slot, and follows its device.
"""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_platform, entity_registry as er
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN

PREFIX = "linked:"
NO_VALUE = ("unknown", "unavailable")
MAX_STATE = 255  # Home Assistant's longest state


def unique_id(pool: str, slot: str) -> str:
    return f"{PREFIX}{pool}:{slot}"


class LinkedEntities:
    """Keeps the linked entities in line with the saved pools and blueprints."""

    def __init__(self, hass: HomeAssistant, store) -> None:
        self.hass = hass
        self.store = store
        self.platforms: dict[str, entity_platform.EntityPlatform] = {}
        self.entities: dict[tuple[str, str], LinkedEntity] = {}
        self._anchors: set[str] = set()
        self._lock = asyncio.Lock()

    @callback
    def platform_ready(self) -> None:
        """Called by each platform's async_setup_entry."""
        platform = entity_platform.async_get_current_platform()
        self.platforms[platform.domain] = platform

    async def sync(self, renamed: tuple[str, str] | None = None) -> None:
        """Make, change and remove linked entities. renamed: a pool's (old, new) id; its entities stay the same."""
        async with self._lock:
            wanted, unsure = await self.hass.async_add_executor_job(self.store.linked_entities)
            if renamed:
                self._rename(*renamed)
            registry = er.async_get(self.hass)
            by_key = {(w["pool"], w["slot"]["name"]): w for w in wanted}
            for key, entity in list(self.entities.items()):
                if key[0] not in unsure and (key not in by_key or by_key[key]["slot"]["make"] != entity.kind):
                    del self.entities[key]
                    if registry.async_get(entity.entity_id):
                        registry.async_remove(entity.entity_id)
            # Left from before a restart, with their pool or slot gone since.
            live = {e.entity_id for e in self.entities.values()}
            for entry in [e for e in registry.entities.values() if e.platform == DOMAIN and e.unique_id.startswith(PREFIX)]:
                pool, _, slot = entry.unique_id[len(PREFIX):].partition(":")
                w = by_key.get((pool, slot))
                if entry.entity_id not in live and pool not in unsure and (w is None or w["slot"]["make"] != entry.domain):
                    registry.async_remove(entry.entity_id)
            self._anchors = {w["on"] for w in wanted if w["on"]}
            new: dict[str, list[LinkedEntity]] = {}
            for key, w in by_key.items():
                device_id = self.device_of(w["on"])
                if (entity := self.entities.get(key)) is not None:
                    entity.change(w)
                    entry = registry.async_get(entity.entity_id)
                    if entry is not None and (entry.device_id, entry.original_name) != (device_id, entity.name):
                        registry.async_update_entity(entity.entity_id, device_id=device_id, original_name=entity.name)
                elif w["slot"]["make"] in self.platforms:
                    entity = self.entities[key] = KINDS[w["slot"]["make"]](self, w, device_id)
                    new.setdefault(entity.kind, []).append(entity)
            for domain, entities in new.items():
                await self.platforms[domain].async_add_entities(entities)
            self.refresh_ids()

    @callback
    def refresh_ids(self) -> None:
        """Tell the store the ids the entities really have (you can rename them in Home Assistant)."""
        self.store.linked_ids = {
            (pool, slot): entry.entity_id
            for entry in er.async_get(self.hass).entities.values()
            if entry.platform == DOMAIN and entry.unique_id.startswith(PREFIX)
            for pool, _, slot in [entry.unique_id[len(PREFIX):].partition(":")]
        }

    def device_of(self, entity_id: str | None) -> str | None:
        entry = er.async_get(self.hass).async_get(entity_id) if entity_id else None
        return entry.device_id if entry else None

    def _rename(self, old: str, new: str) -> None:
        registry = er.async_get(self.hass)
        for key in [k for k in self.entities if k[0] == old]:
            entity = self.entities.pop(key)
            entity.move(new)
            self.entities[(new, key[1])] = entity
            if registry.async_get(entity.entity_id):
                registry.async_update_entity(entity.entity_id, new_unique_id=entity.unique_id)

    @callback
    def registry_changed(self, event: Event) -> None:
        """Follow the entity whose device we are on, and renames of our own entities."""
        entity_id = event.data.get("entity_id", "")
        changes = event.data.get("changes") or {}
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == DOMAIN and entry.unique_id.startswith(PREFIX):
            if "entity_id" in changes:
                self.refresh_ids()
        elif entity_id in self._anchors and (event.data.get("action") == "create" or "device_id" in changes):
            self.hass.async_create_task(self.sync())


class LinkedEntity(RestoreEntity):
    """One linked entity. Its last value comes back after a restart."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.CONFIG
    kind = ""

    def __init__(self, manager: LinkedEntities, wanted: dict[str, Any], device_id: str | None) -> None:
        self._manager = manager
        self._pool, self._slot = wanted["pool"], wanted["slot"]["name"]
        self._attr_unique_id = unique_id(self._pool, self._slot)
        self.entity_id = f"{self.kind}.{self._pool}_{self._slot}"
        # On the device itself, as Home Assistant's own helpers do, without joining Companion to that device.
        if device_id:
            self.device_entry = dr.async_get(manager.hass).async_get(device_id)
        self._configure(wanted)
        self._start(wanted["slot"].get("default"))

    def _configure(self, wanted: dict[str, Any]) -> None:
        slot = wanted["slot"]
        label = slot["label"] or slot["name"]
        # Without a device there is nothing else in the name that says what it is about.
        self._attr_name = label if wanted["on"] and self._manager.device_of(wanted["on"]) else f"{wanted['pool_name']} {label}"
        self._attr_icon = slot.get("icon")
        self._options(slot)

    @callback
    def change(self, wanted: dict[str, Any]) -> None:
        self._configure(wanted)
        if self.hass:  # not while it is disabled
            self.async_write_ha_state()

    @callback
    def move(self, pool: str) -> None:
        self._pool = pool
        self._attr_unique_id = unique_id(pool, self._slot)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._manager.entities[(self._pool, self._slot)] = self  # also after Home Assistant re-adds it under a new id
        last = await self.async_get_last_state()
        if last is not None and last.state not in NO_VALUE:
            self._restore(last.state)

    async def async_will_remove_from_hass(self) -> None:
        # Removed by hand: the next sync makes it again.
        if self._manager.entities.get((self._pool, self._slot)) is self:
            del self._manager.entities[(self._pool, self._slot)]

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Renamed in Home Assistant: nothing here depends on the id, so it need not be removed and added again."""

    def _options(self, slot: dict[str, Any]) -> None:
        """Take the settings of the slot."""

    def _start(self, default: Any) -> None:
        """The value before anything was chosen."""

    def _restore(self, state: str) -> None:
        """The value from before the restart."""


class LinkedSelect(LinkedEntity, SelectEntity):
    kind = "select"

    def _options(self, slot: dict[str, Any]) -> None:
        self._attr_options = list(slot["options"])
        if getattr(self, "_attr_current_option", None) not in (None, *self._attr_options):
            self._start(slot.get("default"))  # the chosen option was taken out of the blueprint

    def _start(self, default: Any) -> None:
        self._attr_current_option = default or self._attr_options[0]

    def _restore(self, state: str) -> None:
        if state in self._attr_options:
            self._attr_current_option = state

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self.async_write_ha_state()


class LinkedNumber(LinkedEntity, NumberEntity):
    kind = "number"
    _attr_mode = NumberMode.AUTO

    def _options(self, slot: dict[str, Any]) -> None:
        self._attr_native_min_value = slot["min"]
        self._attr_native_max_value = slot["max"]
        self._attr_native_step = slot["step"]
        self._attr_native_unit_of_measurement = slot.get("unit")
        if (value := getattr(self, "_attr_native_value", None)) is not None:
            self._attr_native_value = min(max(value, slot["min"]), slot["max"])

    def _start(self, default: Any) -> None:
        self._attr_native_value = self._attr_native_min_value if default is None else default

    def _restore(self, state: str) -> None:
        try:
            value = float(state)
        except ValueError:
            return
        if self._attr_native_min_value <= value <= self._attr_native_max_value:
            self._attr_native_value = int(value) if value == int(value) else value

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = int(value) if value == int(value) else value
        self.async_write_ha_state()


class LinkedSwitch(LinkedEntity, SwitchEntity):
    kind = "switch"

    def _start(self, default: Any) -> None:
        self._attr_is_on = bool(default)

    def _restore(self, state: str) -> None:
        self._attr_is_on = state == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class LinkedSensor(LinkedEntity, SensorEntity):
    """A text only automations change, with companion.set_value."""

    kind = "sensor"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def _start(self, default: Any) -> None:
        self._attr_native_value = default

    def _restore(self, state: str) -> None:
        self._attr_native_value = state

    async def async_set_value(self, value: str) -> None:
        self._attr_native_value = value[:MAX_STATE]
        self.async_write_ha_state()


KINDS = {c.kind: c for c in (LinkedSelect, LinkedNumber, LinkedSwitch, LinkedSensor)}


@callback
def register_set_value() -> None:
    """companion.set_value: what a linked sensor shows."""
    entity_platform.async_get_current_platform().async_register_entity_service(
        "set_value", {vol.Required("value"): cv.string}, "async_set_value")
