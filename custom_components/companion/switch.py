"""Kill switches: one switch per automation, plus one for all of them.

NetDaemon's Companion runtime watches these switches: turning one off pauses that automation right away
(stopping what it is doing, loops included) without restarting NetDaemon; turning it on resumes it.
Being ordinary switches, they work from dashboards, voice and other automations too.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN

ALL = "all"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    companion = hass.data[DOMAIN]
    companion.linked.platform_ready()
    companion.add_switches = async_add_entities
    await companion.sync_switches()


class KillSwitch(SwitchEntity, RestoreEntity):
    """On: the automation runs. Off: it is paused and stopped."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, companion, automation_id: str | None, name: str, default_on: bool) -> None:
        self._companion = companion
        self.automation_id = automation_id
        self._attr_unique_id = f"automation_{automation_id}" if automation_id else ALL
        self._attr_name = name
        self._attr_icon = "mdi:robot" if automation_id else "mdi:robot-off-outline"
        self._attr_is_on = default_on
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "companion")}, name="Companion", manufacturer="Companion", model="Automations & Kill Switches")

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            self._attr_is_on = last.state == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, on: bool) -> None:
        self._attr_is_on = on
        self.async_write_ha_state()
        if self.automation_id:
            # Remember it in the automation's file too (so an export carries it); this is not a pending change.
            await self.hass.async_add_executor_job(self._companion.store.set_enabled, self.automation_id, on)

    def rename(self, name: str) -> None:
        if name != self._attr_name:
            self._attr_name = name
            if self.hass:
                self.async_write_ha_state()
