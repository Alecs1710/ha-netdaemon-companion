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
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import color as color_util

from . import bond_logic as bl
from . import effects as fx
from .const import DOMAIN

NO_EFFECT = ("None", "none", "off", "Off", "")


def _originals(hass: HomeAssistant) -> list[str]:
    reg, hub = er.async_get(hass), hass.data[DOMAIN].lights
    ids = dict.fromkeys([st.entity_id for st in hass.states.async_all("light")] + [e.entity_id for e in reg.entities.values() if e.domain == "light"])
    return [x for x in ids if hub.is_light(x, reg.async_get(x), hass.states.get(x))]


def _clean_up(hass: HomeAssistant, hub) -> None:
    """Remove Companion lights whose light is gone, and what 3.4.0 and older could leave when a light was removed:
    Companion lights of Companion lights, hidden or renamed as if they were original lights."""
    reg = er.async_get(hass)
    for e in list(reg.entities.values()):
        if e.platform != DOMAIN or e.domain != "light" or not e.unique_id.startswith("light_"):
            continue
        orig = reg.async_get(e.unique_id[6:])
        if orig is None or orig.platform == DOMAIN:
            hub.gone.add(e.entity_id)
            reg.async_remove(e.entity_id)
            continue
        change = {}
        if e.hidden_by == er.RegistryEntryHider.INTEGRATION:
            change["hidden_by"] = None
        if (info := hub.renamed.get(e.entity_id)) and e.name == info.get("applied"):
            change["name"] = info.get("prev")
        if change:
            reg.async_update_entity(e.entity_id, **change)

    def real(entity_id: str) -> bool:
        e = reg.async_get(entity_id)
        return e is not None and e.platform != DOMAIN

    hub.hidden = [x for x in hub.hidden if real(x)]
    hub.renamed = {k: v for k, v in hub.renamed.items() if real(k)}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    c = hass.data[DOMAIN]

    @callback
    def add(entity_ids: list[str]) -> None:
        new = [CompanionLight(c, e) for e in entity_ids if e not in c.lights.wrappers]
        for w in new:
            c.lights.wrappers[w.original] = w
            c.lights.archive.remember(w.original)
        if new:
            async_add_entities(new)
            c.lights.apply_hiding()
            c.lights.apply_original_names([w.original for w in new])

    c.lights.ensure_wrapper = lambda entity_id: add([entity_id])
    entry.async_on_unload(lambda: setattr(c.lights, "ensure_wrapper", None))
    _clean_up(hass, c.lights)
    add(_originals(hass))

    @callback
    def registry_changed(event: Event) -> None:
        entity_id = event.data.get("entity_id", "")
        if not entity_id.startswith("light."):
            return
        action = event.data.get("action")
        if action == "create":
            c.lights.gone.discard(entity_id)
            add([e for e in _originals(hass) if e == entity_id])
        elif action == "remove" and (w := c.lights.wrappers.pop(entity_id, None)) is not None:
            c.lights.forget(entity_id)
            reg = er.async_get(hass)
            if w.entity_id and reg.async_get(w.entity_id):
                reg.async_remove(w.entity_id)
        elif action == "update":
            old_id = event.data.get("old_entity_id")
            c.lights.gone.discard(entity_id)
            if old_id and old_id in c.lights.wrappers:
                w = c.lights.wrappers.pop(old_id)
                w.original = entity_id
                c.lights.wrappers[entity_id] = w
                if old_id in c.lights.drivers:
                    d = c.lights.drivers.pop(old_id)
                    d.entity_id = entity_id
                    c.lights.drivers[entity_id] = d
                if old_id in c.lights.hidden:
                    c.lights.hidden[c.lights.hidden.index(old_id)] = entity_id
                c.lights.renamed_light(old_id, entity_id)
                if old_id in c.lights.renamed:
                    c.lights.renamed[entity_id] = c.lights.renamed.pop(old_id)
            if (w := c.lights.wrappers.get(entity_id)) is not None:
                reg_entry = er.async_get(hass).async_get(entity_id)
                if reg_entry is not None and reg_entry.device_id:
                    w.device_entry = dr.async_get(hass).async_get(reg_entry.device_id)
                c.lights.archive.remember(entity_id)
                c.lights.apply_original_names([entity_id])
                if w.hass:
                    w.async_write_ha_state()
            elif entity_id in _originals(hass):
                add([entity_id])

    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed))

    @callback
    def device_changed(event: Event) -> None:
        if event.data.get("action") != "update":
            return
        device_id = event.data.get("device_id")
        if not device_id:
            return
        reg = er.async_get(hass)
        dev = dr.async_get(hass).async_get(device_id)
        for orig, w in list(c.lights.wrappers.items()):
            e = reg.async_get(orig)
            if (e is not None and e.device_id == device_id) or (w.device_entry is not None and w.device_entry.id == device_id):
                if dev is not None:
                    w.device_entry = dev
                c.lights.archive.remember(orig)
                c.lights.apply_original_names([orig])
                if w.hass:
                    w.async_write_ha_state()

    entry.async_on_unload(hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, device_changed))
    # Lights that only show up after Companion started (slow integrations).
    @callback
    def started(_event: Event) -> None:
        add(_originals(hass))
        c.lights.check_legacy_lights()

    if hass.is_running:
        c.lights.check_legacy_lights()
    else:
        entry.async_on_unload(hass.bus.async_listen("homeassistant_started", started))


class CompanionLight(LightEntity):
    _attr_should_poll = False
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION

    def __init__(self, companion, original: str) -> None:
        self._c = companion
        self.original = original
        self._attr_unique_id = f"light_{original}"
        self.entity_id = f"light.{original.split('.', 1)[1]}_companion"
        # On the original's own device (like Home Assistant's helpers do), named after the original light.
        self._attr_has_entity_name = False
        entry = er.async_get(companion.hass).async_get(original)
        if entry is not None and entry.device_id:
            self.device_entry = dr.async_get(companion.hass).async_get(entry.device_id)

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
        return self._hub.clean_name(self.original)

    @property
    def icon(self) -> str | None:
        entry = er.async_get(self.hass).async_get(self.original)
        if entry is not None and entry.icon:
            return entry.icon
        return self._a.get("icon")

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
        """While an effect plays: the brightness it peaks at (what you set), not the bulb's flicker."""
        b = self._bond
        if b is not None and b.effect and b.look.get("on") and b.look.get("brightness") is not None:
            return b.transform.to_member({"brightness": b.look["brightness"]}, self.original).get("brightness")
        d = self._hub.drivers.get(self.original)
        if b is None and d is not None and d.effect and d.effect_base.get("brightness") is not None:
            return int(d.effect_base["brightness"])
        return self._a.get("brightness")

    def _frame(self) -> dict:
        """While an effect plays: the colour Companion sent last (what the bulb is fading to). Many bulbs report
        nothing while they fade, and bonded lights then all show the bond's colour, not each bulb's calibrated one."""
        b = self._bond
        if b is not None:
            return fx.color_of(b.frames.get(self.original) or {}) if b.effect and b._fx else {}
        d = self._hub.drivers.get(self.original)
        if d is not None and d.effect and d._player is not None:
            return fx.color_of(d._player.last)
        return {}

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
        frame, modes = self._frame(), self.supported_color_modes
        if frame.get("hs_color") and ColorMode.HS in modes:
            return ColorMode.HS
        if frame.get("color_temp_kelvin") and ColorMode.COLOR_TEMP in modes:
            return ColorMode.COLOR_TEMP
        m = self._a.get("color_mode")
        try:
            mode = ColorMode(m) if m else None
        except ValueError:
            mode = None
        modes = self.supported_color_modes
        return mode if mode in modes else next(iter(modes))

    @property
    def hs_color(self):
        v = self._frame().get("hs_color") or self._a.get("hs_color")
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
        return self._frame().get("color_temp_kelvin") or self._a.get("color_temp_kelvin")

    @property
    def min_color_temp_kelvin(self) -> int:
        return self._a.get("min_color_temp_kelvin") or 2000

    @property
    def max_color_temp_kelvin(self) -> int:
        return self._a.get("max_color_temp_kelvin") or 6500

    @property
    def effect_list(self) -> list[str]:
        """The Companion effects this light (or, bonded, any light of its bond) can play, and the bulb's own."""
        native = [x for x in self._a.get("effect_list") or [] if x not in NO_EFFECT]
        b = self._bond
        ours = self._hub.effect_names(b.members if b is not None else [self.original])
        return ["None", *ours, *[x for x in native if x not in self._hub.effect_names()]]

    @property
    def effect(self) -> str | None:
        b = self._bond
        eid = b.effect if b is not None else self._hub.driver(self.original).effect
        if eid and eid in self._hub.effects:
            return self._hub.effects[eid]["name"]
        e = self._a.get("effect")
        return e if e not in (None, *NO_EFFECT) else "None"

    @property
    def capability_attributes(self) -> dict[str, Any]:
        """What Home Assistant keeps showing while the light is unavailable: also whose it is, and its bond (a
        bond's tile must still know a light that is away)."""
        b = self._bond
        out: dict[str, Any] = {**(super().capability_attributes or {}), "original": self.original, "bond_keep": self._hub.settings.get("bond_keep", "ask")}
        left_out = [what for key, what in (("no_bonds", "bonds"), ("no_effects", "effects")) if self.original in self._hub.settings[key]]
        if left_out:
            out["left_out_of"] = left_out
        if b is not None:
            out["bond_id"] = b.id
            out["bonded_with"] = [m for m in b.members if m != self.original]
            out["bond_mode"] = b.d["mode"]
        return out

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self._bond
        out: dict[str, Any] = {}
        if b is not None:
            out["effect_speed"] = b.d["effect_speed"]
            out["effect_direction"] = b.d["effect_direction"]
            out["effect_spread"] = b.d["effect_spread"]
        else:
            d = self._hub.driver(self.original)
            out["effect_speed"] = d.effect_speed
            out["effect_direction"] = d.effect_direction
        return out

    async def async_added_to_hass(self) -> None:
        self._hub.own.add(self.entity_id)
        self._hub.listeners.append(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        self._hub.own.discard(self.entity_id)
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
        now = d.current()
        if d.effect and d.effect_base.get("brightness") is not None:
            now["brightness"] = d.effect_base["brightness"]  # not the flicker it happens to be at
        look = bl.merge(now, change)
        eid = self._hub.effect_id(effect)
        if eid and not self._hub.plays(self.original, self._hub.effects[eid]):
            eid = effect = None  # not for this light (a colour effect on a white bulb, say): the rest still applies
        if effect is None and not d.effect and d.resume and not self.is_on and set(change) <= {"on", "brightness"}:
            eid = d.resume  # turned on again: the effect it had comes back
            look = bl.merge({**d.effect_base, "on": True}, change)
        color_given = bool(fx.color_of(change))
        if eid:
            d.start_effect(eid, look, color_given)  # without a colour: the one this effect had last time
        elif d.effect and effect in NO_EFFECT:
            d.end_effect(change, kwargs.get(ATTR_TRANSITION))  # back to the colour it had before effects
        elif d.effect and effect is None and (set(change) <= {"on", "brightness"} or (color_given and fx.uses_base_color(self._hub.effects[d.effect]))):
            d.start_effect(d.effect, look, color_given)  # same effect: new brightness, or (Breathe...) new colour
        elif d.effect and effect is None:
            d.stop_effect()  # a colour for an effect with colours of its own (Fireplace...): the colour wins
            d.send(look, max(kwargs.get(ATTR_TRANSITION) or 0, fx.FADE))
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
        d.stop_effect(remember=True)
        d.send({"on": False}, kwargs.get(ATTR_TRANSITION))
