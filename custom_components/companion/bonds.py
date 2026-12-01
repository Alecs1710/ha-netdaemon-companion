"""Bonds: live groups of lights (or switches) that change together.

A bond has a look (on/off, brightness, colour, effect). Members follow it in the bond's mode: all at once
(mirror), one after another (wave), each after a random delay (random), or, for effects, each running its own
copy (independent). Joining saves a light's state; leaving restores it. A change made to a member by hand is
noticed (Companion's own commands are not) and handled as the bond says: apply it to all, keep it, undo it,
let the light leave, or ask, with a phone notification that has buttons.

Bonds run in this integration, not in NetDaemon: they need real Home Assistant entities (a light per bond)
and react to every state change. What they do is written to the same Timeline.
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
from typing import Any, Callable

import yaml
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store as HaStore

from . import bond_logic as bl

_LOGGER = logging.getLogger(__name__)
ECHO_SECONDS = 2.5  # changes this soon after Companion's own command count as its echo
DEBOUNCE = 1.2  # a change by hand is handled once it settles (dimming sends many updates)
MISSING = object()
EFFECT_BY_LABEL = {label: key for key, label in bl.EFFECTS.items()}
NO_EFFECT = (None, "", "none", "None", "off", "Off")


def normalize_bond(d: dict) -> dict:
    d = dict(d or {})
    out = {
        "id": str(d.get("id") or ""),
        "name": str(d.get("name") or "").strip(),
        "mode": d.get("mode") if d.get("mode") in bl.MODES else "mirror",
        "delay": max(0.0, min(30.0, float(d.get("delay") if d.get("delay") not in (None, "") else 0.5))),
        "manual": d.get("manual") if d.get("manual") in bl.MANUAL else "ask",
        "notify": [str(x) for x in d.get("notify") or [] if x],
        "timeout": max(10, min(3600, int(d.get("timeout") or 120))),
        "default": d.get("default") if d.get("default") in bl.CHOICES else "apply",
        "pools": [str(x) for x in d.get("pools") or [] if x],
    }
    return out


def validate_bond(d: dict) -> list[str]:
    from .generator import ID

    errors = []
    if not d["name"]:
        errors.append("Give the bond a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    return errors


class BondManager:
    def __init__(self, hass: HomeAssistant, base: pathlib.Path, store=None) -> None:
        self.hass = hass
        self.store = store  # Companion's file store, for pool definitions
        self._sync_handle = None
        self.folder = base / "bonds"
        self.traces = base / "traces"
        self._state = HaStore(hass, 1, "companion.bonds")
        self.bonds: dict[str, Bond] = {}
        self.questions: dict[str, dict] = {}
        self.adders: dict[str, Callable] = {}  # platform -> async_add_entities
        self.entity_factories: dict[str, Callable] = {}  # platform -> (bond) -> entity
        self.entities: dict[tuple[str, str], Any] = {}  # (platform, bond id) -> entity
        self._unsubs: list[Callable] = []
        self._run = int(time.time())

    # ---- loading and saving

    def _read_all(self) -> list[dict]:
        out = []
        for path in sorted(self.folder.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                data.setdefault("id", path.stem)
                out.append(normalize_bond(data))
            except (OSError, ValueError, yaml.YAMLError) as e:
                _LOGGER.warning("Cannot read bond %s: %s", path, e)
        return out

    async def async_load(self) -> None:
        defs = await self.hass.async_add_executor_job(self._read_all)
        saved = await self._state.async_load() or {}
        for d in defs:
            self.bonds[d["id"]] = Bond(self, d, saved.get(d["id"], {}))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state))
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._on_notification_action))
        # Pools are live: a light added to an area (or a device to a label) joins bonds that use that pool.
        for event in ("entity_registry_updated", "device_registry_updated", "area_registry_updated", "label_registry_updated"):
            self._unsubs.append(self.hass.bus.async_listen(event, lambda _e: self.sync_soon()))
        self.sync_soon(2)
        for bond in self.bonds.values():
            bond.resume()

    @callback
    def sync_soon(self, delay: float = 5) -> None:
        """Bring bonds that use pools in line with what the pools cover now (debounced)."""
        if self._sync_handle:
            self._sync_handle.cancel()
        self._sync_handle = self.hass.loop.call_later(delay, lambda: self.hass.async_create_task(self.sync_pools()))

    async def sync_pools(self) -> None:
        self._sync_handle = None
        if self.store is None or not any(b.d["pools"] for b in self.bonds.values()):
            return
        from .pool_resolve import _index, resolve_pool

        pools = {p["id"]: p for p in await self.hass.async_add_executor_job(self.store.list_pools, False) if not p.get("broken")}
        index = _index(self.hass)
        for bond in list(self.bonds.values()):
            if bond.d["pools"] or bond.from_pools:
                covered = set()
                for pid in bond.d["pools"]:
                    if pid in pools:
                        covered |= resolve_pool(self.hass, pools[pid], pools, index, frozenset({pid}))
                bond.from_pools = sorted(e for e in covered if e.split(".")[0] in bl.DOMAINS)
                await bond.sync()

    async def async_unload(self) -> None:
        for u in self._unsubs:
            u()
        for bond in self.bonds.values():
            bond.stop_tasks()
        await self._state.async_save(self._snapshot())

    def _snapshot(self) -> dict:
        return {bid: b.persist() for bid, b in self.bonds.items()}

    def changed(self, bond: Bond | None = None) -> None:
        """Save the live state soon and refresh the bond's entities and the panel."""
        self._state.async_delay_save(self._snapshot, 1)
        for (platform, bid), entity in list(self.entities.items()):
            if bond is None or bid == bond.id:
                if entity.hass:
                    entity.async_write_ha_state()
        self.hass.bus.async_fire("companion_bonds_updated", {"bond": bond.id if bond else None})

    def _write_def(self, d: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{d['id']}.yaml").write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True), encoding="utf-8")

    async def save(self, d: dict, members: list[str] | None, original_id: str | None) -> tuple[list[str], dict]:
        d = normalize_bond(d)
        problems = validate_bond(d)
        if not problems and d["id"] != original_id and d["id"] in self.bonds:
            problems = [f"A bond with the id '{d['id']}' already exists."]
        if problems:
            return problems, d
        if original_id and original_id != d["id"] and original_id in self.bonds:
            await self.delete(original_id, keep_members=True)
        await self.hass.async_add_executor_job(self._write_def, d)
        bond = self.bonds.get(d["id"])
        if bond is None:
            bond = self.bonds[d["id"]] = Bond(self, d, {})
            self._add_entities(bond)
        else:
            bond.d = d
        if members is not None:
            bond.explicit = list(dict.fromkeys(members))
            bond.excluded = [e for e in bond.excluded if e not in members]
        await self.sync_pools() if bond.d["pools"] else None
        await bond.sync()
        bond.trace("note", "Settings saved", trigger="panel")
        self.changed(bond)
        return [], d

    async def delete(self, bond_id: str, keep_members: bool = False) -> None:
        bond = self.bonds.pop(bond_id, None)
        if bond is None:
            return
        if not keep_members:
            await bond._remove(list(bond.members))
        bond.stop_tasks()
        await self.hass.async_add_executor_job(lambda: (self.folder / f"{bond_id}.yaml").unlink(missing_ok=True))
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        for key in [k for k in self.entities if k[1] == bond_id]:
            entity = self.entities.pop(key)
            if entity.entity_id and registry.async_get(entity.entity_id):
                registry.async_remove(entity.entity_id)
        self.changed()

    def _add_entities(self, bond: Bond) -> None:
        for platform, add in self.adders.items():
            if (platform, bond.id) not in self.entities:
                entity = self.entity_factories[platform](self, bond)
                self.entities[(platform, bond.id)] = entity
                add([entity])

    def register_platform(self, platform: str, add: Callable, factory: Callable) -> None:
        self.adders[platform] = add
        self.entity_factories[platform] = factory
        for bond in self.bonds.values():
            self._add_entities(bond)

    def entity_id(self, platform: str, bond_id: str) -> str | None:
        e = self.entities.get((platform, bond_id))
        return e.entity_id if e else None

    def bond_of(self, entity_id: str) -> Bond | None:
        return next((b for b in self.bonds.values() if entity_id in b.members), None)

    # ---- events

    @callback
    def _on_state(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        for bond in self.bonds.values():
            if entity_id in bond.members:
                bond.member_changed(entity_id, event.data.get("new_state"))

    @callback
    def _on_notification_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if not action.startswith("COMPANION_"):
            return
        parts = action.split("_")
        if len(parts) == 3:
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
        if bond is not None and choice in bl.CHOICES:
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
    def __init__(self, manager: BondManager, d: dict, saved: dict) -> None:
        self.m = manager
        self.hass = manager.hass
        self.d = d
        self.members: list[str] = list(saved.get("members") or [])  # who is in it now
        self.explicit: list[str] = list(saved.get("explicit", self.members))  # added one by one
        self.excluded: list[str] = list(saved.get("excluded") or [])  # from a pool, but taken out by hand
        self.from_pools: list[str] = list(saved.get("from_pools") or [])
        self.snapshots: dict[str, dict] = dict(saved.get("snapshots") or {})
        self.look: dict = dict(saved.get("look") or {"on": False})
        self.effect: str | None = saved.get("effect")
        self._expect: dict[str, tuple[float, dict]] = {}
        self._ours: dict[str, collections.deque] = {}  # entity -> ids of Companion's recent commands
        self._kept: dict[str, dict] = {}
        self._pending: dict[str, Callable] = {}
        self._propagation: asyncio.Task | None = None
        self._fx: list[asyncio.Task] = []

    @property
    def id(self) -> str:
        return self.d["id"]

    @property
    def name(self) -> str:
        return self.d["name"]

    def persist(self) -> dict:
        return {"members": self.members, "explicit": self.explicit, "excluded": self.excluded, "from_pools": self.from_pools,
                "snapshots": self.snapshots, "look": self.look, "effect": self.effect}

    def trace(self, kind: str, text: str, entity: str | None = None, trigger: str = "") -> None:
        self.m.trace(self, kind, text, entity, trigger)

    def _caps(self, entity_id: str) -> dict:
        st = self.hass.states.get(entity_id)
        return bl.capabilities(entity_id.split(".")[0], st.attributes if st else {})

    def _current(self, entity_id: str) -> dict:
        st = self.hass.states.get(entity_id)
        return bl.look_of(st.state if st else None, dict(st.attributes) if st else {}, entity_id.split(".")[0])

    def _friendly(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        return st.attributes.get("friendly_name", entity_id) if st else entity_id

    def native_effects(self) -> list[str]:
        out: set[str] = set()
        for e in self.members:
            out.update(x for x in self._caps(e)["effects"] if x not in NO_EFFECT)
        return sorted(out)

    # ---- sending

    async def _send(self, entity_id: str, look: dict, transition: float | None = None) -> None:
        domain, service, data = bl.command(look, self._caps(entity_id), transition)
        if service is None:
            return  # nothing in this look applies to this kind of entity
        self._expect[entity_id] = (time.monotonic(), look)
        context = Context()
        self._ours.setdefault(entity_id, collections.deque(maxlen=30)).append(context.id)
        try:
            await self.hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=False, context=context)
        except Exception as e:  # noqa: BLE001 - one failing light must not stop the bond
            self.trace("error", f"{self._friendly(entity_id)}: {e}", entity_id)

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
                await self._send(e, look, transition)

        self._propagation = self.hass.async_create_task(run())

    # ---- the look

    async def set_look(self, change: dict, source: str | None = None, why: str = "") -> None:
        change = dict(change)
        effect = change.pop("effect", MISSING)
        self.look = bl.merge(self.look, change)
        if effect is not MISSING:
            if effect in EFFECT_BY_LABEL or effect in bl.EFFECTS:
                self.effect = EFFECT_BY_LABEL.get(effect, effect)
                self.look.pop("effect", None)
            elif effect in NO_EFFECT:
                self.effect = None
                self.look.pop("effect", None)
            else:
                self.effect = None
                self.look["effect"] = effect
        if not self.look.get("on"):
            self.effect = None
        self.stop_tasks()
        if why:
            self.trace("action", why, source)
        if self.effect and self.look.get("on"):
            self._start_effect()
        else:
            self._spread(self.look, [e for e in self.members if e != source])
        self.m.changed(self)

    def resume(self) -> None:
        if self.effect and self.look.get("on") and self.members:
            self._start_effect()

    def stop_tasks(self) -> None:
        for t in self._fx:
            t.cancel()
        self._fx = []
        if self._propagation and not self._propagation.done():
            self._propagation.cancel()

    def _start_effect(self) -> None:
        """Companion's effects. Independent: every member runs its own; else one series spread in the mode."""
        name = self.effect
        self.trace("note", f"Effect {bl.EFFECTS.get(name, name)} started ({self.d['mode']})")
        if self.d["mode"] == "independent":
            for i, e in enumerate(list(self.members)):
                self._fx.append(self.hass.async_create_task(self._effect_loop(name, [e], seed=i)))
        else:
            self._fx.append(self.hass.async_create_task(self._effect_loop(name, None)))

    async def _effect_loop(self, name: str, only: list[str] | None, seed: int | None = None) -> None:
        fx = bl.Effect(name, self.look, seed=seed)
        while True:
            look, interval = fx.next()
            interval = max(interval, bl.MIN_INTERVAL)
            targets = only or list(self.members)
            mode = "mirror" if only else self.d["mode"]
            for delay, e in zip(bl.delays(mode, len(targets), min(self.d["delay"], interval * 2)), targets):
                if delay <= 0:
                    self.hass.async_create_task(self._send(e, look, interval))
                else:
                    self.hass.loop.call_later(delay, lambda e=e: self.hass.async_create_task(self._send(e, look, interval)))
            await asyncio.sleep(interval)

    # ---- membership

    async def sync(self) -> None:
        """Members = added one by one + the bond's pools (minus those taken out by hand)."""
        wanted = list(dict.fromkeys(self.explicit + [e for e in self.from_pools if e not in self.excluded]))
        gone = [e for e in self.members if e not in wanted]
        if gone:
            await self._remove(gone)
        new = [e for e in wanted if e not in self.members]
        if new:
            await self._add(new)

    async def join(self, entities: list[str]) -> None:
        """Add entities (as members in their own right)."""
        for e in entities:
            if e not in self.explicit:
                self.explicit.append(e)
            if e in self.excluded:
                self.excluded.remove(e)
        await self.sync()

    async def leave(self, entities: list[str], restore: bool = True) -> None:
        """Take entities out; one that came from a pool stays out until it is added again."""
        for e in entities:
            if e in self.explicit:
                self.explicit.remove(e)
            if e in self.from_pools and e not in self.excluded:
                self.excluded.append(e)
        await self._remove([e for e in entities if e in self.members], restore)

    async def _add(self, entities: list[str]) -> None:
        for e in entities:
            if e in self.members:
                continue
            other = self.m.bond_of(e)
            if other is not None and other is not self:
                await other._remove([e])
            now = self._current(e)
            self.snapshots[e] = now
            first = not self.members
            self.members.append(e)
            if first and not self.look.get("on"):
                self.look = dict(now)  # the first light gives the bond its look
            self.trace("action", f"{self._friendly(e)} joined" + (" and gave the bond its look" if first else ""), e)
            if not first:
                self.stop_tasks()
                if self.effect and self.look.get("on"):
                    self._start_effect()
                else:
                    await self._send(e, self.look)
        self.m.changed(self)

    async def _remove(self, entities: list[str], restore: bool = True) -> None:
        for e in entities:
            if e not in self.members:
                continue
            self.members.remove(e)
            self._expect.pop(e, None)
            self._kept.pop(e, None)
            snap = self.snapshots.pop(e, None)
            if restore and snap is not None:
                await self._send(e, snap)
            self.trace("action", f"{self._friendly(e)} left" + (", back to how it was" if restore and snap else ""), e)
        if self._fx:
            self.stop_tasks()
            if self.effect and self.look.get("on") and self.members:
                self._start_effect()
        self.m.changed(self)

    # ---- changes by hand

    @callback
    def member_changed(self, entity_id: str, new_state) -> None:
        if new_state is None or new_state.state in ("unavailable", "unknown"):
            return
        context = new_state.context
        if context is not None and context.id in self._ours.get(entity_id, ()):
            return  # Companion's own command
        actual = bl.look_of(new_state.state, dict(new_state.attributes), entity_id.split(".")[0])
        expected = self._expect.get(entity_id)
        # A change made by a person (app, dashboard, voice) always counts. Other changes right after Companion's
        # command may be the device reporting back late (Zigbee, MQTT), so they count only once they settle.
        by_person = context is not None and context.user_id is not None
        if not by_person:
            if expected is not None and (time.monotonic() - expected[0] < ECHO_SECONDS or not bl.differs(actual, expected[1])):
                return
            if self._fx and expected is not None and time.monotonic() - expected[0] < ECHO_SECONDS * 2:
                return
        kept = self._kept.get(entity_id)
        if kept is not None and not bl.differs(actual, kept):
            return
        if expected is None and not bl.differs(actual, self.look):
            return
        if entity_id in self._pending:
            self._pending.pop(entity_id)()
        self._pending[entity_id] = self.hass.loop.call_later(
            DEBOUNCE, lambda: self.hass.async_create_task(self._changed_by_hand(entity_id))).cancel

    async def _changed_by_hand(self, entity_id: str) -> None:
        self._pending.pop(entity_id, None)
        if entity_id not in self.members:
            return
        actual = self._current(entity_id)
        if not bl.differs(actual, self.look):
            return
        name = self._friendly(entity_id)
        self.trace("trigger", f"{name} was changed by hand", entity_id)
        action = self.d["manual"]
        if action == "ask":
            await self._ask(entity_id, actual)
        else:
            await self.resolve(entity_id, {"apply": "apply", "keep": "keep", "snap": "undo", "leave": "leave"}[action], f"setting: {action}")

    async def resolve(self, entity_id: str, choice: str, why: str) -> None:
        name = self._friendly(entity_id)
        actual = self._current(entity_id)
        if choice == "apply":
            change = {k: v for k, v in actual.items() if k in ("on", "brightness", "hs_color", "color_temp_kelvin", "value", "position")}
            change["effect"] = actual.get("effect")
            await self.set_look(change, source=entity_id, why=f"Change on {name} applied to the whole bond ({why})")
        elif choice == "leave":
            self.trace("action", f"{name} leaves the bond and keeps its setting ({why})", entity_id)
            await self.leave([entity_id], restore=False)
        elif choice == "undo":
            self.trace("action", f"{name} set back to the bond's look ({why})", entity_id)
            await self._send(entity_id, self.look)
        else:
            self._kept[entity_id] = actual
            self.trace("note", f"{name} keeps its own setting until the bond changes ({why})", entity_id)

    async def _ask(self, entity_id: str, actual: dict) -> None:
        token = secrets.token_hex(4).upper()
        self._kept[entity_id] = actual  # left alone while waiting for the answer
        name = self._friendly(entity_id)
        q = {"token": token, "bond": self.id, "entity": entity_id, "name": name, "asked": datetime.datetime.now().astimezone().isoformat(), "notified": []}
        self.m.questions[token] = q
        for svc in self.d["notify"]:
            domain, service = svc.split(".", 1) if "." in svc else ("notify", svc)
            try:
                await self.hass.services.async_call(domain, service, {
                    "title": f"{name} was changed by hand",
                    "message": f"It is in the bond {self.name}. What should happen? (In {self.d['timeout']} s: {self.d['default']})",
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
        return {
            **self.d, "members": list(self.members), "explicit": list(self.explicit), "excluded": list(self.excluded),
            "from_pools": list(self.from_pools), "look": self.look, "effect": self.effect,
            "light": self.m.entity_id("light", self.id), "select": self.m.entity_id("select", self.id),
            "questions": [{k: v for k, v in q.items() if k != "timer"} for q in self.m.questions.values() if q["bond"] == self.id],
        }
