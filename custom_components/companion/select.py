"""One select per bond: how members follow a change (mirror, wave, random delay, independent)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN

LABELS = {"mirror": "Mirror", "wave": "Wave", "random": "Random delay", "independent": "Independent"}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    hass.data[DOMAIN].bonds.register_platform("select", async_add_entities, BondMode)


class BondMode(SelectEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_options = list(LABELS.values())
    _attr_icon = "mdi:transit-connection-variant"

    def __init__(self, manager, bond) -> None:
        self._m = manager
        self._bond_id = bond.id
        self._attr_unique_id = f"bond_{bond.id}_mode"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "companion")}, name="Companion", manufacturer="Companion")

    @property
    def _bond(self):
        return self._m.bonds.get(self._bond_id)

    @property
    def name(self) -> str:
        return f"Bond {self._bond.name} mode" if self._bond else "Bond mode"

    @property
    def available(self) -> bool:
        return self._bond is not None

    @property
    def current_option(self) -> str | None:
        return LABELS.get(self._bond.d["mode"]) if self._bond else None

    async def async_select_option(self, option: str) -> None:
        mode = next(k for k, v in LABELS.items() if v == option)
        b = self._bond
        await self._m.save({**b.d, "mode": mode}, None, b.id)
        if b.effect and b.look.get("on"):
            b.stop_tasks()
            b.resume()
