"""Keep removed lights and their bond settings until they are imported or deleted."""

from __future__ import annotations

import datetime
import secrets

PREFIX = "archived."


class Archive:
    def __init__(self, hub) -> None:
        self.hub = hub
        self.entries: dict[str, dict] = {}
        self.known: dict[str, dict] = {}  # lights as last seen: {"name", "device"}, for when they are gone

    # ---- what a light is, beyond its entity id

    def remember(self, entity_id: str) -> None:
        """Only registered lights can reliably be identified as missing at startup."""
        if self.hub.registered(entity_id):
            description = self._describe(entity_id)
            if self.known.get(entity_id) != description:
                self.known[entity_id] = description
                self.hub.save_soon()

    def _describe(self, entity_id: str) -> dict:
        w = self.hub.wrappers.get(entity_id)
        if w is None or not self.hub.registered(entity_id):
            return self.known.get(entity_id) or {"name": entity_id, "device": []}
        device = getattr(w, "device_entry", None)
        ids = [f"{kind}:{domain}:{value}" for kind in ("identifiers", "connections")
               for domain, value in getattr(device, kind, None) or []]
        if getattr(device, "id", None):
            ids.append(f"device:{device.id}")
        return {"name": self.hub.clean_name(entity_id) or entity_id, "device": sorted(ids)}

    # ---- archiving

    def add(self, entity_id: str, bond: dict | None = None) -> str | None:
        """Archive what is known about an entity. bond: {"id", "settings", "members"} if it is in one.
        Nothing worth keeping: nothing is archived."""
        hub, key = self.hub, PREFIX + secrets.token_hex(8)
        # A dissolved bond may now be known only to a previously removed member.
        for other in reversed(self.entries.values()):
            previous = other["bond"]
            if previous and entity_id in previous["members"] and (not bond or previous["id"] == bond["id"]):
                if not bond:
                    bond = previous
                else:
                    archived = [m for m in previous["members"] if m in self.entries]
                    bond = {**bond, "members": [*bond["members"], *archived]}
                break
        d = hub.drivers.get(entity_id)
        entry = {
            "entity_id": entity_id, **self._describe(entity_id),
            "no_bonds": entity_id in hub.settings["no_bonds"], "no_effects": entity_id in hub.settings["no_effects"],
            "speed": d.effect_speed if d else 1.0, "direction": d.effect_direction if d else "forward",
            "modes": dict(d.modes) if d else {},
            "bond": {"id": bond["id"], "settings": dict(bond["settings"]), "members": list(bond["members"])} if bond else None,
        }
        if not (entry["bond"] or entry["no_bonds"] or entry["no_effects"] or entry["speed"] != 1.0 or entry["direction"] != "forward"
                or entry["modes"] or self._partners(entity_id)):
            return None
        entry["removed"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        self.entries[key] = entry
        self.replace(entity_id, key)
        hub.move_calibration(entity_id, key)
        return key

    def replace(self, old: str, new: str) -> None:
        """An entity got another id: archived bonds follow it."""
        for e in self.entries.values():
            if e.get("bond"):
                e["bond"]["members"] = list(dict.fromkeys(new if m == old else m for m in e["bond"]["members"]))

    def delete(self, key: str) -> None:
        if key not in self.entries:
            raise ValueError("This light is no longer in the archive.")
        del self.entries[key]
        for e in self.entries.values():
            if e.get("bond"):
                e["bond"]["members"] = [m for m in e["bond"]["members"] if m != key]
        self.hub.drop_calibration(key)
        self.hub.changed()

    # ---- importing

    async def import_to(self, key: str, entity_id: str, bonds) -> None:
        """Give an entity what was archived: its own settings are replaced, a bond it is in now is kept."""
        hub = self.hub
        if key not in self.entries:
            raise ValueError("This light is no longer in the archive.")
        if entity_id not in hub.wrappers or not hub.exists(entity_id):
            raise ValueError("Choose an existing light.")
        entry = self.entries[key]
        bonded = bonds.bond_of(entity_id) is not None
        hub.move_calibration(key, entity_id)
        for k in ("no_bonds", "no_effects"):
            hub.settings[k] = [e for e in hub.settings[k] if e != entity_id]
            if entry[k] and not (k == "no_bonds" and bonded):
                hub.settings[k].append(entity_id)
        hub.stop_unplayable()
        hub.set_light_effect_settings(entity_id, entry["speed"], entry["direction"])
        hub.driver(entity_id).modes.update(entry["modes"])
        await bonds.lights_changed()
        if entry["bond"] and not entry["no_bonds"] and not bonded:
            await self._bond_again(entry["bond"], entity_id, bonds)
        del self.entries[key]
        self.replace(key, entity_id)
        hub.changed()
        bonds.recalibrated()

    async def _bond_again(self, was: dict, entity_id: str, bonds) -> None:
        bond = bonds.bonds.get(was["id"])
        free = [m for m in was["members"] if m != entity_id and m in self.hub.wrappers and self.hub.exists(m)
                and m not in self.hub.settings["no_bonds"] and bonds.bond_of(m) is None]
        if bond is not None:
            await bonds.bond([bond.members[0], entity_id])
        elif free:
            bond = await bonds.bond([*free, entity_id], was["settings"], keep=free[0])
            for e in self.entries.values():  # the ones still archived come back to this bond
                if e.get("bond") and e["bond"]["id"] == was["id"]:
                    e["bond"]["id"] = bond.id

    # ---- for the page

    def _partners(self, key: str) -> list[str]:
        return [p["b"] if p["a"] == key else p["a"] for p in self.hub.pairs if key in (p["a"], p["b"])]

    def info(self) -> list[dict]:
        if not self.entries:
            return []
        here = {e: self._describe(e) for e in self.hub.wrappers if self.hub.exists(e)}
        names = {k: e["name"] for k, e in {**here, **self.entries}.items()}
        out = []
        for key, e in self.entries.items():
            same = [x for x, d in here.items() if set(d["device"]).intersection(e["device"])]
            match = e["entity_id"] if e["entity_id"] in here else same[0] if len(same) == 1 else None
            out.append({
                "key": key, "entity_id": e["entity_id"], "name": e["name"], "removed": e["removed"],
                "calibrated": [names.get(p, p) for p in self._partners(key)],
                "bonded": [names.get(m, m) for m in (e["bond"] or {}).get("members", []) if m != key],
                "left_out": [k for k in ("no_bonds", "no_effects") if e[k]],
                "speed": e["speed"], "direction": e["direction"], "modes": len(e["modes"]), "match": match,
            })
        return out
