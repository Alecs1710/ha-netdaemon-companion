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
from homeassistant.loader import async_get_integration

from . import generator
from .const import BASE_FOLDER, DOMAIN, NETDAEMON_FOLDER, PANEL_ELEMENT, PANEL_URL_PATH, STATIC_URL
from .store import Store
from .supervisor import Supervisor, SupervisorError

_LOGGER = logging.getLogger(__name__)
FRONTEND = pathlib.Path(__file__).parent / "frontend"
KIND = vol.In(["automation", "pool"])


class Companion:
    """Shared state: the file store, the Supervisor client and the last deploy."""

    def __init__(self, hass: HomeAssistant, version: str) -> None:
        self.hass = hass
        self.version = version
        self.store = Store(pathlib.Path(hass.config.path(BASE_FOLDER)))
        self.supervisor = Supervisor(hass)
        self.last_deploy: dict[str, Any] = {}

    async def pending(self) -> list[dict]:
        return await self.hass.async_add_executor_job(self.store.pending)

    async def deploy(self, reason: str, restart: bool = True) -> dict[str, Any]:
        result = dataclasses.asdict(await self.hass.async_add_executor_job(self.store.deploy, reason))
        result["restart"] = None
        if result["changed"]:
            _LOGGER.info("%s: %d file(s) changed in %s", reason, len(result["changed"]), NETDAEMON_FOLDER)
            if restart and self.supervisor.available:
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
    # Nothing is written to NetDaemon's folder here: a Companion update shows up as a pending change.
    hass.async_create_task(companion.pending())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    hass.data.pop(DOMAIN, None)
    return True


def _companion(hass: HomeAssistant) -> Companion:
    return hass.data[DOMAIN]


@callback
def _register_commands(hass: HomeAssistant) -> None:
    if hass.data.get(f"{DOMAIN}_commands"):
        return
    hass.data[f"{DOMAIN}_commands"] = True
    for command in (
        ws_status, ws_netdaemon, ws_netdaemon_action, ws_netdaemon_log, ws_list, ws_get, ws_save, ws_delete,
        ws_export, ws_import, ws_preview, ws_traces, ws_traces_clear, ws_manifest, ws_pending, ws_apply,
    ):
        websocket_api.async_register_command(hass, command)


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
    store = _companion(hass).store
    func = store.list_automations if msg["kind"] == "automation" else store.list_pools
    connection.send_result(msg["id"], await _run(hass, func))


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
    key = msg["item_id"] if msg["kind"] == "automation" else f"pool:{msg['item_id']}"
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
    connection.send_result(msg["id"], {"ok": bool(imported) and not problems, "imported": imported, "problems": problems, "pending": await c.pending()})


@websocket_api.websocket_command({vol.Required("type"): "companion/preview", vol.Required("kind"): KIND, vol.Required("item"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass, connection, msg):
    store = _companion(hass).store
    pools = await _run(hass, store.pool_ids)
    if msg["kind"] == "automation":
        d = generator.normalize(msg["item"])
        problems = generator.validate(d, pools)
        code = "" if problems else generator.generate(d)
    else:
        d = generator.normalize_pool(msg["item"])
        problems = generator.validate_pool(d, pools | {d["id"]})
        code = "" if problems else generator.generate_pools([d])
    connection.send_result(msg["id"], {"problems": problems, "yaml": Store.dump(d), "csharp": code})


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


@websocket_api.websocket_command({vol.Required("type"): "companion/apply"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_apply(hass, connection, msg):
    """Write the pending changes to NetDaemon's folder and restart NetDaemon (asked for in the panel)."""
    connection.send_result(msg["id"], await _companion(hass).deploy("Applied from the panel"))
