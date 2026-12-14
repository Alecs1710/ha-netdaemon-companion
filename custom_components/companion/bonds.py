"""Bonds: entities of one kind that change together. They have no name and nothing refers to them: a bond is
just "these lights are bonded". Bonding a light with one in a bond makes it join (bonding two bonded lights
merges their bonds), and a bond left with one member is gone.

A bond has a look (on/off, brightness, colour, effect) in its own reference terms (see calibration.py); each
member gets it through its calibration. Members follow in the bond's mode: all at once (mirror), one after
another (wave), each after a random delay (random), or, for effects, each running its own copy (independent).
Joining saves an entity's state; leaving restores it. A change made to a member by hand is noticed
(Companion's own commands are not) and handled as the bond says: apply it to all, keep it, undo it, let the
member leave, or ask, with a phone notification that has buttons.

Bonds run in this integration, not in NetDaemon, and write to the same Timeline.
"""

from __future__ import annotations

import asyncio
import collections
import datetime
import json
import logging
import pathlib
import secrets
import time
from typing import Callable

import yaml
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store as HaStore

from . import bond_logic as bl
from . import calibration as cal
from . import effects as fx

_LOGGER = logging.getLogger(__name__)
DEBOUNCE = 1.2  # a change by hand is handled once it settles (dimming sends many updates)
LOOP_LIMIT = 4  # this many automatic "apply to all" within LOOP_WINDOW means the members are echoing
LOOP_WINDOW = 15
MISSING = object()
NO_EFFECT = (None, "", "none", "None", "off", "Off")
SETTINGS = {
    "mode": "mirror", "delay": 0.5, "manual": "apply", "notify": [], "timeout": 120, "default": "apply", "calibration": "ceiling",
    "effect_speed": 1.0, "effect_direction": "forward", "effect_spread": True,
}


def normalize_settings(d: dict) -> dict:
    d = {**SETTINGS, **{k: v for k, v in (d or {}).items() if k in SETTINGS and v is not None}}
    return {
        "mode": d["mode"] if d["mode"] in bl.MODES else "mirror",
        "delay": max(0.0, min(30.0, float(d["delay"] if d["delay"] != "" else 0.5))),
        "manual": d["manual"] if d["manual"] in bl.MANUAL else "apply",
        "notify": [str(x) for x in d["notify"] or [] if x],
        "timeout": max(10, min(3600, int(d["timeout"] or 120))),
        "default": d["default"] if d["default"] in bl.CHOICES else "apply",
        "calibration": d["calibration"] if d["calibration"] in cal.METHODS else "ceiling",
        "effect_speed": max(0.1, min(10.0, float(d["effect_speed"] if d["effect_speed"] != "" else 1.0))),
        "effect_direction": d["effect_direction"] if d["effect_direction"] in ("forward", "reverse", "alternate") else "forward",
        "effect_spread": bool(d["effect_spread"]),
    }


def kind_of(entity_id: str) -> str:
    return entity_id.split(".")[0]


class BondError(Exception):
    pass


class BondManager:
    def __init__(self, hass: HomeAssistant, base: pathlib.Path, hub) -> None:
        self.hass = hass
        self.hub = hub
        self.old_folder = base / "bonds"
        self.traces = base / "traces"
        self._state = HaStore(hass, 2, "companion.bonds2")
        self._old_state = HaStore(hass, 1, "companion.bonds")
        self.bonds: dict[str, Bond] = {}
        hub.is_bonded = lambda e: self.bond_of(e) is not None
        self.questions: dict[str, dict] = {}
        self._unsubs: list[Callable] = []
        self._run = int(time.time())

    # ---- loading and saving

    async def async_load(self) -> None:
        saved = await self._state.async_load()
        if saved is None:
            saved = await self._migrate()
        missing = {e for e in self.hub.archive.known if not self.hub.registered(e)}
        pruned = False
        for bid, b in (saved.get("bonds") or {}).items():
            # Members removed from Home Assistant while Companion was not running. One that never was in the
            # registry can't be told from one that is still starting: it stays.
            gone = [e for e in b.get("members") or [] if e in missing or (e in (b.get("registered") or []) and not self.hub.registered(e))]
            if gone:
                pruned = True
                for e in gone:
                    if e.startswith("light."):
                        # The first snapshot includes all members. Later removals follow its archive keys.
                        snapshot = {"id": bid, "settings": b.get("settings") or {}, "members": b["members"]}
                        self.hub.forget(e, snapshot if e == gone[0] else None)
                        missing.discard(e)
            members = [e for e in b.get("members") or [] if e not in gone]
            if len(members) >= 2:
                snapshots = {e: v for e, v in (b.get("snapshots") or {}).items() if e in members}
                self.bonds[bid] = Bond(self, bid, {**b, "members": members, "snapshots": snapshots})
        for e in missing:
            self.hub.forget(e)
        if pruned:
            self.changed()
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state))
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._on_notification_action))
        self._unsubs.append(self.hass.bus.async_listen("entity_registry_updated", self._on_registry))
        for bond in self.bonds.values():
            bond.resume()

    async def _migrate(self) -> dict:
        """Companion 2.x bonds had names and their own light: keep who was in them and how they behaved."""
        out: dict = {"bonds": {}}
        try:
            old = await self.hass.async_add_executor_job(self._read_old)
            state = await self._old_state.async_load() or {}
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning("Could not read the old bonds: %s", e)
            return out
        for d in old:
            s = state.get(d.get("id"), {})
            members = list(s.get("members") or [])
            if len(members) >= 2:
                out["bonds"][secrets.token_hex(4)] = {"settings": normalize_settings(d), "members": members,
                                                      "snapshots": s.get("snapshots") or {}, "look": s.get("look") or {"on": False}}
        from homeassistant.helpers import entity_registry as er

        reg = er.async_get(self.hass)
        for e in list(reg.entities.values()):
            if e.platform == "companion" and str(e.unique_id).startswith("bond_"):
                reg.async_remove(e.entity_id)
        if old:
            await self.hass.async_add_executor_job(lambda: self.old_folder.rename(self.old_folder.with_name("bonds.old")))
        await self._state.async_save(out)
        return out

    def _read_old(self) -> list[dict]:
        out = []
        for path in sorted(self.old_folder.glob("*.yaml")) if self.old_folder.exists() else []:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            data.setdefault("id", path.stem)
            out.append(data)
        return out

    async def async_unload(self) -> None:
        for u in self._unsubs:
            u()
        for bond in self.bonds.values():
            bond.stop_tasks()
        await self._state.async_save(self._snapshot())

    def _snapshot(self) -> dict:
        return {"bonds": {bid: b.persist() for bid, b in self.bonds.items()}}

    def changed(self, bond: Bond | None = None, also: list[str] | None = None) -> None:
        """Save soon and refresh the Companion lights involved (also: ones that just left the bond)."""
        self._state.async_delay_save(self._snapshot, 1)
        for e in (bond.members + list(also or []) if bond else list(self.hub.wrappers)):
            w = self.hub.wrappers.get(e)
            if w is not None and w.hass:
                w.async_write_ha_state()
        self.hass.bus.async_fire("companion_bonds_updated", {"bond": bond.id if bond else None})

    def bond_of(self, entity_id: str) -> Bond | None:
        return next((b for b in self.bonds.values() if entity_id in b.members), None)

    # ---- bonding

    def state_of(self, entity_id: str) -> tuple[dict, str | None, dict]:
        """What an entity shows now, as (look, Companion effect, colours per mode): its bond's, or its own."""
        b = self.bond_of(entity_id)
        if b is not None:
            return dict(b.look), b.effect, dict(b.modes)
        d = self.hub.driver(entity_id)
        look = d.current()
        if d.effect:  # the effect's own colour and peak brightness, not the frame it happens to be at
            look = {**fx.with_color(look, fx.color_of(d.effect_base)), "on": True}
            if d.effect_base.get("brightness"):
                look["brightness"] = d.effect_base["brightness"]
        return look, d.effect, dict(d.modes)

    def keeper(self, start: str, other: str, rule: str) -> str:
        """Whose mode a bond keeps by the setting. Joining a bond: the group is that bond, the newest is the one
        joining. Two lone lights: the group is the one you started from, the newest the one you picked."""
        if self.bond_of(other) is not None:
            group, newest = other, start
        elif self.bond_of(start) is not None:
            group, newest = start, other
        else:
            group, newest = start, other
        return newest if rule == "newest" else group

    async def bond(self, entity_ids: list[str], settings: dict | None = None, keep: str | None = None, start: str | None = None) -> Bond:
        """Bond these together. Ones already in bonds bring their bonds along (the biggest one stays).
        keep: the entity whose mode (its look and effect, or its bond's) the bond takes. Without it and with
        start (where you started bonding from), the setting decides; otherwise the bond's mode stays."""
        entity_ids = list(dict.fromkeys(entity_ids))
        left_out = [e for e in entity_ids if e in self.hub.settings["no_bonds"]]
        if left_out:
            entity_ids = [e for e in entity_ids if e not in left_out]
            keep, start = (None if e in left_out else e for e in (keep, start))
            bonded = [self.bond_of(e) for e in entity_ids]
            if len(entity_ids) < 2 and not any(bonded):
                names = ", ".join((st.attributes.get("friendly_name") or e) if (st := self.hass.states.get(e)) else e for e in left_out)
                raise BondError(f"Left out of bonds (Companion → Lights → Settings): {names}.")
        if keep is None and start in entity_ids and len(entity_ids) == 2:
            other = entity_ids[1] if entity_ids[0] == start else entity_ids[0]
            keep = self.keeper(start, other, self.hub.settings.get("bond_keep", "group"))
        entity_ids = list(dict.fromkeys(entity_ids + ([keep] if keep and keep not in entity_ids else [])))
        kinds = {kind_of(e) for e in entity_ids}
        if len(kinds) > 1:
            raise BondError("A bond holds one kind of entity: " + ", ".join(sorted(kinds)) + " can't be bonded together.")
        if kinds - set(bl.DOMAINS):
            raise BondError(f"{', '.join(sorted(kinds))} can't be bonded.")
        existing = list(dict.fromkeys(b for e in entity_ids if (b := self.bond_of(e)) is not None))
        if existing and existing[0].kind != next(iter(kinds)):
            raise BondError(f"That bond holds {existing[0].kind} entities.")
        everyone = list(dict.fromkeys([m for b in existing for m in b.members] + entity_ids))
        if len(everyone) < 2:
            raise BondError("A bond needs at least two members.")
        kept = self.state_of(keep) if keep else None
        kept_bond = self.bond_of(keep) if keep else None
        kept_from_bond = kept_bond is not None
        kept_fx: dict = {}
        if keep:
            if kept_bond is not None:
                kept_fx = {k: kept_bond.d[k] for k in ("effect_speed", "effect_direction", "effect_spread")}
            else:
                kd = self.hub.driver(keep)
                kept_fx = {"effect_speed": kd.effect_speed, "effect_direction": kd.effect_direction}
        if existing:
            bond = max(existing, key=lambda b: len(b.members))
            for other in existing:
                if other is not bond:
                    await bond.absorb(other)
        else:
            bid = secrets.token_hex(4)
            bond = self.bonds[bid] = Bond(self, bid, {"settings": normalize_settings({**self.hub.bond_defaults(), **kept_fx, **(settings or {})})})
        if kept_fx and existing:
            bond.d = normalize_settings({**bond.d, **kept_fx})
        if settings:
            bond.d = normalize_settings({**bond.d, **settings})
        await bond.add([e for e in entity_ids if e not in bond.members])
        if kept is not None:
            look, effect, modes = kept
            # A lone light's look is in its own terms; a bond's look already is in bond terms.
            bond.look = dict(look) if kept_from_bond else bond.transform.to_reference(look, keep)
            bond.effect = effect
            bond.modes = {**bond.modes, **modes}
            bond.trace("note", f"Keeps the mode of {bond._friendly(keep)}" + (f" ({self.hub.effects[effect]['name']})" if effect in self.hub.effects else ""), keep)
            bond.refresh()
            self.changed(bond)
        return bond

    async def unbond(self, entity_ids: list[str], restore: bool = True) -> None:
        for e in entity_ids:
            if (b := self.bond_of(e)) is not None:
                await b.remove([e], restore)

    async def set_settings(self, bond_id: str, change: dict) -> Bond:
        bond = self.bonds[bond_id]
        old = bond.d
        bond.d = normalize_settings({**bond.d, **change})
        if any(bond.d[k] != old[k] for k in ("calibration", "mode", "effect_speed", "effect_direction", "effect_spread")):
            bond.refresh()
        bond.trace("note", "Settings changed: " + ", ".join(f"{k} {v}" for k, v in change.items()))
        self.changed(bond)
        return bond

    def dissolve(self, bond: Bond, also: list[str] | None = None) -> None:
        bond.stop_tasks()
        self.bonds.pop(bond.id, None)
        self.changed(bond, also)

    async def lights_changed(self) -> None:
        """The lights left out of bonds or effects, or an effect, changed: members left out leave, and effects
        start again with the members that play them."""
        for bond in list(self.bonds.values()):
            out = [e for e in bond.members if e in self.hub.settings["no_bonds"]]
            if out:
                await bond.remove(out)
            elif bond.effect:
                bond.refresh()
                self.changed(bond)

    def recalibrated(self) -> None:
        """Calibration changed: every bond sends its look again through the new maps."""
        for b in self.bonds.values():
            if b.kind == "light":
                b.refresh()

    # ---- events

    @callback
    def _on_registry(self, event: Event) -> None:
        """A member removed from Home Assistant leaves its bond; one with a new entity id stays in it."""
        entity_id, old = event.data.get("entity_id"), event.data.get("old_entity_id")
        gone = entity_id if event.data.get("action") == "remove" else old
        if not gone:
            return
        bond = self.bond_of(gone)
        if gone != old and gone.startswith("light.") and (bond or gone in self.hub.wrappers or gone in self.hub.archive.known):
            self.hub.forget(gone, {"id": bond.id, "settings": bond.d, "members": bond.members} if bond else None)
        if bond is None:
            return
        if gone == old and self.bond_of(entity_id) is None:
            bond.rename(old, entity_id)
        else:
            bond.detach([gone], restore=False)

    @callback
    def _on_state(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id in self.hub.calibrating:
            return
        bond = self.bond_of(entity_id)
        if bond is not None:
            bond.member_changed(entity_id, event.data.get("new_state"))

    @callback
    def _on_notification_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action.startswith("COMPANION_") and len(parts := action.split("_")) == 3:
            self.hass.async_create_task(self.answer(parts[1], parts[2].lower()))

    async def answer(self, token: str, choice: str) -> bool:
        q = self.questions.pop(token, None)
        if q is None:
            return False
        bond = self.bonds.get(q["bond"])
        if q.get("timer"):
            q["timer"]()
        for svc in q.get("notified", []):
            domain, service = svc.split(".", 1)
            self.hass.async_create_task(self.hass.services.async_call(domain, service, {"message": "clear_notification", "data": {"tag": f"companion_{token}"}}))
        if bond is not None and choice in bl.CHOICES and q["entity"] in bond.members:
            await bond.resolve(q["entity"], choice, f"answered: {choice}")
        self.changed(bond)
        return True

    # ---- timeline

    def trace(self, bond: Bond, kind: str, text: str, entity: str | None = None, trigger: str = "") -> None:
        self._run += 1
        now = datetime.datetime.now().astimezone()
        record = {"time": now.isoformat(), "automation": f"Bond: {bond.name}", "run": self._run, "trigger": trigger or text,
                  "kind": kind, "text": text}
        if entity:
            record["entity"] = entity
        path = self.traces / f"{now.date().isoformat()}.jsonl"
        line = json.dumps(record, ensure_ascii=False) + "\n"

        def write() -> None:
            self.traces.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)

        self.hass.async_add_executor_job(write)


class Bond:
    def __init__(self, manager: BondManager, bond_id: str, saved: dict) -> None:
        self.m = manager
        self.hass = manager.hass
        self.hub = manager.hub
        self.id = bond_id
        self.d = normalize_settings(saved.get("settings") or {})
        self.members: list[str] = list(saved.get("members") or [])
        self.snapshots: dict[str, dict] = dict(saved.get("snapshots") or {})
        self.look: dict = dict(saved.get("look") or {"on": False})
        self.effect: str | None = saved.get("effect")
        self.modes: dict[str, dict] = dict(saved.get("modes") or {})  # the colour each mode had last ("": none)
        self._player: fx.Player | None = None
        self._kept: dict[str, dict] = {}
        self._pending: dict[str, Callable] = {}
        self._propagation: asyncio.Task | None = None
        self._fx: list[asyncio.Task] = []
        self.frames: dict[str, dict] = {}  # the effect frame each member was sent last, in the bond's terms
        self._later: list[asyncio.TimerHandle] = []  # effect frames waiting for their delay (wave, random)
        self._applies: collections.deque = collections.deque(maxlen=LOOP_LIMIT)
        self._apply_paused_until = 0.0
        self._transform: cal.Transform | None = None
        self._transform_of: tuple | None = None

    @property
    def kind(self) -> str:
        return kind_of(self.members[0]) if self.members else ""

    @property
    def name(self) -> str:
        return " + ".join(self._friendly(e) for e in self.members) or "empty bond"

    def persist(self) -> dict:
        return {"settings": self.d, "members": self.members, "snapshots": self.snapshots, "look": self.look, "effect": self.effect, "modes": self.modes,
                "registered": [e for e in self.members if self.hub.registered(e)]}

    def trace(self, kind: str, text: str, entity: str | None = None, trigger: str = "") -> None:
        self.m.trace(self, kind, text, entity, trigger)

    def _friendly(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        return st.attributes.get("friendly_name", entity_id) if st else entity_id

    @property
    def transform(self) -> cal.Transform:
        method = self.d["calibration"] if self.kind == "light" else "none"
        key = (tuple(self.members), method, id(self.hub.calibration))
        if self._transform is None or self._transform_of != key:
            self._transform = cal.Transform(self.hub.calibration, self.members, method)
            self._transform_of = key
        return self._transform

    def players(self, effect: dict) -> list[str]:
        """The members that play an effect; the others keep the bond's look, steady."""
        return [e for e in self.members if self.hub.plays(e, effect)]

    def native_effects(self) -> list[str]:
        out: set[str] = set()
        for e in self.members:
            out.update(x for x in self.hub.driver(e).caps()["effects"] if x not in NO_EFFECT)
        return sorted(out)

    # ---- sending

    def _send(self, entity_id: str, look: dict, transition: float | None = None) -> None:
        if entity_id in self.hub.calibrating:
            return
        if self._fx and self.hub.driver(entity_id).stuck:
            return
        self.hub.driver(entity_id).send(self.transform.to_member(look, entity_id), transition)
        if self._fx:
            self.frames[entity_id] = look  # in the bond's terms, so bonded lights show the same colour
            self.hub.frame_shown(entity_id)

    def _spread(self, look: dict, targets: list[str], transition: float | None = None) -> None:
        """Send a look to members in the bond's mode (all at once, as a wave, or at random)."""
        if self._propagation and not self._propagation.done():
            self._propagation.cancel()
        mode = "mirror" if self.d["mode"] == "independent" else self.d["mode"]
        pairs = sorted(zip(bl.delays(mode, len(targets), self.d["delay"]), targets))

        async def run() -> None:
            start = time.monotonic()
            for delay, e in pairs:
                wait = delay - (time.monotonic() - start)
                if wait > 0:
                    await asyncio.sleep(wait)
                self._send(e, look, transition)

        self._propagation = self.hass.async_create_task(run())

    # ---- the look

    async def set_look(self, change: dict, source: str | None = None, why: str = "") -> None:
        """Change the bond's look. source: the member it came from (already looks like it)."""
        change = dict(change)
        effect = change.pop("effect", MISSING)
        if effect is not MISSING and (eid := self.hub.effect_id(effect)) and not self.players(self.hub.effects[eid]):
            effect = MISSING  # no member can play it: the rest of the change still applies
        old, new, native = self.effect, self.effect, None
        color_given = bool(fx.color_of(change))
        if effect is not MISSING:
            eid = self.hub.effect_id(effect)
            new = eid if eid else None
            native = effect if not eid and effect not in NO_EFFECT else None
        elif old and color_given and not fx.uses_base_color(self.hub.effects.get(old) or {}):
            new = None  # a colour for an effect with colours of its own (Fireplace...): the colour wins
        fade = None
        if new != old:
            # Each mode keeps its colour: remember the one we leave, come back to the one we go to.
            self.modes[old or ""] = self._player.color_now() if old and self._player else fx.color_of(self.look)
            remembered = self.modes.get(new or "") or (self.modes.get("") if old else None)
            if remembered and not color_given:
                self.look = fx.with_color(self.look, remembered)
            fade = fx.FADE
        self.look = bl.merge(self.look, change)
        self.effect = new
        if effect is not MISSING:
            if native:
                self.look["effect"] = native
            else:
                self.look.pop("effect", None)
        # Off keeps the effect: turning the bond on again plays it again ("None" clears it).
        self.stop_tasks()
        if source is not None and not self.look.get("on"):
            self.hub.driver(source).drop_waiting()  # it is off already: no late effect frame for it
        if why:
            self.trace("action", why, source)
        if self.effect and self.look.get("on"):
            self._start_effect(fade or 0.0)
        else:
            self._spread(self.look, [e for e in self.members if e != source or fade], fade)
        self.m.changed(self)

    def refresh(self) -> None:
        """Send the look to everyone again (after members, calibration or mode changed)."""
        self.stop_tasks()
        if self.effect and self.look.get("on"):
            self._start_effect()
        else:
            self._spread(self.look, list(self.members))

    def resume(self) -> None:
        if self.effect and self.look.get("on") and self.members:
            self._start_effect()

    def stop_tasks(self) -> None:
        for t in self._fx:
            t.cancel()
        self._fx = []
        self.frames = {}
        for h in self._later:
            h.cancel()
        self._later = []
        if self._propagation and not self._propagation.done():
            self._propagation.cancel()

    def _start_effect(self, fade: float = 0.0) -> None:
        """Independent: every member runs its own copy (spread/inverted as configured); otherwise one series spread in the bond's mode."""
        effect = self.hub.effects.get(self.effect)
        players = self.players(effect) if effect else []
        if not players:
            self.effect = None
            self._spread(self.look, list(self.members), fade or None)
            return
        speed = self.d["effect_speed"]
        base_dir = -1 if self.d["effect_direction"] == "reverse" else 1
        if self.d["mode"] == "independent":
            n = len(players)
            spread = self.d["effect_spread"] and n > 1
            for i, e in enumerate(players):
                direction = -base_dir if (self.d["effect_direction"] == "alternate" and i % 2 == 1) else base_dir
                hue_offset = (360.0 * i / n) if (spread and fx.loops_hue(effect)) else 0.0
                frame_offset = i if spread else 0
                self._fx.append(self.hass.async_create_background_task(
                    self._play(effect, [e], seed=i, fade=fade, speed=speed, direction=direction, hue_offset=hue_offset, frame_offset=frame_offset),
                    f"companion bond effect {self.id} {e}"))
        else:
            # Background tasks: an effect plays forever, so Home Assistant's start-up must not wait for it.
            self._fx.append(self.hass.async_create_background_task(
                self._play(effect, None, fade=fade, speed=speed, direction=base_dir, mode=self.d["mode"]), f"companion bond effect {self.id}"))
        for e in self.members:
            if e not in players:
                self._send(e, self.look, fade or None)

    async def _play(
        self,
        effect: dict,
        only: list[str] | None,
        seed: int | None = None,
        fade: float = 0.0,
        speed: float = 1.0,
        direction: int = 1,
        hue_offset: float = 0.0,
        frame_offset: int = 0,
        mode: str = "mirror",
    ) -> None:
        player = fx.Player(effect, self.look, seed=seed, fade=fade, speed=speed, direction=direction, hue_offset=hue_offset, frame_offset=frame_offset)
        if not only or only == self.players(effect)[:1]:
            self._player = player  # its colour is remembered when the bond leaves this effect
        playing = set(only or self.players(effect))
        next_at = time.monotonic()
        while True:
            targets = [e for e in only or self.members if self.hub.plays(e, effect)]
            for e in playing - set(targets):
                if e in self.members:
                    self._send(e, self.look)  # only now known not to play it (it was still starting up)
            playing = set(targets)
            if only and not targets:
                return
            look, t, transition = player.next()
            t = max(t, self.hub.pace)
            tr = round(min(transition * 1.05, t + 0.15), 2) if transition else None
            for delay, e in zip(bl.delays(mode, len(targets), min(self.d["delay"], t * 2)), targets):
                if delay <= 0:
                    self._send(e, look, tr)
                else:
                    self._later.append(self.hass.loop.call_later(delay, lambda e=e, tr=tr: self._send(e, look, tr)))
            self._later = [h for h in self._later if not h.cancelled() and h.when() > self.hass.loop.time()]
            next_at += t
            wait = next_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            else:
                next_at = time.monotonic()

    # ---- membership

    async def add(self, entities: list[str]) -> None:
        for e in entities:
            if e in self.members:
                continue
            other = self.m.bond_of(e)
            if other is not None and other is not self:
                await other.remove([e], restore=False)
            d = self.hub.driver(e)
            d.stop_effect()
            now = d.current()
            self.snapshots.setdefault(e, now)
            first = not self.members
            self.members.append(e)
            if first:
                self.look = self.transform.to_reference(now, e)  # the first gives the bond its look
            self.trace("action", f"{self._friendly(e)} joined" + (" and gave the bond its look" if first else ""), e)
        # Everyone again, through the new calibration: the reference depends on who is in the bond.
        self.refresh()
        self.m.changed(self)

    async def absorb(self, other: Bond) -> None:
        """Take in another bond's members (they keep the state they had before their first bond)."""
        other.stop_tasks()
        self.m.bonds.pop(other.id, None)
        for e in other.members:
            if e not in self.members:
                self.members.append(e)
                self.snapshots.setdefault(e, other.snapshots.get(e) or self.hub.driver(e).current())
        self.trace("action", f"Merged with the bond {other.name}")

    async def remove(self, entities: list[str], restore: bool = True) -> None:
        self.detach(entities, restore)

    def detach(self, entities: list[str], restore: bool) -> None:
        """Finish registry removals before another light can take the same id."""
        for e in entities:
            if e not in self.members:
                continue
            self.members.remove(e)
            self._kept.pop(e, None)
            snap = self.snapshots.pop(e, None)
            if restore and snap is not None:
                self.hub.driver(e).send(snap)
            self.trace("action", f"{self._friendly(e)} left" + (", back to how it was" if restore and snap else ""), e)
        if len(self.members) < 2:
            # One member is not a bond: the last one stays as it is.
            self.trace("note", "The bond is gone (one member left)")
            self.snapshots.clear()
            self.m.dissolve(self, entities)
            return
        self.refresh()
        self.m.changed(self, entities)

    def rename(self, old: str, new: str) -> None:
        """A member's entity id changed."""
        self.members[self.members.index(old)] = new
        for kept in (self.snapshots, self._kept, self.frames):
            if old in kept:
                kept[new] = kept.pop(old)
        if old in self._pending:
            self._pending.pop(old)()
        for q in self.m.questions.values():
            if q["entity"] == old:
                q["entity"] = new
        self._transform = None
        self.stop_tasks()
        self.hass.loop.call_soon(self.resume)  # once the light itself has moved to the new id too
        self.m.changed(self)

    # ---- changes by hand

    @callback
    def member_changed(self, entity_id: str, new_state) -> None:
        if new_state is None or new_state.state in ("unavailable", "unknown"):
            return
        actual = bl.look_of(new_state.state, dict(new_state.attributes), kind_of(entity_id))
        driver = self.hub.driver(entity_id)
        by_person = new_state.context is not None and new_state.context.user_id is not None
        ours = new_state.context is not None and new_state.context.id in driver.ours
        if new_state.state == "off" and self.look.get("on") and not ours and self.kind in bl.TOGGLES:
            # Turning one member off turns the bond off, right away, even while an effect runs (whatever the
            # setting for changes by hand: an effect would otherwise turn it back on).
            if entity_id in self._pending:
                self._pending.pop(entity_id)()
            self.hass.async_create_task(self.set_look({"on": False}, source=entity_id, why=f"{self._friendly(entity_id)} was turned off: the bond turns off"))
            return
        if new_state.state == "on" and not self.look.get("on") and not ours and self.kind in bl.TOGGLES:
            # Turning one on turns the bond on, with the effect it had.
            if entity_id in self._pending:
                self._pending.pop(entity_id)()
            self.hass.async_create_task(self.set_look({"on": True}, source=None if self.effect else entity_id, why=f"{self._friendly(entity_id)} was turned on: the bond turns on"))
            return
        if driver.is_echo(new_state.context, actual):
            return
        if self._fx and not by_person:
            # While an effect plays, only a person's change counts. Anything else (a late report, which some bulbs
            # send long after a fade, or the bulb's own app) is put right by the next frame: the effect goes on.
            return
        kept = self._kept.get(entity_id)
        if kept is not None and not bl.differs(actual, kept):
            return
        if driver.expect is None and not bl.differs(self.transform.to_reference(actual, entity_id), self.look):
            return
        if entity_id in self._pending:
            self._pending.pop(entity_id)()
        self._pending[entity_id] = self.hass.loop.call_later(
            DEBOUNCE, lambda: self.hass.async_create_task(self._changed_by_hand(entity_id))).cancel

    async def _changed_by_hand(self, entity_id: str) -> None:
        self._pending.pop(entity_id, None)
        if entity_id not in self.members:
            return
        actual = self.hub.driver(entity_id).current()
        if not bl.differs(actual, self.transform.to_member(self.look, entity_id)):
            return
        self.trace("trigger", f"{self._friendly(entity_id)} was changed by hand", entity_id)
        action = self.d["manual"]
        if action == "ask":
            await self._ask(entity_id, actual)
        else:
            await self.resolve(entity_id, {"apply": "apply", "keep": "keep", "snap": "undo", "leave": "leave"}[action], f"setting: {action}")

    async def resolve(self, entity_id: str, choice: str, why: str) -> None:
        name = self._friendly(entity_id)
        actual = self.hub.driver(entity_id).current()
        if choice == "apply" and why.startswith("setting"):
            now = time.monotonic()
            if now < self._apply_paused_until:
                choice = "keep"
            else:
                self._applies.append(now)
                if len(self._applies) == LOOP_LIMIT and now - self._applies[0] < LOOP_WINDOW:
                    self._apply_paused_until = now + 60
                    self._applies.clear()
                    self.trace("error", f"Changes by hand came {LOOP_LIMIT} times in {LOOP_WINDOW} s: the members seem to be "
                                        "echoing each other. Not applying changes by hand for a minute.", entity_id)
                    choice = "keep"
        if choice == "apply":
            ref = self.transform.to_reference(actual, entity_id)
            change = {k: v for k, v in ref.items() if k in ("on", "brightness", "hs_color", "color_temp_kelvin", "value", "position")}
            native = actual.get("effect")
            if self.effect and self.look.get("on"):
                # A Companion effect goes on: the change becomes its brightness (and its colour, for effects that
                # play around the light's colour). A bulb reports no effect of ours, so that never ends it; only
                # one of the bulb's own effects takes over.
                keep = ("on", "brightness", *(fx.COLOR_KEYS if fx.uses_base_color(self.hub.effects.get(self.effect) or {}) else ()))
                change = {k: v for k, v in change.items() if k in keep}
                if native not in NO_EFFECT:
                    change["effect"] = native
            elif self.look.get("on") or not self.effect:
                change["effect"] = native  # (turning a member on keeps the bond's effect)
            await self.set_look(change, source=entity_id, why=f"Change on {name} applied to the whole bond ({why})")
        elif choice == "leave":
            self.trace("action", f"{name} leaves the bond and keeps its setting ({why})", entity_id)
            await self.remove([entity_id], restore=False)
        elif choice == "undo":
            self.trace("action", f"{name} set back to the bond's look ({why})", entity_id)
            self._send(entity_id, self.look)
        else:
            self._kept[entity_id] = actual
            self.trace("note", f"{name} keeps its own setting until the bond changes ({why})", entity_id)

    async def _ask(self, entity_id: str, actual: dict) -> None:
        token = secrets.token_hex(4).upper()
        self._kept[entity_id] = actual  # left alone while waiting for the answer
        name = self._friendly(entity_id)
        others = ", ".join(self._friendly(e) for e in self.members if e != entity_id)
        q = {"token": token, "bond": self.id, "entity": entity_id, "name": name, "asked": datetime.datetime.now().astimezone().isoformat(), "notified": []}
        self.m.questions[token] = q
        for svc in self.d["notify"]:
            domain, service = svc.split(".", 1) if "." in svc else ("notify", svc)
            try:
                await self.hass.services.async_call(domain, service, {
                    "title": f"{name} was changed by hand",
                    "message": f"It is bonded with {others}. What should happen? (In {self.d['timeout']} s: {self.d['default']})",
                    "data": {"tag": f"companion_{token}", "actions": [
                        {"action": f"COMPANION_{token}_APPLY", "title": "Apply to all"},
                        {"action": f"COMPANION_{token}_LEAVE", "title": "Leave the bond"},
                        {"action": f"COMPANION_{token}_UNDO", "title": "Undo"}]},
                })
                q["notified"].append(f"{domain}.{service}")
            except Exception as e:  # noqa: BLE001
                self.trace("error", f"Could not notify {domain}.{service}: {e}")
        q["timer"] = self.hass.loop.call_later(
            self.d["timeout"], lambda: self.hass.async_create_task(self.m.answer(token, self.d["default"]))).cancel
        self.trace("note", f"Asking what to do with {name}" + (f" ({', '.join(q['notified'])})" if q["notified"] else " (in Companion)"), entity_id)
        self.m.changed(self)

    def info(self) -> dict:
        t = self.transform
        effect = self.hub.effects.get(self.effect) if self.effect else None
        return {
            "id": self.id, "kind": self.kind, "name": self.name, "settings": self.d, "members": list(self.members),
            "look": self.look, "effect": effect["name"] if effect else None,
            "steady": [m for m in self.members if effect and not self.hub.plays(m, effect)],
            "calibrated": {m: t.calibrated(m) for m in self.members} if t.method != "none" and len(t.to_m) > 1 else {},
            "suggest": [list(p) for p in t.suggestions(self.hub.calibration)],
            "questions": [{k: v for k, v in q.items() if k != "timer"} for q in self.m.questions.values() if q["bond"] == self.id],
        }
