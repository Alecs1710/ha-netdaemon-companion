"""Companion: build NetDaemon automations and pools in Home Assistant, and see what they do and why.

Adds a sidebar panel built from Home Assistant's own controls. Automations and pools are YAML files in
/config/companion. Saving only changes those files; the changes stay pending until you apply them. Applying
generates NetDaemon C# into /config/companion/netdaemon (NetDaemon's app folder) and restarts NetDaemon.
"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import pathlib
from typing import Any

import voluptuous as vol
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import generator
from .bonds import BondManager
from .const import BASE_FOLDER, DOMAIN, NETDAEMON_FOLDER, PANEL_ELEMENT, PANEL_URL_PATH, STATIC_URL
from .store import Store
from .supervisor import Supervisor, SupervisorError

_LOGGER = logging.getLogger(__name__)
FRONTEND = pathlib.Path(__file__).parent / "frontend"
KIND = vol.In(["automation", "pool", "shape"])
PLATFORMS = ["switch", "light", "select"]


class Companion:
    """Shared state: the file store, the Supervisor client and the last deploy."""

    def __init__(self, hass: HomeAssistant, version: str) -> None:
        self.hass = hass
        self.version = version
        self.store = Store(pathlib.Path(hass.config.path(BASE_FOLDER)))
        self.supervisor = Supervisor(hass)
        self.last_deploy: dict[str, Any] = {}
        self.bonds = BondManager(hass, pathlib.Path(hass.config.path(BASE_FOLDER)), self.store)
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

    panel_js = FRONTEND / "companion-panel.js"
    digest = await hass.async_add_executor_job(lambda: hashlib.sha256(panel_js.read_bytes()).hexdigest()[:10])
    await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(FRONTEND), cache_headers=False)])
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Companion",
        sidebar_icon="mdi:robot-outline",
        module_url=f"{STATIC_URL}/companion-panel.js?v={digest}",
        require_admin=True,
        config={"version": companion.version},
    )
    _register_commands(hass)
    _register_services(hass)
    await companion.bonds.async_load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Nothing is written to NetDaemon's folder here: a Companion update shows up as a pending change.
    hass.async_create_task(companion.pending())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if DOMAIN in hass.data:
        await hass.data[DOMAIN].bonds.async_unload()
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
        ws_bonds, ws_bond_save, ws_bond_delete, ws_bond_answer,
        ws_versions, ws_version, ws_discard, ws_live,
    ):
        websocket_api.async_register_command(hass, command)


@callback
def _register_services(hass: HomeAssistant) -> None:
    """Bond actions for scripts, dashboards and voice: join, leave, dissolve."""
    if hass.services.has_service(DOMAIN, "bond_join"):
        return
    from homeassistant.helpers import config_validation as cv

    entities = vol.All(cv.ensure_list, [cv.entity_id])

    async def join(call):
        bond = _companion(hass).bonds.bonds.get(call.data["bond_id"])
        if bond is None:
            raise vol.Invalid(f"There is no bond '{call.data['bond_id']}'.")
        await bond.join(call.data["entity_id"])

    async def leave(call):
        m = _companion(hass).bonds
        for e in call.data["entity_id"]:
            if (bond := m.bond_of(e)) is not None:
                await bond.leave([e], restore=call.data.get("restore", True))

    async def dissolve(call):
        bond = _companion(hass).bonds.bonds.get(call.data["bond_id"])
        if bond is not None:
            await bond._remove(list(bond.members))

    hass.services.async_register(DOMAIN, "bond_join", join, vol.Schema({vol.Required("bond_id"): str, vol.Required("entity_id"): entities}))
    hass.services.async_register(DOMAIN, "bond_leave", leave, vol.Schema({vol.Required("entity_id"): entities, vol.Optional("restore", default=True): bool}))
    hass.services.async_register(DOMAIN, "bond_dissolve", dissolve, vol.Schema({vol.Required("bond_id"): str}))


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
    if msg["kind"] == "pool":
        c.bonds.sync_soon(0.5)  # bonds that use this pool follow it right away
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
            all_pools = {p["id"]: p for p in await _run(hass, store.list_pools, False) if not p.get("broken")}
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

@websocket_api.websocket_command({vol.Required("type"): "companion/bonds"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bonds(hass, connection, msg):
    m = _companion(hass).bonds
    connection.send_result(msg["id"], [b.info() for b in sorted(m.bonds.values(), key=lambda b: b.name.lower())])


@websocket_api.websocket_command({
    vol.Required("type"): "companion/bonds/save", vol.Required("bond"): dict,
    vol.Optional("members"): vol.Any([str], None), vol.Optional("original_id"): vol.Any(str, None),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_save(hass, connection, msg):
    problems, d = await _companion(hass).bonds.save(msg["bond"], msg.get("members"), msg.get("original_id"))
    m = _companion(hass).bonds
    connection.send_result(msg["id"], {"ok": not problems, "problems": problems, "bond": m.bonds[d["id"]].info() if not problems else d})


@websocket_api.websocket_command({vol.Required("type"): "companion/bonds/delete", vol.Required("bond_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_bond_delete(hass, connection, msg):
    await _companion(hass).bonds.delete(msg["bond_id"])
    connection.send_result(msg["id"], {"ok": True})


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
    connection.send_result(msg["id"], {"changed": changed, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/live"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_live(hass, connection, msg):
    connection.send_result(msg["id"], await _run(hass, _companion(hass).store.read_status))
