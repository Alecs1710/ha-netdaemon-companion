"""Which entities a pool covers right now, from Home Assistant's registries (same rules as the C# runtime):
areas, devices, floors and labels leave out settings, diagnostic and hidden entities; pools can contain
pools (a loop stops where it starts again); exclusions and "only" filters apply."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er


def _index(hass: HomeAssistant) -> list[tuple[str, str | None, str | None, str | None, set[str], bool]]:
    ents, devs, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    out = []
    for e in ents.entities.values():
        dev = devs.async_get(e.device_id) if e.device_id else None
        area_id = e.area_id or (dev.area_id if dev else None)
        area = areas.async_get_area(area_id) if area_id else None
        labels = set(e.labels or ()) | set(dev.labels if dev else ())
        aux = e.entity_category is not None or e.hidden_by is not None
        out.append((e.entity_id, area_id, e.device_id, area.floor_id if area else None, labels, aux))
    return out


def resolve(hass: HomeAssistant, target: dict, pools: dict[str, dict], index=None, path: frozenset = frozenset()) -> set[str]:
    index = index if index is not None else _index(hass)
    t = target or {}
    found = set(t.get("entity_id") or [])
    areas, devices, floors, labels = (set(t.get(k) or []) for k in ("area_id", "device_id", "floor_id", "label_id"))
    if areas or devices or floors or labels:
        for entity_id, area, device, floor, ent_labels, aux in index:
            if not aux and (area in areas or device in devices or floor in floors or ent_labels & labels):
                found.add(entity_id)
    for pid in t.get("pool_id") or []:
        if pid in pools and pid not in path:
            found |= resolve_pool(hass, pools[pid], pools, index, path | {pid})
    if isinstance(t.get("exclude"), dict):
        found -= resolve(hass, t["exclude"], pools, index, path)
    only = t.get("only")
    return {e for e in found if e.split(".")[0] in only} if only else found


def resolve_pool(hass: HomeAssistant, pool: dict, pools: dict[str, dict], index=None, path: frozenset = frozenset()) -> set[str]:
    index = index if index is not None else _index(hass)
    from .generator import effective_rows

    rows = list(effective_rows(pool))
    slots = [v for v in (pool.get("slots") or {}).values() if v]
    if slots:
        rows.append({"target": {"entity_id": [v for v in slots if not v.startswith("pool:")], "pool_id": [v[5:] for v in slots if v.startswith("pool:")]}})
    inc, exc = set(), set()
    for r in rows:
        inc |= resolve(hass, {**r["target"], **({"only": r["only"]} if r.get("only") else {})}, pools, index, path)
    for r in pool.get("exclude") or []:
        exc |= resolve(hass, {**r["target"], **({"only": r["only"]} if r.get("only") else {})}, pools, index, path)
    return inc - exc
