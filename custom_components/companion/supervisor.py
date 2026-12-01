"""Talking to the Supervisor about the NetDaemon add-on (find, configure, restart, logs).

Uses the Supervisor API directly with Home Assistant's own token, instead of Home Assistant's internal
hassio helpers, which change between versions.
"""

from __future__ import annotations

import os
import re
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import NETDAEMON_FOLDER


class SupervisorError(Exception):
    """A Supervisor call failed; the message is meant for people."""


class Supervisor:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        host = os.environ.get("SUPERVISOR", "")
        # COMPANION_SUPERVISOR_URL / _TOKEN: only for testing against a stand-in Supervisor.
        self._base = os.environ.get("COMPANION_SUPERVISOR_URL") or (f"http://{host}" if host else "")
        self._token = os.environ.get("COMPANION_SUPERVISOR_TOKEN") or os.environ.get("SUPERVISOR_TOKEN", "")
        self._slug: str | None = None

    @property
    def available(self) -> bool:
        return bool(self._base and self._token)

    async def _call(self, method: str, path: str, payload: Any = None, text: bool = False) -> Any:
        if not self.available:
            raise SupervisorError("Home Assistant is not running with the Supervisor (no add-ons), so NetDaemon cannot be managed from here.")
        session = async_get_clientsession(self._hass)
        try:
            async with session.request(
                method, self._base + path, json=payload,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as res:
                if text:
                    body = await res.text()
                    if res.status != 200:
                        raise SupervisorError(f"The Supervisor answered {res.status} for {path}.")
                    return body
                data = await res.json(content_type=None)
                if res.status != 200 or (isinstance(data, dict) and data.get("result") == "error"):
                    message = data.get("message") if isinstance(data, dict) else None
                    raise SupervisorError(message or f"The Supervisor answered {res.status} for {path}.")
                return data.get("data", data) if isinstance(data, dict) else data
        except (aiohttp.ClientError, TimeoutError) as e:
            raise SupervisorError(f"The Supervisor is not reachable: {e}") from e

    async def netdaemon_slug(self, override: str | None = None) -> str | None:
        if override:
            return override
        if self._slug is None:
            data = await self._call("GET", "/addons")
            self._slug = next((a["slug"] for a in data.get("addons", []) if str(a.get("slug", "")).endswith("netdaemon6")), "")
        return self._slug or None

    async def netdaemon_info(self) -> dict:
        if not self.available:
            return {"available": False, "found": False, "message": "No Supervisor: install and configure NetDaemon yourself, with its app folder at /config/companion/netdaemon."}
        try:
            slug = await self.netdaemon_slug()
            if not slug:
                return {"available": True, "found": False}
            info = await self._call("GET", f"/addons/{slug}/info")
        except SupervisorError as e:
            return {"available": True, "found": False, "error": str(e)}
        options = info.get("options", {}) or {}
        folder, assembly = options.get("app_config_folder"), options.get("app_assembly")
        return {
            "available": True, "found": True, "slug": slug, "state": info.get("state"),
            "version": info.get("version"), "update_available": info.get("update_available"),
            "folder": folder, "assembly": assembly, "expected_folder": NETDAEMON_FOLDER,
            "configured": folder == NETDAEMON_FOLDER and not assembly,
        }

    async def configure(self) -> str:
        """Point NetDaemon at Companion's folder in source mode, then restart it."""
        slug = await self.netdaemon_slug()
        if not slug:
            raise SupervisorError("The NetDaemon V6 add-on is not installed.")
        info = await self._call("GET", f"/addons/{slug}/info")
        options = dict(info.get("options", {}) or {})
        options.update({"app_config_folder": NETDAEMON_FOLDER, "app_assembly": ""})
        await self._call("POST", f"/addons/{slug}/options", {"options": options})
        await self.restart(force=True)
        return "NetDaemon now uses Companion's folder and is restarting."

    async def restart(self, force: bool = False) -> str:
        slug = await self.netdaemon_slug()
        if not slug:
            raise SupervisorError("The NetDaemon V6 add-on is not installed.")
        if not force:
            info = await self._call("GET", f"/addons/{slug}/info")
            if info.get("state") != "started":
                return "NetDaemon is stopped; it loads the changes when you start it."
        await self._call("POST", f"/addons/{slug}/restart")
        return "NetDaemon is restarting to load the changes."

    async def start(self) -> str:
        slug = await self.netdaemon_slug()
        if not slug:
            raise SupervisorError("The NetDaemon V6 add-on is not installed.")
        await self._call("POST", f"/addons/{slug}/start")
        return "NetDaemon is starting."

    async def logs(self) -> dict:
        slug = await self.netdaemon_slug()
        if not slug:
            raise SupervisorError("The NetDaemon V6 add-on is not installed.")
        text = await self._call("GET", f"/addons/{slug}/logs", text=True)
        lines = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in text.splitlines()[-600:]]
        # NetDaemon logs "Failed to compile applications" followed by the C# errors when code does not compile.
        compile_error = None
        for i in range(len(lines) - 1, -1, -1):
            if "Failed to compile applications" in lines[i]:
                compile_error = "\n".join(lines[i:i + 15])
                break
            if "Successfully connected" in lines[i]:
                break
        return {"lines": lines[-400:], "compile_error": compile_error}
