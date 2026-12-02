"""Lights as Companion drives them.

Every command Companion sends to a light (or switch, number...) goes through that entity's Driver: at most
one command per "pace" seconds, and only the newest waiting look is sent, so dragging a slider or running an
effect can't flood Zigbee or Wi-Fi. The driver also remembers its own commands, so a bond can tell them from
changes made by hand.

The hub keeps the editable effects (companion/effects/*.yaml), the calibration samples and the settings, and
runs effects on lights that are not in a bond (a bond runs its own, across its members).
"""

from __future__ import annotations

import asyncio
import collections
import logging
import pathlib
import time
from typing import Any, Callable

import yaml
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store as HaStore

from . import bond_logic as bl
from . import calibration as cal
from . import effects as fx

_LOGGER = logging.getLogger(__name__)
ECHO_SECONDS = 2.5  # reports this soon after Companion's command are the device answering it
DEFAULT_SETTINGS = {"pace": 0.5, "hide_originals": False}


class Driver:
    def __init__(self, hub: LightHub, entity_id: str) -> None:
        self.hub = hub
        self.hass = hub.hass
        self.entity_id = entity_id
        self.ours: collections.deque = collections.deque(maxlen=60)  # context ids of our recent commands
        self.expect: tuple[float, dict] | None = None  # when, and the look last sent
        self._outbox: tuple[dict, float | None] | None = None
        self._sender: asyncio.Task | None = None
        self._last = 0.0
        self.effect: str | None = None  # a Companion effect running on this light alone
        self._fx: asyncio.Task | None = None

    def caps(self) -> dict:
        st = self.hass.states.get(self.entity_id)
        return bl.capabilities(self.entity_id.split(".")[0], st.attributes if st else {})

    def current(self) -> dict:
        st = self.hass.states.get(self.entity_id)
        return bl.look_of(st.state if st else None, dict(st.attributes) if st else {}, self.entity_id.split(".")[0])

    @property
    def busy(self) -> bool:
        """A command is waiting: reports now are about older ones."""
        return self._outbox is not None

    def send(self, look: dict, transition: float | None = None) -> None:
        self._outbox = (look, transition)
        if self._sender is None or self._sender.done():
            self._sender = self.hass.async_create_task(self._run_sender())

    async def _run_sender(self) -> None:
        while self._outbox is not None:
            wait = self.hub.pace - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            if self._outbox is None:
                return
            look, transition = self._outbox
            self._outbox = None
            self._last = time.monotonic()
            await self._call(look, transition)

    async def _call(self, look: dict, transition: float | None) -> None:
        domain, service, data = bl.command(look, self.caps(), transition)
        if service is None:
            return  # nothing in this look applies to this kind of entity
        self.expect = (time.monotonic(), look)
        context = Context()
        self.ours.append(context.id)
        try:
            await self.hass.services.async_call(domain, service, {"entity_id": self.entity_id, **data}, blocking=False, context=context)
        except Exception as e:  # noqa: BLE001 - one failing light must not stop the others
            _LOGGER.warning("Companion could not send to %s: %s", self.entity_id, e)

    def is_echo(self, context, actual: dict) -> bool:
        """Whether a state change is Companion's own command or the device reporting it back."""
        if context is not None and context.id in self.ours:
            return True
        if context is not None and context.user_id is not None:
            return False  # a person did this (app, dashboard, voice)
        if self.busy:
            return True  # a newer look is about to be sent anyway
        if self.expect is None:
            return False
        if time.monotonic() - self.expect[0] < ECHO_SECONDS:
            # The device answering in its own words (its colour space rounds differently): remember them, so
            # the same report later is not taken for a change by hand.
            self.expect = (self.expect[0], actual)
            return True
        return not bl.differs(actual, self.expect[1])

    # ---- an effect on this light alone

    def start_effect(self, effect_id: str, base: dict) -> bool:
        effect = self.hub.effects.get(effect_id)
        if effect is None:
            return False
        self.stop_effect()
        self.effect = effect_id
        self._fx = self.hass.async_create_task(self._play(effect, base))
        self.hub.changed()
        return True

    def stop_effect(self) -> None:
        if self._fx and not self._fx.done():
            self._fx.cancel()
        self._fx = None
        if self.effect:
            self.effect = None
            self.hub.changed()

    async def _play(self, effect: dict, base: dict) -> None:
        player = fx.Player(effect, base)
        while True:
            look, t, transition = player.next()
            t = max(t, self.hub.pace)
            self.send(look, min(transition, t) if transition else None)
            await asyncio.sleep(t)


class LightHub:
    def __init__(self, hass: HomeAssistant, base: pathlib.Path) -> None:
        self.hass = hass
        self.folder = base / "effects"
        self._store = HaStore(hass, 1, "companion.lights")
        self.settings: dict = dict(DEFAULT_SETTINGS)
        self.pairs: list[dict] = []
        self.calibration = cal.Calibration([])
        self.effects: dict[str, dict] = {}
        self.drivers: dict[str, Driver] = {}
        self.calibrating: set[str] = set()  # lights on the calibration screen: bonds and effects leave them alone
        self.hidden: list[str] = []  # originals Companion hid
        self.listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable] = []
        self.wrappers: dict[str, Any] = {}  # real light -> its Companion light

    @property
    def pace(self) -> float:
        return float(self.settings.get("pace") or 0.5)

    def driver(self, entity_id: str) -> Driver:
        d = self.drivers.get(entity_id)
        if d is None:
            d = self.drivers[entity_id] = Driver(self, entity_id)
        return d

    # ---- loading and saving

    def _read_effects(self) -> list[dict]:
        if not self.folder.exists():  # first start: the built-in effects become files you can edit
            self.folder.mkdir(parents=True, exist_ok=True)
            for e in fx.BUILT_IN:
                (self.folder / f"{e['id']}.yaml").write_text(yaml.safe_dump(e, sort_keys=False, allow_unicode=True), encoding="utf-8")
        out = []
        for path in sorted(self.folder.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                data.setdefault("id", path.stem)
                d = fx.normalize_effect(data)
                if not fx.validate_effect(d):
                    out.append(d)
            except (OSError, ValueError, TypeError, yaml.YAMLError) as e:
                _LOGGER.warning("Cannot read effect %s: %s", path, e)
        return out

    async def async_load(self) -> None:
        saved = await self._store.async_load() or {}
        self.settings = {**DEFAULT_SETTINGS, **(saved.get("settings") or {})}
        self.pairs = list(saved.get("pairs") or [])
        self.hidden = list(saved.get("hidden") or [])
        self.calibration = cal.Calibration(self.pairs)
        self.effects = {e["id"]: e for e in await self.hass.async_add_executor_job(self._read_effects)}
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state))
        for entity_id, effect_id in (saved.get("running") or {}).items():
            st = self.hass.states.get(entity_id)
            base = self.driver(entity_id).current() if st else {}
            if base.get("on"):
                self.driver(entity_id).start_effect(effect_id, base)

    def _persist(self) -> dict:
        return {"settings": self.settings, "pairs": self.pairs, "hidden": self.hidden,
                "running": {e: d.effect for e, d in self.drivers.items() if d.effect}}

    def changed(self) -> None:
        self._store.async_delay_save(self._persist, 1)
        for listener in list(self.listeners):
            listener()
        self.hass.bus.async_fire("companion_lights_updated", {})

    async def async_unload(self) -> None:
        for u in self._unsubs:
            u()
        for d in self.drivers.values():
            if d._fx:
                d._fx.cancel()
        await self._store.async_save(self._persist())

    @callback
    def _on_state(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        w = self.wrappers.get(entity_id)
        if w is not None and w.hass:
            w.async_write_ha_state()
        d = self.drivers.get(entity_id)
        new = event.data.get("new_state")
        if d is not None and d.effect and new is not None:
            # Turned off (or taken over) by hand: the effect stops.
            actual = bl.look_of(new.state, dict(new.attributes), entity_id.split(".")[0])
            if not d.is_echo(new.context, actual) and new.state != "unavailable":
                d.stop_effect()

    # ---- effects

    async def save_effect(self, data: dict, original_id: str | None) -> tuple[list[str], dict]:
        d = fx.normalize_effect(data)
        problems = fx.validate_effect(d)
        if not problems and d["id"] != original_id and d["id"] in self.effects:
            problems = [f"An effect with the id '{d['id']}' already exists."]
        if problems:
            return problems, d

        def write() -> None:
            self.folder.mkdir(parents=True, exist_ok=True)
            if original_id and original_id != d["id"]:
                (self.folder / f"{original_id}.yaml").unlink(missing_ok=True)
            (self.folder / f"{d['id']}.yaml").write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")

        await self.hass.async_add_executor_job(write)
        if original_id and original_id != d["id"]:
            self.effects.pop(original_id, None)
        self.effects[d["id"]] = d
        self.changed()
        return [], d

    async def delete_effect(self, effect_id: str) -> None:
        self.effects.pop(effect_id, None)
        await self.hass.async_add_executor_job(lambda: (self.folder / f"{effect_id}.yaml").unlink(missing_ok=True))
        for d in self.drivers.values():
            if d.effect == effect_id:
                d.stop_effect()
        self.changed()

    def effect_id(self, name: str | None) -> str | None:
        """An effect by its name (as a light's effect list shows it) or id."""
        if not name:
            return None
        for e in self.effects.values():
            if name in (e["name"], e["id"]):
                return e["id"]
        return None

    def effect_names(self) -> list[str]:
        return [e["name"] for e in sorted(self.effects.values(), key=lambda e: e["name"].lower())]

    # ---- calibration

    def save_pair(self, pair: dict) -> None:
        a, b = pair["a"], pair["b"]
        self.pairs = [p for p in self.pairs if {p["a"], p["b"]} != {a, b}]
        if pair.get("color") or pair.get("bright") or pair.get("white"):
            self.pairs.append({k: pair.get(k) or [] for k in ("color", "bright", "white")} | {"a": a, "b": b})
        self.calibration = cal.Calibration(self.pairs)
        self.changed()

    def pair(self, a: str, b: str) -> dict | None:
        for p in self.pairs:
            if (p["a"], p["b"]) == (a, b):
                return p
            if (p["a"], p["b"]) == (b, a):
                return {"a": a, "b": b, **cal.flipped(p)}
        return None

    def show_raw(self, entity_id: str, look: dict) -> None:
        """For the calibration screen: exactly this command, no bond, no calibration."""
        self.calibrating.add(entity_id)
        d = self.driver(entity_id)
        d.stop_effect()
        d.send(look)

    # ---- settings

    async def set_settings(self, change: dict) -> None:
        if "pace" in change:
            self.settings["pace"] = max(0.1, min(5.0, float(change["pace"])))
        if "hide_originals" in change:
            self.settings["hide_originals"] = bool(change["hide_originals"])
            self.apply_hiding()
        self.changed()

    def apply_hiding(self) -> None:
        """Hide the original lights that have a Companion light (and show them again when turned off)."""
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        want = set(self.wrappers) if self.settings.get("hide_originals") else set()
        for entity_id in list(self.hidden):
            if entity_id not in want and (e := reg.async_get(entity_id)) and e.hidden_by == er.RegistryEntryHider.INTEGRATION:
                reg.async_update_entity(entity_id, hidden_by=None)
                self.hidden.remove(entity_id)
        for entity_id in want:
            if (e := reg.async_get(entity_id)) and e.hidden_by is None:
                reg.async_update_entity(entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION)
                self.hidden.append(entity_id)
