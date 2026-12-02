"""A Companion light next to every light: the same light, plus Companion's effects (editable, with speed),
pacing (no flooding) and bonds. Changing it while its light is bonded changes the whole bond."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_HS_COLOR,
    ATTR_RGB_COLOR,
    ATTR_TRANSITION,
    ATTR_XY_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import color as color_util

from . import bond_logic as bl
from .const import DOMAIN

NO_EFFECT = ("None", "none", "off", "Off", "")


def _originals(hass: HomeAssistant) -> list[str]:
    reg = er.async_get(hass)
    out = []
    for st in hass.states.async_all("light"):
        e = reg.async_get(st.entity_id)
        if e is not None and e.platform == DOMAIN:
            continue
        if st.attributes.get("entity_id"):
            continue  # light groups: their members get their own
        out.append(st.entity_id)
    return out


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN]

    @callback
    def add(entity_ids: list[str]) -> None:
        new = [CompanionLight(c, e) for e in entity_ids if e not in c.lights.wrappers]
        for w in new:
            c.lights.wrappers[w.original] = w
        if new:
            async_add_entities(new)
            c.lights.apply_hiding()

    add(_originals(hass))

    @callback
    def registry_changed(event: Event) -> None:
        entity_id = event.data.get("entity_id", "")
        if not entity_id.startswith("light."):
            return
        if event.data.get("action") == "create":
            hass.loop.call_later(5, lambda: add([e for e in _originals(hass) if e == entity_id]))
        elif event.data.get("action") == "remove" and (w := c.lights.wrappers.pop(entity_id, None)) is not None:
            reg = er.async_get(hass)
            if w.entity_id and reg.async_get(w.entity_id):
                reg.async_remove(w.entity_id)

    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed))
    # Lights that only show up after Companion started (slow integrations).
    @callback
    def started(_event: Event) -> None:
        add(_originals(hass))

    entry.async_on_unload(hass.bus.async_listen("homeassistant_started", started))


class CompanionLight(LightEntity):
    _attr_should_poll = False
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION
    _attr_icon = "mdi:lightbulb-auto"

    def __init__(self, companion, original: str) -> None:
        self._c = companion
        self.original = original
        self._attr_unique_id = f"light_{original}"
        self.entity_id = f"light.{original.split('.', 1)[1]}_companion"
        reg = er.async_get(companion.hass)
        entry = reg.async_get(original)
        device = dr.async_get(companion.hass).async_get(entry.device_id) if entry and entry.device_id else None
        if device is not None and device.identifiers:
            self._attr_has_entity_name = True
            self._attr_name = "Companion" if not entry.original_name and not entry.name else f"{entry.name or entry.original_name} Companion"
            self._attr_device_info = DeviceInfo(identifiers=set(device.identifiers))
        else:
            self._attr_has_entity_name = False

    @property
    def _hub(self):
        return self._c.lights

    @property
    def _real(self):
        return self.hass.states.get(self.original)

    @property
    def _a(self) -> dict:
        st = self._real
        return dict(st.attributes) if st else {}

    @property
    def _bond(self):
        return self._c.bonds.bond_of(self.original)

    @property
    def name(self) -> str | None:
        if self._attr_has_entity_name:
            return self._attr_name
        return f"{self._a.get('friendly_name', self.original)} Companion"

    @property
    def available(self) -> bool:
        st = self._real
        return st is not None and st.state != "unavailable"

    @property
    def is_on(self) -> bool:
        st = self._real
        return bool(st and st.state == "on")

    @property
    def brightness(self) -> int | None:
        return self._a.get("brightness")

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        modes = set()
        for m in self._a.get("supported_color_modes") or []:
            try:
                modes.add(ColorMode(m))
            except ValueError:
                pass
        return modes or {ColorMode.ONOFF}

    @property
    def color_mode(self) -> ColorMode:
        m = self._a.get("color_mode")
        try:
            mode = ColorMode(m) if m else None
        except ValueError:
            mode = None
        modes = self.supported_color_modes
        return mode if mode in modes else next(iter(modes))

    @property
    def hs_color(self):
        v = self._a.get("hs_color")
        return tuple(v) if v else None

    @property
    def rgb_color(self):
        v = self._a.get("rgb_color")
        return tuple(v) if v else None

    @property
    def rgbw_color(self):
        v = self._a.get("rgbw_color")
        return tuple(v) if v else None

    @property
    def rgbww_color(self):
        v = self._a.get("rgbww_color")
        return tuple(v) if v else None

    @property
    def xy_color(self):
        v = self._a.get("xy_color")
        return tuple(v) if v else None

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._a.get("color_temp_kelvin")

    @property
    def min_color_temp_kelvin(self) -> int:
        return self._a.get("min_color_temp_kelvin") or 2000

    @property
    def max_color_temp_kelvin(self) -> int:
        return self._a.get("max_color_temp_kelvin") or 6500

    @property
    def effect_list(self) -> list[str]:
        native = [x for x in self._a.get("effect_list") or [] if x not in NO_EFFECT]
        return ["None", *self._hub.effect_names(), *[x for x in native if x not in self._hub.effect_names()]]

    @property
    def effect(self) -> str | None:
        b = self._bond
        eid = b.effect if b is not None else self._hub.driver(self.original).effect
        if eid and eid in self._hub.effects:
            return self._hub.effects[eid]["name"]
        e = self._a.get("effect")
        return e if e not in (None, *NO_EFFECT) else "None"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self._bond
        out: dict[str, Any] = {"original": self.original}
        if b is not None:
            out["bond_id"] = b.id
            out["bonded_with"] = [m for m in b.members if m != self.original]
            out["bond_mode"] = b.d["mode"]
        return out

    async def async_added_to_hass(self) -> None:
        self._hub.listeners.append(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        if self.async_write_ha_state in self._hub.listeners:
            self._hub.listeners.remove(self.async_write_ha_state)

    def _change(self, kwargs: dict) -> dict:
        change: dict = {"on": True}
        if ATTR_BRIGHTNESS in kwargs:
            change["brightness"] = int(kwargs[ATTR_BRIGHTNESS])
        if ATTR_HS_COLOR in kwargs:
            change["hs_color"] = list(kwargs[ATTR_HS_COLOR])
        elif ATTR_RGB_COLOR in kwargs:
            change["hs_color"] = list(color_util.color_RGB_to_hs(*kwargs[ATTR_RGB_COLOR]))
        elif ATTR_XY_COLOR in kwargs:
            change["hs_color"] = list(color_util.color_xy_to_hs(*kwargs[ATTR_XY_COLOR]))
        if ATTR_COLOR_TEMP_KELVIN in kwargs:
            change["color_temp_kelvin"] = int(kwargs[ATTR_COLOR_TEMP_KELVIN])
        if ATTR_EFFECT in kwargs:
            change["effect"] = kwargs[ATTR_EFFECT]
        return change

    async def async_turn_on(self, **kwargs: Any) -> None:
        change = self._change(kwargs)
        b = self._bond
        if b is not None:
            effect = change.pop("effect", None)
            ref = b.transform.to_reference(change, self.original)
            if effect is not None:
                ref["effect"] = effect
            await b.set_look(ref, why=f"{self.name} changed")
            return
        d = self._hub.driver(self.original)
        effect = change.pop("effect", None)
        look = bl.merge(d.current(), change)
        eid = self._hub.effect_id(effect)
        if eid:
            d.start_effect(eid, look)
        elif d.effect and effect is None and set(change) <= {"on", "brightness"}:
            d.start_effect(d.effect, look)  # dimming a running effect: same effect, new brightness
        else:
            d.stop_effect()
            if effect not in (None, *NO_EFFECT):
                look["effect"] = effect
            d.send(look, kwargs.get(ATTR_TRANSITION))
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        b = self._bond
        if b is not None:
            await b.set_look({"on": False}, why=f"{self.name} turned off")
            return
        d = self._hub.driver(self.original)
        d.stop_effect()
        d.send({"on": False}, kwargs.get(ATTR_TRANSITION))
