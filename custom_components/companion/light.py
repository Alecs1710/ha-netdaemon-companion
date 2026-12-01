"""One light per bond: turning it on, dimming it, colouring it or choosing an effect changes every member."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import color as color_util

from . import bond_logic as bl
from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    hass.data[DOMAIN].bonds.register_platform("light", async_add_entities, BondLight)


class BondLight(LightEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_color_modes = {ColorMode.HS, ColorMode.COLOR_TEMP}
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION
    _attr_min_color_temp_kelvin = 2000
    _attr_max_color_temp_kelvin = 6500
    _attr_icon = "mdi:link-variant"

    def __init__(self, manager, bond) -> None:
        self._m = manager
        self._bond_id = bond.id
        self._attr_unique_id = f"bond_{bond.id}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, "companion")}, name="Companion", manufacturer="Companion")

    @property
    def _bond(self):
        return self._m.bonds.get(self._bond_id)

    @property
    def name(self) -> str:
        return f"Bond {self._bond.name}" if self._bond else "Bond"

    @property
    def available(self) -> bool:
        return self._bond is not None

    @property
    def is_on(self) -> bool:
        return bool(self._bond and self._bond.look.get("on"))

    @property
    def brightness(self) -> int | None:
        return self._bond.look.get("brightness") if self._bond else None

    @property
    def color_mode(self) -> ColorMode:
        return ColorMode.COLOR_TEMP if self._bond and self._bond.look.get("color_temp_kelvin") else ColorMode.HS

    @property
    def hs_color(self):
        return tuple(self._bond.look["hs_color"]) if self._bond and self._bond.look.get("hs_color") else None

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._bond.look.get("color_temp_kelvin") if self._bond else None

    @property
    def effect_list(self) -> list[str]:
        return ["None", *bl.EFFECTS.values(), *(self._bond.native_effects() if self._bond else [])]

    @property
    def effect(self) -> str | None:
        b = self._bond
        if not b:
            return None
        return bl.EFFECTS.get(b.effect) if b.effect else b.look.get("effect") or "None"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self._bond
        return {"members": list(b.members), "mode": b.d["mode"], "delay": b.d["delay"]} if b else {}

    async def async_turn_on(self, **kwargs: Any) -> None:
        change: dict = {"on": True}
        if ATTR_BRIGHTNESS in kwargs:
            change["brightness"] = int(kwargs[ATTR_BRIGHTNESS])
        if ATTR_HS_COLOR in kwargs:
            change["hs_color"] = list(kwargs[ATTR_HS_COLOR])
        elif ATTR_RGB_COLOR in kwargs:
            change["hs_color"] = list(color_util.color_RGB_to_hs(*kwargs[ATTR_RGB_COLOR]))
        if ATTR_COLOR_TEMP_KELVIN in kwargs:
            change["color_temp_kelvin"] = int(kwargs[ATTR_COLOR_TEMP_KELVIN])
        if ATTR_EFFECT in kwargs:
            change["effect"] = kwargs[ATTR_EFFECT]
        await self._bond.set_look(change, why="Bond light changed")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._bond.set_look({"on": False}, why="Bond light turned off")
