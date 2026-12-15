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
from .archive import Archive, PREFIX

_LOGGER = logging.getLogger(__name__)
ECHO_SECONDS = 2.5  # reports this soon after Companion's command are the device answering it
STUCK_SECONDS = 3.0  # a light that has not answered for this long gets no more effect frames until it does
DEFAULT_SETTINGS = {
    "pace": 0.5, "hide_originals": False, "original_suffix": "(base)",
    # Bonding: whose mode a bond keeps (ask, the newest member's, or the group's) and what new bonds start with.
    "bond_keep": "ask", "bond_mode": "mirror", "bond_calibration": "ceiling", "bond_manual": "apply",
    # Lights bonds leave alone, and lights that play no Companion effects (alone or in a bond).
    "no_bonds": [], "no_effects": [],
}
CHOICES = {"bond_keep": ("ask", "newest", "group"), "bond_mode": bl.MODES, "bond_calibration": cal.METHODS, "bond_manual": bl.MANUAL}


class Driver:
    def __init__(self, hub: LightHub, entity_id: str) -> None:
        self.hub = hub
        self.hass = hub.hass
        self.entity_id = entity_id
        self.ours: collections.deque = collections.deque(maxlen=60)  # context ids of our recent commands
        self.expect: tuple[float, dict] | None = None  # when, and the look last sent
        self._last_sent: dict | None = None  # full look last sent to the device (for delta-only commands)
        self._outbox: tuple[dict, float | None] | None = None
        self._sender: asyncio.Task | None = None
        self._last = 0.0
        self._calls: dict[asyncio.Task, float] = {}  # commands the light has not answered yet, and when they were sent
        self._failing = False
        self.effect: str | None = None  # a Companion effect running on this light alone
        self.effect_base: dict = {}  # the look it plays around (its brightness is the effect's peak)
        self.resume: str | None = None  # the effect it had when turned off: it comes back when turned on
        self.modes: dict[str, dict] = {}  # the colour each mode had last ("": no effect)
        self.effect_speed: float = 1.0
        self.effect_direction: str = "forward"
        self._player: fx.Player | None = None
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

    @property
    def stuck(self) -> bool:
        """The light has not answered a command for a while: more effect frames would only pile up behind it."""
        return any(time.monotonic() - sent > STUCK_SECONDS for sent in self._calls.values())

    async def _call(self, look: dict, transition: float | None) -> None:
        st = self.hass.states.get(self.entity_id)
        if st is None or st.state == "unavailable":
            self._last_sent = None  # back again, it gets the whole look
            return
        is_on = st is not None and st.state == "on"
        if look.get("on") and is_on and self._last_sent and self._last_sent.get("on"):
            delta: dict = {"on": True}
            changed_any = False
            for k in ("brightness", "hs_color", "color_temp_kelvin", "effect", "value", "position"):
                if k in look and look[k] != self._last_sent.get(k):
                    delta[k] = look[k]
                    changed_any = True
            if not changed_any:
                return
        else:
            delta = look
        domain, service, data = bl.command(delta, self.caps(), round(transition, 2) if transition else None)
        if service is None or (service == "turn_on" and not data and is_on):
            return  # nothing in this look applies to this kind of entity
        self.expect = (time.monotonic(), look)
        self._last_sent = dict(look) if look.get("on") else None
        context = Context()
        self.ours.append(context.id)
        task = self.hass.async_create_background_task(
            self._deliver(domain, service, {"entity_id": self.entity_id, **data}, context), f"companion command {self.entity_id}")
        self._calls[task] = time.monotonic()
        task.add_done_callback(lambda t: self._calls.pop(t, None))

    async def _deliver(self, domain: str, service: str, data: dict, context: Context) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True, context=context)
        except Exception as e:  # noqa: BLE001 - one failing light must not stop the others
            self._last_sent = None
            if not self._failing:  # once, not for every frame of an effect
                _LOGGER.warning("Companion could not send to %s: %s", self.entity_id, e)
            self._failing = True
        else:
            self._failing = False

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

    def _remember_mode(self) -> None:
        """Keep the colour of the mode it is in now, for when it comes back to it."""
        if self.effect and self._player is not None:
            self.modes[self.effect] = self._player.color_now()
        elif not self.effect:
            now = self.current()
            if now.get("on") and fx.color_of(now):
                self.modes[""] = fx.color_of(now)

    def start_effect(self, effect_id: str, base: dict, color_given: bool = False) -> bool:
        """Play an effect around base. Without a colour of its own (color_given), the effect gets the colour
        it had the last time it played."""
        effect = self.hub.effects.get(effect_id)
        if effect is None or not self.hub.plays(self.entity_id, effect):
            return False
        changing = effect_id != self.effect
        self._remember_mode()
        if not color_given:
            # The colour this effect had last time; a first time after another effect: the colour from before effects.
            remembered = self.modes.get(effect_id) or (self.modes.get("") if self.effect else None)
            if remembered:
                base = fx.with_color(base, remembered)
        self.stop_effect(keep_resume=True)
        self.effect = effect_id
        self.resume = None
        self.effect_base = dict(base)
        # A background task: an effect plays forever, so Home Assistant's start-up must not wait for it.
        self._fx = self.hass.async_create_background_task(self._play(effect, base, fx.FADE if changing else 0.0), f"companion effect {self.entity_id}")
        self.hub.changed()
        return True

    def drop_waiting(self) -> None:
        """Forget a command that has not been sent yet (an effect frame after the light was turned off)."""
        self._outbox = None

    def end_effect(self, change: dict, transition: float | None = None) -> None:
        """Back to no effect ("None"): the colour it had before, fading, with what the change sets."""
        base = {"on": True, **({"brightness": self.effect_base["brightness"]} if self.effect_base.get("brightness") else {})}
        self._remember_mode()
        self.stop_effect()
        look = fx.with_color(base, self.modes.get("", {}))
        self.send(bl.merge(look, change), max(transition or 0, fx.FADE))

    def stop_effect(self, remember: bool = False, keep_resume: bool = False) -> None:
        """Stop the effect. remember: it was turned off, so the effect comes back when it is turned on."""
        if not remember and not keep_resume:
            self.resume = None
        elif self.effect:
            self.resume = self.effect
        self.drop_waiting()
        if self._fx and not self._fx.done():
            self._fx.cancel()
        self._fx = None
        if self.effect:
            if self._player is not None:
                self.modes[self.effect] = self._player.color_now()
            self.effect = None
            self.hub.changed()
        self._player = None

    async def _play(self, effect: dict, base: dict, fade: float = 0.0) -> None:
        player = self._player = fx.Player(
            effect,
            base,
            fade=fade,
            speed=self.effect_speed,
            direction=-1 if self.effect_direction == "reverse" else 1,
        )
        next_at = time.monotonic()
        while True:
            look, t, transition = player.next()
            t = max(t, self.hub.pace)
            tr = round(min(transition * 1.05, t + 0.15), 2) if transition else None
            if not self.stuck:
                self.send(look, tr)
                self.hub.frame_shown(self.entity_id)
            next_at += t
            wait = next_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            else:
                next_at = time.monotonic()


class LightHub:
    def __init__(self, hass: HomeAssistant, base: pathlib.Path) -> None:
        self.hass = hass
        self.folder = base / "effects"
        self._store = HaStore(hass, 1, "companion.lights")
        self.settings: dict = dict(DEFAULT_SETTINGS)
        self.archive = Archive(self)
        self._legacy_lights: set[str] = set()
        self.pairs: list[dict] = []
        self.calibration = cal.Calibration([])
        self.effects: dict[str, dict] = {}
        self.drivers: dict[str, Driver] = {}
        self.calibrating: set[str] = set()  # lights on the calibration screen: bonds and effects leave them alone
        self.hidden: list[str] = []  # originals Companion hid
        self.renamed: dict[str, dict[str, str | None]] = {}  # original -> {"prev": ..., "applied": ...}
        self.listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable] = []
        self.wrappers: dict[str, Any] = {}  # real light -> its Companion light
        self.own: set[str] = set()  # the Companion lights' own entity ids
        self.gone: set[str] = set()  # lights whose registry entry was removed: their last reports don't bring them back
        self.ensure_wrapper: Callable[[str], None] | None = None
        self.is_bonded: Callable[[str], bool] = lambda _e: False  # set by the bonds (they run their own effects)

    def is_light(self, entity_id: str, entry, state) -> bool:
        """Whether this is a light to make a Companion light for. While a light is being removed its registry entry
        is gone but it still reports, so the entry alone can't tell: a Companion light of a Companion light would
        get one too, and so on without end."""
        if entity_id in self.own or entity_id in self.gone:
            return False
        if entry is not None and (entry.platform == "companion" or entry.disabled_by is not None):
            return False
        a = state.attributes if state is not None else {}
        return not a.get("entity_id") and not ("original" in a and "bond_keep" in a)  # not a light group, not ours

    def registered(self, entity_id: str) -> bool:
        from homeassistant.helpers import entity_registry as er

        return er.async_get(self.hass).async_get(entity_id) is not None

    def exists(self, entity_id: str) -> bool:
        """Whether Home Assistant still has this light (one that is only unavailable still exists)."""
        from homeassistant.helpers import entity_registry as er

        if entity_id.startswith(PREFIX):
            return False
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None:
            return entry.disabled_by is None
        return entity_id not in self.gone and self.hass.states.get(entity_id) is not None

    def forget(self, entity_id: str, bond: dict | None = None) -> None:
        """Save the light before clearing everything tied to its old entity id."""
        if entity_id in self.gone:
            return
        self.gone.add(entity_id)
        if d := self.drivers.get(entity_id):
            d.stop_effect()
        self.archive.add(entity_id, bond)
        self.archive.known.pop(entity_id, None)
        self.calibrating.discard(entity_id)
        if entity_id in self.hidden:
            self.hidden.remove(entity_id)
        self.renamed.pop(entity_id, None)
        for key in ("no_bonds", "no_effects"):
            self.settings[key] = [e for e in self.settings[key] if e != entity_id]
        self.drivers.pop(entity_id, None)
        self.changed()
        self.hass.bus.async_fire("companion_bonds_updated", {"bond": None})  # an open Lights page shows it

    def frame_shown(self, entity_id: str) -> None:
        """An effect frame went out: the Companion light shows the colour it is fading to. Many bulbs (Matter ones
        especially) report nothing while they fade, so their own state would stay on an old colour."""
        w = self.wrappers.get(entity_id)
        if w is not None and w.hass is not None:
            w.async_write_ha_state()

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
        self.archive.entries = saved.get("archive") or {}
        self.archive.known = saved.get("known") or {}
        self.pairs = list(saved.get("pairs") or [])
        self.hidden = list(saved.get("hidden") or [])
        self.renamed = {k: dict(v) for k, v in (saved.get("renamed") or {}).items() if isinstance(v, dict)}
        self._refresh_calibration()
        self.effects = {e["id"]: e for e in await self.hass.async_add_executor_job(self._read_effects)}
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state))
        for entity_id, modes in (saved.get("modes") or {}).items():
            self.driver(entity_id).modes = dict(modes)
        for entity_id, cfg in (saved.get("light_effects") or {}).items():
            if not isinstance(cfg, dict):
                continue
            d = self.driver(entity_id)
            if cfg.get("speed") is not None:
                d.effect_speed = max(0.1, min(10.0, float(cfg["speed"])))
            if cfg.get("direction") in ("forward", "reverse"):
                d.effect_direction = cfg["direction"]
        if "known" not in saved:
            # Older versions left calibration behind under the removed light's entity id.
            self._legacy_lights = {e for p in self.pairs for e in (p["a"], p["b"])}
            self._legacy_lights.update(self.drivers)
            self._legacy_lights.update(self.settings["no_bonds"])
            self._legacy_lights.update(self.settings["no_effects"])
        for entity_id, effect_id in (saved.get("running") or {}).items():
            st = self.hass.states.get(entity_id)
            base = self.driver(entity_id).current() if st else {}
            if base.get("on"):
                self.driver(entity_id).start_effect(effect_id, base)

    @callback
    def check_legacy_lights(self, _event=None) -> None:
        """Wait for state-only lights to start before checking data from before the archive."""
        for e in self._legacy_lights:
            if e.startswith("light.") and not self.registered(e) and not self.exists(e) and not self.is_bonded(e):
                self.forget(e)
        self._legacy_lights.clear()

    def _persist(self) -> dict:
        return {"archive": self.archive.entries, "known": self.archive.known,
                "settings": self.settings, "pairs": self.pairs, "hidden": self.hidden, "renamed": self.renamed,
                "running": {e: d.effect for e, d in self.drivers.items() if d.effect},
                "modes": {e: d.modes for e, d in self.drivers.items() if d.modes},
                "light_effects": {
                    e: {"speed": d.effect_speed, "direction": d.effect_direction}
                    for e, d in self.drivers.items()
                    if d.effect_speed != 1.0 or d.effect_direction != "forward"
                }}

    def save_soon(self) -> None:
        self._store.async_delay_save(self._persist, 1)

    def changed(self) -> None:
        self.save_soon()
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
        new = event.data.get("new_state")
        if entity_id and entity_id.startswith("light.") and entity_id not in self.wrappers and self.ensure_wrapper is not None:
            if new is not None:
                from homeassistant.helpers import entity_registry as er

                if self.is_light(entity_id, er.async_get(self.hass).async_get(entity_id), new):
                    self.ensure_wrapper(entity_id)
        w = self.wrappers.get(entity_id)
        if w is not None and w.hass:
            w.async_write_ha_state()
        d = self.drivers.get(entity_id)
        if d is None or new is None:
            return
        ours = new.context is not None and new.context.id in d.ours
        old = event.data.get("old_state")
        if new.state in ("off", "unavailable", "unknown"):
            d._last_sent = None
        elif not ours:
            actual_now = bl.look_of(new.state, dict(new.attributes), entity_id.split(".")[0])
            if not d.is_echo(new.context, actual_now):
                d._last_sent = None
        if d.effect:
            # Turned off by hand: the effect stops and comes back when the light is turned on again.
            # Taken over by a person (another colour, say): the effect stops. Anything else (a late report after the
            # light stalled for a while, which some bulbs send in a burst) is put right by the next frame.
            actual = bl.look_of(new.state, dict(new.attributes), entity_id.split(".")[0])
            by_person = new.context is not None and new.context.user_id is not None
            if new.state == "off" and not ours:
                d.stop_effect(remember=True)
            elif by_person and not d.is_echo(new.context, actual) and new.state != "unavailable":
                d.stop_effect()
        elif d.resume and new.state == "on" and old is not None and old.state == "off" and not ours and not self.is_bonded(entity_id):
            d.start_effect(d.resume, {**d.effect_base, "on": True})  # turned on with a switch, the app...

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
        self.stop_unplayable()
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

    def plays(self, entity_id: str, effect: dict) -> bool:
        """Whether a light takes part in an effect: it can do what the effect asks for, and it is not left out."""
        if entity_id in self.settings["no_effects"]:
            return False
        st = self.hass.states.get(entity_id)
        if st is None or not st.attributes.get("supported_color_modes"):
            return True  # not known (yet): don't take its effect away
        return fx.fits(effect, bl.capabilities("light", st.attributes))

    def effect_names(self, entity_ids: list[str] | None = None) -> list[str]:
        """Every effect's name, or only the ones at least one of these lights can play."""
        return [e["name"] for e in sorted(self.effects.values(), key=lambda e: e["name"].lower())
                if entity_ids is None or any(self.plays(x, e) for x in entity_ids)]

    def stop_unplayable(self) -> None:
        """An effect or the lights left out changed: lights that don't play theirs any more go back to their colour."""
        for entity_id, d in list(self.drivers.items()):
            if d.effect and d.effect in self.effects and not self.plays(entity_id, self.effects[d.effect]):
                d.end_effect({})
                d.resume = None
            elif d.resume and d.resume in self.effects and not self.plays(entity_id, self.effects[d.resume]):
                d.resume = None

    def renamed_light(self, old: str, new: str) -> None:
        """A light's entity id changed: it stays left out, and keeps its calibration."""
        for key in ("no_bonds", "no_effects"):
            self.settings[key] = [new if e == old else e for e in self.settings[key]]
        self.archive.known.pop(old, None)
        self.archive.replace(old, new)
        self.move_calibration(old, new)
        self.changed()

    # ---- calibration

    def _refresh_calibration(self) -> None:
        # Archived lights cannot act as intermediate steps in a calibration chain.
        self.calibration = cal.Calibration([p for p in self.pairs if not p["a"].startswith(PREFIX) and not p["b"].startswith(PREFIX)])

    def drop_calibration(self, key: str) -> None:
        self.pairs = [p for p in self.pairs if key not in (p["a"], p["b"])]
        self._refresh_calibration()

    def move_calibration(self, old: str, new: str) -> None:
        """Keep unrelated pairs. An imported pair wins over one for the same two lights."""
        moved = [{**p, "a": new if p["a"] == old else p["a"], "b": new if p["b"] == old else p["b"]}
                 for p in self.pairs if old in (p["a"], p["b"]) and new not in (p["a"], p["b"])]
        replaced = {frozenset((p["a"], p["b"])) for p in moved}
        self.pairs = [p for p in self.pairs if old not in (p["a"], p["b"]) and frozenset((p["a"], p["b"])) not in replaced] + moved
        self._refresh_calibration()

    def save_pair(self, pair: dict) -> None:
        a, b = pair["a"], pair["b"]
        self.pairs = [p for p in self.pairs if {p["a"], p["b"]} != {a, b}]
        if pair.get("color") or pair.get("bright") or pair.get("white"):
            self.pairs.append({k: pair.get(k) or [] for k in ("color", "bright", "white")} | {"a": a, "b": b})
        self._refresh_calibration()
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
        d._last_sent = None
        d.stop_effect()
        d.send(look)

    # ---- settings

    async def set_settings(self, change: dict) -> None:
        if "pace" in change:
            self.settings["pace"] = max(0.1, min(5.0, float(change["pace"])))
        if "hide_originals" in change:
            self.settings["hide_originals"] = bool(change["hide_originals"])
            self.apply_hiding()
        if "original_suffix" in change:
            self.settings["original_suffix"] = str(change["original_suffix"] or "").strip()
            self.apply_original_names()
        for key, allowed in CHOICES.items():
            if change.get(key) in allowed:
                self.settings[key] = change[key]
        for key in ("no_bonds", "no_effects"):
            if isinstance(change.get(key), list):
                self.settings[key] = sorted({str(e) for e in change[key] if e})
        self.stop_unplayable()
        self.changed()

    def set_light_effect_settings(self, entity_id: str, speed: float | None = None, direction: str | None = None) -> None:
        """Per-light effect speed & direction; restarts a running solo effect immediately."""
        d = self.driver(entity_id)
        if speed is not None:
            d.effect_speed = max(0.1, min(10.0, float(speed)))
        if direction in ("forward", "reverse"):
            d.effect_direction = direction
        if d.effect:
            base = dict(d.effect_base)
            if d._player is not None:
                base = fx.with_color(base, d._player.color_now())
            d.start_effect(d.effect, base, color_given=True)
        self.changed()

    def bond_defaults(self) -> dict:
        """What a new bond starts with (Lights → Settings)."""
        return {"mode": self.settings["bond_mode"], "calibration": self.settings["bond_calibration"], "manual": self.settings["bond_manual"]}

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

    def _default_name(self, e) -> str | None:
        """The entity's integration/device name (following parent device renames)."""
        from homeassistant.helpers import device_registry as dr

        dev = dr.async_get(self.hass).async_get(e.device_id) if e.device_id else None
        dev_name = (dev.name_by_user or dev.name).strip() if dev and (dev.name_by_user or dev.name) else None
        orig = e.original_name.strip() if e.original_name else None
        if e.has_entity_name:
            if dev_name and orig:
                return dev_name if orig.lower() == dev_name.lower() else f"{dev_name} {orig}"
            return orig or dev_name
        return orig or dev_name

    def clean_name(self, entity_id: str) -> str:
        """The original light's name without Companion's suffix."""
        from homeassistant.helpers import entity_registry as er

        e = er.async_get(self.hass).async_get(entity_id)
        info = self.renamed.get(entity_id)
        if info and e is not None and e.name == info.get("applied"):
            base = info.get("prev") or self._default_name(e)
        elif e is not None:
            base = e.name or self._default_name(e)
        else:
            base = None
        if not base:
            st = self.hass.states.get(entity_id)
            base = st.attributes.get("friendly_name") if st else None
        out = str(base).strip() if base else entity_id
        suffix = str(self.settings.get("original_suffix", "(base)") or "").strip()
        if suffix and out.endswith(f" {suffix}"):
            out = out[: -len(suffix) - 1].strip() or out
        return out

    def apply_original_names(self, entity_ids: list[str] | None = None) -> None:
        """Append the configured suffix (e.g. '(base)') to original lights, or restore them if cleared."""
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        suffix = str(self.settings.get("original_suffix", "(base)") or "").strip()
        targets = list(self.wrappers) if entity_ids is None else [eid for eid in entity_ids if eid in self.wrappers]
        changed = False

        if not suffix:
            for eid in list(self.renamed):
                if entity_ids is not None and eid not in targets:
                    continue
                info = self.renamed.pop(eid)
                changed = True
                if (e := reg.async_get(eid)) is not None and e.name == info.get("applied"):
                    reg.async_update_entity(eid, name=info.get("prev"))
            if changed:
                self._store.async_delay_save(self._persist, 1)
            return

        for eid in targets:
            e = reg.async_get(eid)
            if e is None:
                continue
            info = self.renamed.get(eid)
            if info and e.name == info.get("applied"):
                base = info.get("prev") or self._default_name(e)
                prev = info.get("prev")
            else:
                base = e.name or self._default_name(e)
                prev = e.name
            if not base:
                st = self.hass.states.get(eid)
                base = str(st.attributes.get("friendly_name") or "").strip() if st else ""
            if not base:
                continue
            if base.endswith(f" {suffix}") or base == suffix:
                if e.name == base and eid not in self.renamed:
                    self.renamed[eid] = {"prev": None, "applied": e.name}
                    changed = True
                continue
            target = f"{base} {suffix}"
            if e.name != target:
                reg.async_update_entity(eid, name=target)
            if self.renamed.get(eid) != {"prev": prev, "applied": target}:
                self.renamed[eid] = {"prev": prev, "applied": target}
                changed = True
        if changed:
            self._store.async_delay_save(self._persist, 1)
