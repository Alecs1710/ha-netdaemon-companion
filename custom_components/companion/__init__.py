"""Companion: build NetDaemon automations and pools in Home Assistant, and see what they do and why.

Adds a sidebar panel built from Home Assistant's own controls. Automations and pools are YAML files in
/config/companion. Saving only changes those files; the changes stay pending until you apply them. Applying
generates NetDaemon C# into /config/companion/netdaemon (NetDaemon's app folder) and restarts NetDaemon.
"""

from __future__ import annotations

import dataclasses
import logging
import pathlib
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import generator, panel_kit
from .bonds import BondError, BondManager
from .lights import LightHub
from .linked import LinkedEntities
from .const import BASE_FOLDER, DOMAIN, NETDAEMON_FOLDER, PANEL_ELEMENT, PANEL_URL_PATH, STATIC_URL
from .store import Store
from .supervisor import Supervisor, SupervisorError

_LOGGER = logging.getLogger(__name__)
FRONTEND = pathlib.Path(__file__).parent / "frontend"
KIND = vol.In(["automation", "pool", "shape"])
PLATFORMS = ["switch", "light", "select", "number", "sensor"]


class Companion:
    """Shared state: the file store, the Supervisor client and the last deploy."""

    def __init__(self, hass: HomeAssistant, version: str) -> None:
        self.hass = hass
        self.version = version
        self.store = Store(pathlib.Path(hass.config.path(BASE_FOLDER)))
        self.supervisor = Supervisor(hass)
        self.last_deploy: dict[str, Any] = {}
        self.lights = LightHub(hass, pathlib.Path(hass.config.path(BASE_FOLDER)))
        self.bonds = BondManager(hass, pathlib.Path(hass.config.path(BASE_FOLDER)), self.lights)
        self.linked = LinkedEntities(hass, self.store)
        self.add_switches = None  # set by the switch platform
        self.switches: dict[str | None, Any] = {}

    # ---- kill switches

    async def sync_switches(self) -> None:
        """One kill switch per automation (plus one for all); removed with the automation."""
        if self.add_switches is None:
            return
        from .switch import KillSwitch

        automations = await self.hass.async_add_executor_job(self.store.list_automations)
        wanted = {a["id"]: a for a in automations if not a.get("broken")}
        new = []
        if None not in self.switches:
            self.switches[None] = KillSwitch(self, None, "All automations", True)
            new.append(self.switches[None])
        for aid, a in wanted.items():
            if aid in self.switches:
                self.switches[aid].rename(a["name"])
            else:
                self.switches[aid] = KillSwitch(self, aid, a["name"], a.get("enabled", True))
                new.append(self.switches[aid])
        if new:
            self.add_switches(new)
        registry = er.async_get(self.hass)
        for aid in [k for k in self.switches if k is not None and k not in wanted]:
            entity = self.switches.pop(aid)
            if entity.entity_id and registry.async_get(entity.entity_id):
                registry.async_remove(entity.entity_id)

    def switch_ids(self) -> tuple[dict[str, str], str | None]:
        """Kill switch entity ids: (automation id -> entity id, the 'all' switch)."""
        registry = er.async_get(self.hass)
        out = {}
        for aid in self.switches:
            entity_id = registry.async_get_entity_id("switch", DOMAIN, f"automation_{aid}" if aid else "all")
            if aid and entity_id:
                out[aid] = entity_id
        return out, registry.async_get_entity_id("switch", DOMAIN, "all")

    # ---- pending changes and applying them

    async def pending(self) -> list[dict]:
        switches, kill_all = self.switch_ids()
        return await self.hass.async_add_executor_job(self.store.pending, switches, kill_all)

    async def deploy(self, reason: str, restart: bool = True) -> dict[str, Any]:
        """Write the changes to NetDaemon's folder. NetDaemon picks up model.json by itself within seconds;
        it is only restarted when compiled C# (a C# block or a Companion update) changed."""
        switches, kill_all = self.switch_ids()
        result = dataclasses.asdict(await self.hass.async_add_executor_job(self.store.deploy, reason, False, switches, kill_all))
        result["restart"] = None
        result["needs_restart"] = Store.needs_restart(result["changed"])
        if result["changed"]:
            _LOGGER.info("%s: %d file(s) changed in %s", reason, len(result["changed"]), NETDAEMON_FOLDER)
            if restart and result["needs_restart"] and self.supervisor.available:
                try:
                    result["restart"] = {"ok": True, "message": await self.supervisor.restart()}
                except SupervisorError as e:
                    result["restart"] = {"ok": False, "message": str(e)}
        if result.get("error"):
            _LOGGER.error("Deploy failed: %s", result["error"])
        self.last_deploy = result
        return result


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    integration = await async_get_integration(hass, DOMAIN)
    companion = Companion(hass, str(integration.version))
    hass.data[DOMAIN] = companion

    # The panel (and its copy of ha-panel-kit in frontend/kit/) and the dashboard tile feature ("Bond with…").
    await panel_kit.async_register_panel(
        hass, folder=FRONTEND, static_url=STATIC_URL, module="companion-panel.js", url_path=PANEL_URL_PATH,
        element=PANEL_ELEMENT, title="Companion", icon="mdi:robot-outline", config={"version": companion.version})
    await panel_kit.async_add_extra_module(hass, folder=FRONTEND, static_url=STATIC_URL, name="companion-features.js")
    _register_commands(hass)
    _register_services(hass)
    await companion.lights.async_load()
    await companion.bonds.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await companion.linked.sync()
    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, companion.linked.registry_changed))
    # Clean up empty devices still linked to Companion (or remove them if Companion is their only entry).
    from homeassistant.helpers import device_registry as dr

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    for dev in list(dr.async_entries_for_config_entry(dev_reg, entry.entry_id)):
        if not er.async_entries_for_device(ent_reg, dev.id, include_disabled_entities=True):
            # Newer Home Assistant: a device belongs to one config entry (config_entry_id).
            owner = getattr(dev, "config_entry_id", None)
            if (owner == entry.entry_id) if owner is not None else dev.config_entries <= {entry.entry_id}:
                dev_reg.async_remove_device(dev.id)
            else:
                dev_reg.async_update_device(dev.id, remove_config_entry_id=entry.entry_id)
    # Nothing is written to NetDaemon's folder here: a Companion update shows up as a pending change.
    hass.async_create_task(companion.pending())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if DOMAIN in hass.data:
        await hass.data[DOMAIN].bonds.async_unload()
        await hass.data[DOMAIN].lights.async_unload()
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    hass.data.pop(DOMAIN, None)
    return ok


def _companion(hass: HomeAssistant) -> Companion:
    return hass.data[DOMAIN]


@callback
def _register_commands(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_commands"):
        return
    hass.data[f"{DOMAIN}_commands"] = True
    for command in (
        ws_status, ws_netdaemon, ws_netdaemon_action, ws_netdaemon_log, ws_list, ws_get, ws_save, ws_delete,
        ws_export, ws_import, ws_preview, ws_traces, ws_traces_clear, ws_manifest, ws_pending, ws_apply, ws_command,
        ws_lights, ws_archive_import, ws_archive_delete, ws_bond_create, ws_bond_leave, ws_bond_settings, ws_bond_answer,
        ws_effect_save, ws_effect_delete, ws_effect_try, ws_calibration_show, ws_calibration_save, ws_calibration_pair, ws_calibration_done,
        ws_light_settings, ws_light_effect_settings,
        ws_versions, ws_version, ws_discard, ws_live,
    ):
        websocket_api.async_register_command(hass, command)


def _originals(hass: HomeAssistant, entity_ids: list[str]) -> list[str]:
    """Companion lights stand for their original light."""
    c = _companion(hass)
    by_wrapper = {w.entity_id: real for real, w in c.lights.wrappers.items() if w.entity_id}
    return list(dict.fromkeys(by_wrapper.get(e, e) for e in entity_ids))


@callback
def _register_services(hass: HomeAssistant) -> None:
    """Bonds for scripts, dashboards and voice: bond, unbond, and a bond's settings."""
    if hass.services.has_service(DOMAIN, "bond"):
        return
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import config_validation as cv

    from .bonds import SETTINGS

    entities = vol.All(cv.ensure_list, [cv.entity_id])
    settings = {vol.Optional(k): object for k in SETTINGS}

    async def bond(call):
        extra = {k: call.data[k] for k in SETTINGS if k in call.data}
        try:
            keep = _originals(hass, [call.data["keep"]])[0] if call.data.get("keep") else None
            start = _originals(hass, [call.data["start"]])[0] if call.data.get("start") else None
            await _companion(hass).bonds.bond(_originals(hass, call.data["entity_id"]), extra or None, keep, start)
        except BondError as e:
            raise HomeAssistantError(str(e)) from e

    async def unbond(call):
        await _companion(hass).bonds.unbond(_originals(hass, call.data["entity_id"]), call.data.get("restore", True))

    async def bond_settings(call):
        m = _companion(hass).bonds
        extra = {k: call.data[k] for k in SETTINGS if k in call.data}
        for b in {m.bond_of(e) for e in _originals(hass, call.data["entity_id"])} - {None}:
            await m.set_settings(b.id, extra)

    async def cycle_mode(call):
        c = _companion(hass)
        seen_bonds: set[str] = set()
        direction = -1 if call.data.get("direction") == "previous" else 1
        custom_modes = call.data.get("modes")
        include_native = call.data.get("include_native", True)
        for real in _originals(hass, call.data["entity_id"]):
            b = c.bonds.bond_of(real)
            if b is not None:
                if b.id in seen_bonds:
                    continue
                seen_bonds.add(b.id)
            w = c.lights.wrappers.get(real)
            if w is None:
                continue
            if custom_modes:
                pool = list(custom_modes)
            elif include_native:
                pool = list(w.effect_list)
            else:
                pool = ["None", *c.lights.effect_names(b.members if b is not None else [real])]
            if not pool:
                continue
            current = w.effect or "None"
            if current in pool:
                nxt = pool[(pool.index(current) + direction) % len(pool)]
            else:
                nxt = pool[0] if direction == 1 else pool[-1]
            await w.async_turn_on(effect=nxt)

    async def effect_settings(call):
        c = _companion(hass)
        seen_bonds: set[str] = set()
        for real in _originals(hass, call.data["entity_id"]):
            b = c.bonds.bond_of(real)
            if b is not None:
                if b.id in seen_bonds:
                    continue
                seen_bonds.add(b.id)
                change: dict = {}
                if "speed" in call.data:
                    change["effect_speed"] = call.data["speed"]
                if "direction" in call.data:
                    change["effect_direction"] = call.data["direction"]
                if "spread" in call.data:
                    change["effect_spread"] = call.data["spread"]
                if change:
                    await c.bonds.set_settings(b.id, change)
            else:
                direction = call.data.get("direction")
                c.lights.set_light_effect_settings(
                    real,
                    speed=call.data.get("speed"),
                    direction=direction if direction in ("forward", "reverse") else None,
                )

    hass.services.async_register(DOMAIN, "bond", bond, vol.Schema({vol.Required("entity_id"): entities, vol.Optional("keep"): cv.entity_id, vol.Optional("start"): cv.entity_id, **settings}))
    hass.services.async_register(DOMAIN, "unbond", unbond, vol.Schema({vol.Required("entity_id"): entities, vol.Optional("restore", default=True): bool}))
    hass.services.async_register(DOMAIN, "bond_settings", bond_settings, vol.Schema({vol.Required("entity_id"): entities, **settings}))
    hass.services.async_register(DOMAIN, "effect_settings", effect_settings, vol.Schema({
        vol.Required("entity_id"): entities,
        vol.Optional("speed"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10.0)),
        vol.Optional("direction"): vol.In(["forward", "reverse", "alternate"]),
        vol.Optional("spread"): bool,
    }))
    hass.services.async_register(DOMAIN, "cycle_mode", cycle_mode, vol.Schema({
        vol.Required("entity_id"): entities,
        vol.Optional("direction", default="next"): vol.In(["next", "previous"]),
        vol.Optional("include_native", default=True): bool,
        vol.Optional("modes"): vol.All(cv.ensure_list, [cv.string]),
    }))


def _run(hass: HomeAssistant, func, *args):
    return hass.async_add_executor_job(func, *args)


@websocket_api.websocket_command({vol.Required("type"): "companion/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_status(hass, connection, msg):
    c = _companion(hass)
    counts = await _run(hass, lambda: (len(list(c.store.automations.glob("*.yaml"))), len(list(c.store.pools.glob("*.yaml")))))
    pending = await c.pending()
    connection.send_result(msg["id"], {
        "version": c.version, "deploy": c.last_deploy, "netdaemon_folder": NETDAEMON_FOLDER,
        "automations": counts[0], "pools": counts[1], "problems": c.store.problems, "pending": pending,
    })


@websocket_api.websocket_command({vol.Required("type"): "companion/netdaemon"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_netdaemon(hass, connection, msg):
    connection.send_result(msg["id"], await _companion(hass).supervisor.netdaemon_info())


@websocket_api.websocket_command({vol.Required("type"): "companion/netdaemon/action", vol.Required("action"): vol.In(["configure", "restart", "start"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_netdaemon_action(hass, connection, msg):
    c = _companion(hass)
    sup = c.supervisor
    try:
        if msg["action"] == "configure":
            # NetDaemon restarts with Companion's folder, so it should hold the current automations.
            await c.deploy("Pointed NetDaemon at Companion", restart=False)
        action = {"configure": sup.configure, "restart": lambda: sup.restart(force=True), "start": sup.start}[msg["action"]]
        connection.send_result(msg["id"], {"ok": True, "message": await action()})
    except SupervisorError as e:
        connection.send_result(msg["id"], {"ok": False, "message": str(e)})


@websocket_api.websocket_command({vol.Required("type"): "companion/netdaemon/log"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_netdaemon_log(hass, connection, msg):
    try:
        connection.send_result(msg["id"], await _companion(hass).supervisor.logs())
    except SupervisorError as e:
        connection.send_result(msg["id"], {"lines": [], "error": str(e)})


@websocket_api.websocket_command({vol.Required("type"): "companion/list", vol.Required("kind"): KIND})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_list(hass, connection, msg):
    c = _companion(hass)
    func = {"automation": c.store.list_automations, "pool": c.store.list_pools, "shape": c.store.list_shapes}[msg["kind"]]
    items = await _run(hass, func)
    if msg["kind"] == "pool":
        items = await _run(hass, c.store.add_linked, items)
    if msg["kind"] == "automation":
        switches, _ = c.switch_ids()
        for a in items:
            a["switch"] = switches.get(a["id"])
    connection.send_result(msg["id"], items)


@websocket_api.websocket_command({vol.Required("type"): "companion/get", vol.Required("kind"): KIND, vol.Required("item_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(hass, connection, msg):
    store = _companion(hass).store
    try:
        item = await _run(hass, store.get, msg["kind"], msg["item_id"])
    except Exception:  # noqa: BLE001 - missing or unreadable file
        connection.send_error(msg["id"], "not_found", "Not found.")
        return
    if msg["kind"] == "pool":
        pools = await _run(hass, store.list_pools)
        item["member_of"] = next((p.get("member_of", []) for p in pools if p["id"] == msg["item_id"]), [])
    key = msg["item_id"] if msg["kind"] == "automation" else f"{msg['kind']}:{msg['item_id']}"
    connection.send_result(msg["id"], {"item": item, "problems": store.problems.get(key, [])})


@websocket_api.websocket_command({
    vol.Required("type"): "companion/save", vol.Required("kind"): KIND, vol.Required("item"): dict,
    vol.Optional("original_id"): vol.Any(str, None),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass, connection, msg):
    c = _companion(hass)
    problems, item = await _run(hass, c.store.save, msg["kind"], msg["item"], msg.get("original_id"))
    if problems:
        connection.send_result(msg["id"], {"ok": False, "problems": problems, "item": item})
        return
    if msg["kind"] == "automation":
        await c.sync_switches()
    else:
        original = msg.get("original_id")
        await c.linked.sync((original, item["id"]) if msg["kind"] == "pool" and original and original != item["id"] else None)
    connection.send_result(msg["id"], {"ok": True, "item": item, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/delete", vol.Required("kind"): KIND, vol.Required("item_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete(hass, connection, msg):
    c = _companion(hass)
    problems = await _run(hass, c.store.delete, msg["kind"], msg["item_id"])
    if problems:
        connection.send_result(msg["id"], {"ok": False, "problems": problems})
        return
    await c.sync_switches()
    await c.linked.sync()
    connection.send_result(msg["id"], {"ok": True, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/export", vol.Required("kind"): KIND, vol.Required("item_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_export(hass, connection, msg):
    text = await _run(hass, _companion(hass).store.export_text, msg["kind"], msg["item_id"])
    connection.send_result(msg["id"], {"yaml": text, "filename": f"{msg['item_id']}.yaml"})


@websocket_api.websocket_command({vol.Required("type"): "companion/import", vol.Required("text"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_import(hass, connection, msg):
    c = _companion(hass)
    imported, problems = await _run(hass, c.store.import_text, msg["text"])
    await c.sync_switches()
    await c.linked.sync()
    connection.send_result(msg["id"], {"ok": bool(imported) and not problems, "imported": imported, "problems": problems, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/preview", vol.Required("kind"): KIND, vol.Required("item"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass, connection, msg):
    store = _companion(hass).store
    pools = await _run(hass, store.pool_ids)
    if msg["kind"] == "automation":
        d = generator.normalize(msg["item"])
        slots_of = await _run(hass, store.slots_of)
        problems = generator.validate(d, pools, slots_of)
        if problems:
            runs = None
        elif d.get("for_each"):
            all_pools = {p["id"]: p for p in await _run(hass, store.filled_pools)}
            runs = [generator.model_automation(i) for i in generator.instances(d, all_pools)] or None
        else:
            runs = generator.model_automation(d)
        code = "" if problems or not generator.code_blocks(d) else generator.generate_code([d])
    elif msg["kind"] == "shape":
        d = generator.normalize_shape(msg["item"])
        problems = generator.validate_shape(d)
        runs, code = None, ""
    else:
        d = generator.normalize_pool(msg["item"])
        problems = generator.validate_pool(d, pools | {d["id"]})
        runs = None if problems else generator.model_pool(d)
        code = ""
    import json
    connection.send_result(msg["id"], {"problems": problems, "yaml": Store.dump(d), "model": json.dumps(runs, indent=2, ensure_ascii=False) if runs else "", "csharp": code})


@websocket_api.websocket_command({
    vol.Required("type"): "companion/traces", vol.Optional("days", default=2): int, vol.Optional("automation", default=""): str,
    vol.Optional("kind", default=""): str, vol.Optional("q", default=""): str, vol.Optional("limit", default=500): int,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_traces(hass, connection, msg):
    store = _companion(hass).store
    records = await _run(hass, store.read_traces, msg["days"], msg["automation"], msg["kind"], msg["q"], min(2000, msg["limit"]))
    connection.send_result(msg["id"], records)


@websocket_api.websocket_command({vol.Required("type"): "companion/traces/clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_traces_clear(hass, connection, msg):
    await _run(hass, _companion(hass).store.clear_traces)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/manifest"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_manifest(hass, connection, msg):
    connection.send_result(msg["id"], await _run(hass, _companion(hass).store.read_manifest))


@websocket_api.websocket_command({vol.Required("type"): "companion/pending"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_pending(hass, connection, msg):
    c = _companion(hass)
    connection.send_result(msg["id"], {"pending": await c.pending(), "problems": c.store.problems})


@websocket_api.websocket_command({
    vol.Required("type"): "companion/command", vol.Required("command"): vol.In(["stop", "run"]), vol.Required("automation"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_command(hass, connection, msg):
    """Stop or run an automation now; NetDaemon's Companion runtime listens for this event."""
    hass.bus.async_fire("companion_command", {"command": msg["command"], "automation": msg["automation"]})
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/apply"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_apply(hass, connection, msg):
    """Write the pending changes to NetDaemon's folder and restart NetDaemon (asked for in the panel)."""
    connection.send_result(msg["id"], await _companion(hass).deploy("Applied from the panel"))


# ---------------------------------------------------------------- bonds (live; not pending, not NetDaemon)

def _lights_info(hass) -> dict:
    c = _companion(hass)
    hub = c.lights
    wrappers = {e: w for e, w in sorted(hub.wrappers.items()) if hub.exists(e)}
    lights = sorted({*wrappers, *(m for b in c.bonds.bonds.values() if b.kind == "light" for m in b.members)})
    return {
        "archive": hub.archive.info(),
        "bonds": [b.info() for b in sorted(c.bonds.bonds.values(), key=lambda b: b.name.lower())],
        "effects": sorted(hub.effects.values(), key=lambda e: e["name"].lower()),
        "plays": {e["id"]: [x for x in lights if hub.plays(x, e)] for e in hub.effects.values()},
        "pairs": [{"a": p["a"], "b": p["b"], "color": len(p.get("color") or []), "bright": len(p.get("bright") or []), "white": len(p.get("white") or [])} for p in hub.pairs if hub.exists(p["a"]) and hub.exists(p["b"])],
        "settings": {**hub.settings, **{k: [e for e in hub.settings[k] if hub.exists(e)] for k in ("no_bonds", "no_effects")}},
        "lights": [
            {
                "entity_id": real,
                "companion": w.entity_id,
                "effect": hub.drivers[real].effect if real in hub.drivers else None,
                "speed": hub.drivers[real].effect_speed if real in hub.drivers else 1.0,
                "direction": hub.drivers[real].effect_direction if real in hub.drivers else "forward",
            }
            for real, w in wrappers.items()
        ],
    }


@websocket_api.websocket_command({vol.Required("type"): "companion/lights"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_lights(hass, connection, msg):
    connection.send_result(msg["id"], _lights_info(hass))


@websocket_api.websocket_command({vol.Required("type"): "companion/archive/import", vol.Required("key"): str, vol.Required("entity_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_archive_import(hass, connection, msg):
    c = _companion(hass)
    try:
        await c.lights.archive.import_to(msg["key"], _originals(hass, [msg["entity_id"]])[0], c.bonds)
    except (ValueError, BondError) as e:
        connection.send_result(msg["id"], {"ok": False, "problems": [str(e)]})
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/archive/delete", vol.Required("key"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_archive_delete(hass, connection, msg):
    try:
        _companion(hass).lights.archive.delete(msg["key"])
    except ValueError as e:
        connection.send_result(msg["id"], {"ok": False, "problems": [str(e)]})
        return
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/bonds/create", vol.Required("entity_ids"): [str], vol.Optional("settings"): dict, vol.Optional("keep"): vol.Any(str, None), vol.Optional("start"): vol.Any(str, None)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_create(hass, connection, msg):
    try:
        keep = _originals(hass, [msg["keep"]])[0] if msg.get("keep") else None
        start = _originals(hass, [msg["start"]])[0] if msg.get("start") else None
        b = await _companion(hass).bonds.bond(_originals(hass, msg["entity_ids"]), msg.get("settings"), keep, start)
    except BondError as e:
        connection.send_result(msg["id"], {"ok": False, "problems": [str(e)]})
        return
    connection.send_result(msg["id"], {"ok": True, "bond": b.info()})


@websocket_api.websocket_command({vol.Required("type"): "companion/bonds/leave", vol.Required("entity_ids"): [str], vol.Optional("restore", default=True): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_leave(hass, connection, msg):
    await _companion(hass).bonds.unbond(_originals(hass, msg["entity_ids"]), msg["restore"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/bonds/settings", vol.Required("bond_id"): str, vol.Required("settings"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_settings(hass, connection, msg):
    m = _companion(hass).bonds
    if msg["bond_id"] not in m.bonds:
        connection.send_error(msg["id"], "not_found", "That bond is gone.")
        return
    connection.send_result(msg["id"], (await m.set_settings(msg["bond_id"], msg["settings"])).info())


@websocket_api.websocket_command({vol.Required("type"): "companion/effects/save", vol.Required("effect"): dict, vol.Optional("original_id"): vol.Any(str, None)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_effect_save(hass, connection, msg):
    c = _companion(hass)
    problems, d = await c.lights.save_effect(msg["effect"], msg.get("original_id"))
    if not problems:
        await c.bonds.lights_changed()
    connection.send_result(msg["id"], {"ok": not problems, "problems": problems, "effect": d})


@websocket_api.websocket_command({vol.Required("type"): "companion/effects/delete", vol.Required("effect_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_effect_delete(hass, connection, msg):
    await _companion(hass).lights.delete_effect(msg["effect_id"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/effects/try", vol.Required("entity_id"): str, vol.Optional("effect_id"): vol.Any(str, None)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_effect_try(hass, connection, msg):
    """Run an effect (or stop: no effect_id) on a light, or on its whole bond."""
    c = _companion(hass)
    real = _originals(hass, [msg["entity_id"]])[0]
    effect = c.lights.effects.get(msg.get("effect_id") or "")
    b = c.bonds.bond_of(real)
    if effect and not any(c.lights.plays(e, effect) for e in (b.members if b is not None else [real])):
        connection.send_result(msg["id"], {"ok": False, "problems": ["This light can't play this effect, or is left out of effects (Settings)."]})
        return
    if b is not None:
        await b.set_look({"on": True, "effect": effect["name"] if effect else "None"}, why="Effect tried in Companion")
    else:
        d = c.lights.driver(real)
        if effect:
            d.start_effect(effect["id"], {**d.current(), **({"brightness": d.effect_base["brightness"]} if d.effect and d.effect_base.get("brightness") else {}), "on": True})
        elif d.effect:
            d.end_effect({})
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/calibration/show", vol.Required("entity_id"): str, vol.Required("look"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_show(hass, connection, msg):
    """The calibration screen: exactly this command on this light (its bond and effects leave it alone)."""
    hub = _companion(hass).lights
    real = _originals(hass, [msg["entity_id"]])[0]
    hub.show_raw(real, {"on": True, **msg["look"]})
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/calibration/save", vol.Required("pair"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_save(hass, connection, msg):
    c = _companion(hass)
    p = msg["pair"]
    p["a"], p["b"] = _originals(hass, [p["a"]])[0], _originals(hass, [p["b"]])[0]
    c.lights.save_pair(p)
    c.bonds.recalibrated()
    connection.send_result(msg["id"], _lights_info(hass))


@websocket_api.websocket_command({vol.Required("type"): "companion/calibration/pair", vol.Required("a"): str, vol.Required("b"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_pair(hass, connection, msg):
    """A pair's saved samples, seen from a."""
    connection.send_result(msg["id"], {"pair": _companion(hass).lights.pair(*_originals(hass, [msg["a"], msg["b"]]))})


@websocket_api.websocket_command({vol.Required("type"): "companion/calibration/done"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_done(hass, connection, msg):
    """Leave the calibration screen: the lights go back to their bonds."""
    c = _companion(hass)
    c.lights.calibrating.clear()
    c.bonds.recalibrated()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({vol.Required("type"): "companion/lights/settings", vol.Required("settings"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_light_settings(hass, connection, msg):
    c = _companion(hass)
    settings = dict(msg["settings"])
    before = {k: list(c.lights.settings[k]) for k in ("no_bonds", "no_effects")}
    for k in before:
        if isinstance(settings.get(k), list):
            settings[k] = _originals(hass, settings[k])
    await c.lights.set_settings(settings)
    if before != {k: c.lights.settings[k] for k in before}:
        await c.bonds.lights_changed()
    connection.send_result(msg["id"], _lights_info(hass))


@websocket_api.websocket_command({
    vol.Required("type"): "companion/lights/effect_settings",
    vol.Required("entity_id"): str,
    vol.Optional("speed"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10.0)),
    vol.Optional("direction"): vol.In(["forward", "reverse"]),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_light_effect_settings(hass, connection, msg):
    _companion(hass).lights.set_light_effect_settings(msg["entity_id"], msg.get("speed"), msg.get("direction"))
    connection.send_result(msg["id"], _lights_info(hass))


@websocket_api.websocket_command({vol.Required("type"): "companion/bonds/answer", vol.Required("token"): str, vol.Required("choice"): vol.In(["apply", "leave", "undo", "keep"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_answer(hass, connection, msg):
    connection.send_result(msg["id"], {"ok": await _companion(hass).bonds.answer(msg["token"], msg["choice"])})


# ---------------------------------------------------------------- history and live view

@websocket_api.websocket_command({vol.Required("type"): "companion/versions", vol.Required("kind"): KIND, vol.Required("item_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_versions(hass, connection, msg):
    connection.send_result(msg["id"], await _run(hass, _companion(hass).store.versions, msg["kind"], msg["item_id"]))


@websocket_api.websocket_command({vol.Required("type"): "companion/version", vol.Required("kind"): KIND, vol.Required("item_id"): str, vol.Required("version"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_version(hass, connection, msg):
    try:
        item = await _run(hass, _companion(hass).store.version, msg["kind"], msg["item_id"], msg["version"])
    except Exception:  # noqa: BLE001 - missing or unreadable
        connection.send_error(msg["id"], "not_found", "Not found.")
        return
    connection.send_result(msg["id"], {"item": item})


@websocket_api.websocket_command({vol.Required("type"): "companion/discard"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_discard(hass, connection, msg):
    """Put the YAML back as it was last applied (the discarded versions stay in the history)."""
    c = _companion(hass)
    changed = await _run(hass, c.store.discard)
    await c.sync_switches()
    await c.linked.sync()
    connection.send_result(msg["id"], {"changed": changed, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/live"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_live(hass, connection, msg):
    connection.send_result(msg["id"], await _run(hass, _companion(hass).store.read_status))
