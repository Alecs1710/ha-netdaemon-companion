"""Files Companion keeps in /config/companion, and deploying them into NetDaemon's folder.

  automations/<id>.yaml           your automations (the source; export/import these)
  pools/<id>.yaml                 your pools
  netdaemon/                      NetDaemon's app_config_folder
    runtime/                      the C# runtime shipped with this integration (copied here)
    automations/<id>.cs, Pools.cs generated from the YAML; never edited by hand
  traces/*.jsonl, manifest.json   written by the runtime: what ran and why

Everything here is blocking file I/O: call it from an executor.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import shutil
from dataclasses import dataclass, field

import yaml

try:
    from . import generator
except ImportError:  # loaded on its own, e.g. by the tests
    import generator

RUNTIME_SOURCE = pathlib.Path(__file__).parent / "runtime"


@dataclass
class DeployResult:
    time: str
    reason: str
    changed: list[str] = field(default_factory=list)
    problems: dict[str, list[str]] = field(default_factory=dict)
    error: str | None = None


def _keys(automation: dict) -> list[str]:
    """Keys of the C# blocks in a model automation, nested ones included."""
    out = []

    def walk(steps):
        for st in steps or []:
            if st.get("type") == "code":
                out.append(st.get("key"))
            for inner in ("conditions", "actions", "else"):
                if isinstance(st.get(inner), list):
                    walk(st[inner])
    for key in ("conditions", "actions"):
        walk(automation.get(key))
    return out


class Store:
    """Automations, pools, traces and deploys under one base folder (normally /config/companion)."""

    def __init__(self, base: pathlib.Path, runtime_source: pathlib.Path = RUNTIME_SOURCE) -> None:
        self.base = base
        self.automations = base / "automations"
        self.pools = base / "pools"
        self.shapes = base / "shapes"
        self.history = base / "history"
        self.applied = base / "applied"  # the YAML as it was last applied, for "discard pending changes"
        self.netdaemon = base / "netdaemon"
        self.runtime = self.netdaemon / "runtime"
        self.generated = self.netdaemon / "automations"
        self.traces = base / "traces"
        self.runtime_source = runtime_source
        self.problems: dict[str, list[str]] = {}
        # (pool id, slot name) -> entity id of the entities Companion made for pools, as they are now in Home
        # Assistant (a user can rename them). Without one, the id it will get is used.
        self.linked_ids: dict[tuple[str, str], str] = {}

    def ensure_folders(self) -> None:
        for folder in (self.automations, self.pools, self.shapes, self.runtime, self.generated, self.traces):
            folder.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ YAML files

    @staticmethod
    def dump(d: dict) -> str:
        return yaml.safe_dump(d, sort_keys=False, allow_unicode=True, default_flow_style=False)

    def _path(self, folder: pathlib.Path, item_id: str) -> pathlib.Path:
        if not generator.ID.match(item_id or ""):
            raise ValueError("bad id")
        return folder / f"{item_id}.yaml"

    @staticmethod
    def _read(path: pathlib.Path) -> dict:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("not a mapping")
        data.setdefault("id", path.stem)
        return data

    def pool_ids(self) -> set[str]:
        return {p.stem for p in self.pools.glob("*.yaml")}

    def list_pools(self, with_parents: bool = True) -> list[dict]:
        out = []
        for path in sorted(self.pools.glob("*.yaml")):
            try:
                out.append(generator.normalize_pool(self._read(path)))
            except (OSError, ValueError, yaml.YAMLError) as e:
                out.append({"id": path.stem, "name": path.stem, "broken": f"Cannot read {path.name}: {e}"})
        if with_parents:
            for p in out:
                p["member_of"] = [q["id"] for q in out if not q.get("broken") and q["id"] != p["id"] and p["id"] in self._included_pools(q)]
        return out

    def add_linked(self, pools: list[dict]) -> list[dict]:
        """Pools with "linked": slot name -> the entity Companion made for it."""
        shapes = self._shapes_map()
        for p in pools:
            if not p.get("broken") and p.get("shape") in shapes and (made := generator.linked(p, shapes[p["shape"]], self.linked_ids)):
                p["linked"] = made
        return pools

    def filled_pools(self) -> list[dict]:
        """Readable pools with every slot filled, as NetDaemon runs them."""
        shapes = self._shapes_map()
        return [generator.fill_linked(p, shapes, self.linked_ids) for p in self.list_pools(with_parents=False) if not p.get("broken")]

    def linked_entities(self) -> tuple[list[dict], set[str]]:
        """What Companion has to make for pools: [{pool, pool_name, slot, on}], "on" being the entity whose device
        it goes on. Also the pools whose file or blueprint is not right now, whose entities must stay."""
        shapes = self.list_shapes()
        broken_shapes = {x["id"] for x in shapes if x.get("broken") or x.get("problems")}
        shapes = {x["id"]: x for x in shapes}
        wanted, unsure = [], set()
        for p in self.list_pools(with_parents=False):
            if p.get("broken") or p.get("shape") in broken_shapes:
                unsure.add(p["id"])
            elif p.get("shape") in shapes:
                wanted.extend({"pool": p["id"], "pool_name": p["name"], "slot": s, "on": p["slots"].get(s.get("on"))}
                              for s in generator.linked_slots(p, shapes[p["shape"]]))
        return wanted, unsure

    @staticmethod
    def _included_pools(pool: dict) -> list[str]:
        return [x for row in pool.get("include", []) for x in row["target"].get("pool_id", [])]

    def list_automations(self) -> list[dict]:
        out = []
        for path in sorted(self.automations.glob("*.yaml")):
            try:
                d = generator.normalize(self._read(path))
            except (OSError, ValueError, yaml.YAMLError) as e:
                out.append({"id": path.stem, "name": path.stem, "broken": f"Cannot read {path.name}: {e}"})
                continue
            out.append({
                "id": d["id"], "name": d["name"], "enabled": d["enabled"], "dry_run": d["dry_run"],
                "triggers": len(d["triggers"]), "conditions": len(d["conditions"]), "actions": len(d["actions"]),
                "problems": self.problems.get(d["id"], []),
            })
        return out

    def _folder(self, kind: str) -> pathlib.Path:
        return {"automation": self.automations, "pool": self.pools, "shape": self.shapes}[kind]

    @staticmethod
    def _normalize(kind: str, data: dict) -> dict:
        return {"automation": generator.normalize, "pool": generator.normalize_pool, "shape": generator.normalize_shape}[kind](data)

    def list_shapes(self) -> list[dict]:
        out = []
        for path in sorted(self.shapes.glob("*.yaml")):
            try:
                d = generator.normalize_shape(self._read(path))
                d["problems"] = generator.validate_shape(d, self.shape_ids())
                out.append(d)
            except (OSError, ValueError, yaml.YAMLError) as e:
                out.append({"id": path.stem, "name": path.stem, "slots": [], "broken": f"Cannot read {path.name}: {e}"})
        return out

    def shape_ids(self) -> set[str]:
        return {p.stem for p in self.shapes.glob("*.yaml")}

    def _shapes_map(self) -> dict[str, dict]:
        return {s["id"]: s for s in self.list_shapes() if not s.get("broken")}

    def _pool_shapes(self) -> dict[str, str | None]:
        return {p["id"]: p.get("shape") for p in self.list_pools(with_parents=False) if not p.get("broken")}

    def slots_of(self) -> dict[str, list[str]]:
        """Pools an automation can run For each, with the slot names it can use."""
        shapes = self._shapes_map()
        pool_shapes = self._pool_shapes()
        out = {}
        for p in self.list_pools(with_parents=False):
            if p.get("broken"):
                continue
            sid = p.get("shape")
            if not sid and p.get("same_type"):  # a pool of pools made from one blueprint runs for each of them
                t = generator.first_type(p, pool_shapes)
                sid = t[1] if t and t[0] == "shape" else None
            if sid in shapes:
                out[p["id"]] = generator.slot_names(shapes[sid])
        return out

    def get(self, kind: str, item_id: str) -> dict:
        return self._normalize(kind, self._read(self._path(self._folder(kind), item_id)))

    def exists(self, kind: str, item_id: str) -> bool:
        folder = self._folder(kind)
        try:
            return self._path(folder, item_id).exists()
        except ValueError:
            return False

    def save(self, kind: str, defn: dict, original_id: str | None = None) -> tuple[list[str], dict]:
        """Validate and save. Returns (problems, saved definition).

        A pool may carry "member_of" (pool ids): it is then added to exactly those pools. Renaming an id
        updates every pool and automation that uses it."""
        member_of = None
        if kind == "pool" and isinstance(defn, dict) and "member_of" in defn:
            defn = dict(defn)
            member_of = [str(x) for x in defn.pop("member_of") or []]
        if kind == "automation":
            d = generator.normalize(defn)
            problems = generator.validate(d, self.pool_ids(), self.slots_of())
            folder = self.automations
        elif kind == "shape":
            d = generator.normalize_shape(defn)
            problems = generator.validate_shape(d, self.shape_ids() | {d["id"]})
            folder = self.shapes
        else:
            d = generator.normalize_pool(defn)
            problems = generator.validate_pool(d, self.pool_ids() | {d["id"]}, self._shapes_map(), self._pool_shapes() | {d["id"]: d.get("shape")})
            folder = self.pools
        if not problems and (original_id != d["id"]) and self.exists(kind, d["id"]):
            problems = [f"Something with the id '{d['id']}' already exists. Choose another name or id."]
        if not problems and kind == "pool":
            problems = self._pool_cycle_problems(d, original_id, member_of)
        if problems:
            return problems, d
        folder.mkdir(parents=True, exist_ok=True)
        target = self._path(folder, d["id"])
        self._keep_version(kind, original_id or d["id"], self.dump(d))
        target.write_text(self.dump(d), encoding="utf-8")
        if original_id and original_id != d["id"]:
            self._path(folder, original_id).unlink(missing_ok=True)
            if kind == "pool":
                self._rename_everywhere(original_id, d["id"])
        if member_of is not None:
            self._set_parents(d["id"], member_of)
        return [], d

    def set_enabled(self, automation_id: str, enabled: bool) -> None:
        """Record the kill switch in the automation's file (no validation: only this field changes)."""
        try:
            path = self._path(self.automations, automation_id)
            data = self._read(path)
        except (OSError, ValueError, yaml.YAMLError):
            return
        if data.get("enabled", True) != enabled:
            data["enabled"] = enabled
            path.write_text(self.dump(data), encoding="utf-8")

    # ------------------------------------------------------------ history

    MAX_VERSIONS = 30

    def _keep_version(self, kind: str, item_id: str, new_text: str) -> None:
        """Before a file changes, keep its old version (the last MAX_VERSIONS per item)."""
        try:
            old = self._path(self._folder(kind), item_id)
        except ValueError:
            return
        if not old.exists():
            return
        text = old.read_text(encoding="utf-8")
        if text == new_text:
            return
        folder = self.history / kind / item_id
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%f")
        (folder / f"{stamp}.yaml").write_text(text, encoding="utf-8")
        for extra in sorted(folder.glob("*.yaml"))[: -self.MAX_VERSIONS]:
            extra.unlink()

    def versions(self, kind: str, item_id: str) -> list[dict]:
        """Earlier versions of an item, newest first: [{version, time, name}]."""
        if not generator.ID.match(item_id or ""):
            return []
        out = []
        for path in sorted((self.history / kind / item_id).glob("*.yaml"), reverse=True):
            try:
                t = datetime.datetime.strptime(path.stem, "%Y%m%dT%H%M%S%f").isoformat()
                name = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("name", item_id)
            except (OSError, ValueError, yaml.YAMLError):
                continue
            out.append({"version": path.stem, "time": t, "name": name})
        return out

    def version(self, kind: str, item_id: str, version: str) -> dict:
        if not generator.ID.match(item_id or "") or not version.isalnum():
            raise ValueError("bad version")
        return self._normalize(kind, self._read(self.history / kind / item_id / f"{version}.yaml"))

    def _snapshot_applied(self) -> None:
        for kind in ("automation", "pool", "shape"):
            src, dst = self._folder(kind), self.applied / kind
            if dst.exists():
                shutil.rmtree(dst)
            dst.mkdir(parents=True, exist_ok=True)
            for f in src.glob("*.yaml"):
                shutil.copyfile(f, dst / f.name)

    def discard(self) -> list[str]:
        """Put automations, pools and shapes back as they were last applied. Returns what changed."""
        if not self.applied.exists():
            return []
        changed = []
        for kind in ("automation", "pool", "shape"):
            src, folder = self.applied / kind, self._folder(kind)
            folder.mkdir(parents=True, exist_ok=True)
            wanted = {f.name: f.read_text(encoding="utf-8") for f in src.glob("*.yaml")}
            for f in folder.glob("*.yaml"):
                if f.name not in wanted:
                    self._keep_version(kind, f.stem, "")
                    f.unlink()
                    changed.append(f"{kind} {f.stem} removed")
            for name, text in wanted.items():
                f = folder / name
                if not f.exists() or f.read_text(encoding="utf-8") != text:
                    self._keep_version(kind, f.stem, text)
                    f.write_text(text, encoding="utf-8")
                    changed.append(f"{kind} {f.stem} restored")
        return changed

    def _pool_cycle_problems(self, d: dict, original_id: str | None, member_of: list[str] | None) -> list[str]:
        """A pool may not end up inside itself, directly or through other pools."""
        pools = {p["id"]: p for p in self.list_pools(with_parents=False) if not p.get("broken")}
        graph = {pid: set(generator.pool_references(p)) for pid, p in pools.items() if pid not in (original_id, d["id"])}
        graph = {pid: {d["id"] if r == original_id else r for r in refs} for pid, refs in graph.items()}
        graph[d["id"]] = set(generator.pool_references(d))
        if member_of is not None:
            for pid, refs in graph.items():
                if pid != d["id"] and pid not in member_of:
                    refs.discard(d["id"])
            for parent in member_of:
                if parent not in graph:
                    return [f"There is no pool '{parent}' to be a member of."]
                if parent == d["id"]:
                    return ["A pool cannot be a member of itself."]
                graph[parent].add(d["id"])
        path: list[str] = []

        def walk(node: str, seen: set[str]) -> bool:
            for nxt in sorted(graph.get(node, ())):
                if nxt == d["id"]:
                    path.append(nxt)
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    path.append(nxt)
                    if walk(nxt, seen):
                        return True
                    path.pop()
            return False

        if walk(d["id"], set()):
            names = [pools.get(x, {}).get("name", x) if x != d["id"] else d["name"] for x in [d["id"], *path]]
            return ["This would put the pool inside itself: " + " → ".join(names) + "."]
        return []

    def _set_parents(self, pool_id: str, parents: list[str]) -> None:
        for p in self.list_pools(with_parents=False):
            if p.get("broken") or p["id"] == pool_id:
                continue
            has = pool_id in self._included_pools(p)
            want = p["id"] in parents
            if has == want:
                continue
            rows = [dict(r, target=dict(r["target"])) for r in p["include"]]
            if want:
                row = next((r for r in rows if not r.get("only")), None)
                if row is None:
                    rows.append({"target": {"pool_id": [pool_id]}})
                else:
                    row["target"]["pool_id"] = [*row["target"].get("pool_id", []), pool_id]
            else:
                for r in rows:
                    if pool_id in r["target"].get("pool_id", []):
                        r["target"]["pool_id"] = [x for x in r["target"]["pool_id"] if x != pool_id]
                        if not r["target"]["pool_id"]:
                            del r["target"]["pool_id"]
                rows = [r for r in rows if r["target"]]
            p["include"] = rows
            self._path(self.pools, p["id"]).write_text(self.dump(generator.normalize_pool(p)), encoding="utf-8")

    def _rename_everywhere(self, old: str, new: str) -> None:
        renamed = {old: new}
        for p in self.list_pools(with_parents=False):
            if not p.get("broken") and old in generator.pool_references(p):
                self._path(self.pools, p["id"]).write_text(self.dump(generator.rename_pool_references(p, renamed)), encoding="utf-8")
        for path in self.automations.glob("*.yaml"):
            try:
                d = generator.normalize(self._read(path))
            except (OSError, ValueError, yaml.YAMLError):
                continue
            hit = False
            for step in generator.walk_steps(d):
                t = step.get("target")
                if isinstance(t, dict) and old in t.get("pool_id", []):
                    step["target"] = self._rename_pools(t, renamed)
                    hit = True
            if hit:
                path.write_text(self.dump(d), encoding="utf-8")

    def delete(self, kind: str, item_id: str) -> list[str]:
        """Delete; refuses a pool that automations or other pools still use."""
        if kind == "pool":
            users = self.pool_users(item_id)
            if users:
                return [f"'{item_id}' is used by: {', '.join(users)}. Remove it there first."]
        if kind == "shape":
            users = [f"pool {p['name']}" for p in self.list_pools(with_parents=False) if item_id == p.get("shape")]
            users += [f"shape {x['name']}" for x in self.list_shapes() if x["id"] != item_id and any(sl.get("shape") == item_id for sl in x["slots"])]
            if users:
                return [f"'{item_id}' is used by: {', '.join(users)}. Remove it there first."]
        folder = self._folder(kind)
        self._path(folder, item_id).unlink(missing_ok=True)
        return []

    def pool_users(self, pool_id: str) -> list[str]:
        users = []
        for p in self.list_pools():
            if not p.get("broken") and pool_id in generator.pool_references(p) and p["id"] != pool_id:
                users.append(f"pool {p['name']}")
        for path in self.automations.glob("*.yaml"):
            try:
                d = generator.normalize(self._read(path))
            except (OSError, ValueError, yaml.YAMLError):
                continue
            if d.get("for_each") == pool_id or any(pool_id in (s.get("target") or {}).get("pool_id", []) for s in generator.walk_steps(d)):
                users.append(d["name"])
        return users

    def import_text(self, text: str) -> tuple[list[str], list[str]]:
        """Import one or more automations/pools from YAML text. Returns (imported names, problems).
        A document with 'include' (or an older 'target') and no 'triggers' is a pool."""
        try:
            data = list(yaml.safe_load_all(text))
        except yaml.YAMLError as e:
            return [], [f"Not valid YAML: {e}"]
        items: list = []
        for doc in data:
            items.extend(doc if isinstance(doc, list) else [doc])
        shapes = [i for i in items if isinstance(i, dict) and isinstance(i.get("slots"), list) and "triggers" not in i]
        pools = [i for i in items if isinstance(i, dict) and i not in shapes and ("include" in i or "target" in i or "shape" in i) and "triggers" not in i]
        automations = [i for i in items if isinstance(i, dict) and i not in pools and i not in shapes]
        imported, problems = [], []
        for item in shapes:  # shapes first: pools use them. An existing shape with the same id is kept.
            d = generator.normalize_shape(item)
            if self.exists("shape", d["id"]):
                continue
            errs, saved = self.save("shape", d)
            problems.extend(f"{d['name'] or 'shape'}: {e}" for e in errs)
            if not errs:
                imported.append(f"shape {saved['name']}")
        if any(not isinstance(i, dict) for i in items if i is not None):
            problems.append("Part of the file is not an automation or pool.")

        pools = self._dependency_order(pools)
        # Pools first, because automations may use them. An identical pool that already exists is reused;
        # a different one with the same id gets a new id, and the imported automations follow the rename.
        renamed: dict[str, str] = {}
        for item in pools:
            d = generator.normalize_pool(item)
            original = d["id"]
            if self.exists("pool", original):
                existing = self.get("pool", original)
                if {k: existing.get(k) for k in ("name", "include", "exclude")} == {k: d.get(k) for k in ("name", "include", "exclude")}:
                    continue  # already here, unchanged
                d["id"] = self._free_id("pool", original)
                renamed[original] = d["id"]
        for item in pools:
            d = generator.normalize_pool(item)
            if d["id"] not in renamed:
                if self.exists("pool", d["id"]):
                    continue
            else:
                d["id"] = renamed[d["id"]]
            d = generator.rename_pool_references(d, renamed)
            errs, saved = self.save("pool", d)
            problems.extend(f"{d['name'] or 'pool'}: {e}" for e in errs)
            if not errs:
                imported.append(f"pool {saved['name']}")
        for item in automations:
            d = generator.normalize(item)
            for step in generator.walk_steps(d):
                if isinstance(step.get("target"), dict):
                    step["target"] = self._rename_pools(step["target"], renamed)
            d["id"] = self._free_id("automation", d["id"]) if self.exists("automation", d["id"]) else d["id"]
            errs, saved = self.save("automation", d)
            problems.extend(f"{d['name'] or 'automation'}: {e}" for e in errs)
            if not errs:
                imported.append(f"automation {saved['name']}")
        return imported, problems

    @staticmethod
    def _dependency_order(pools: list) -> list:
        """Pools ordered so that each comes after the pools it uses (loops keep their file order)."""
        by_id = {generator.normalize_pool(p)["id"]: p for p in pools}
        out, seen = [], set()

        def visit(pid, stack=()):
            if pid in seen or pid not in by_id or pid in stack:
                return
            for ref in generator.pool_references(generator.normalize_pool(by_id[pid])):
                visit(ref, (*stack, pid))
            seen.add(pid)
            out.append(by_id[pid])
        for pid in by_id:
            visit(pid)
        return out

    def _free_id(self, kind: str, base: str) -> str:
        candidate, n = base, 2
        while self.exists(kind, candidate):
            candidate = f"{base[:56]}_{n}"
            n += 1
        return candidate

    @staticmethod
    def _rename_pools(target: dict, renamed: dict[str, str]) -> dict:
        if not renamed or not target.get("pool_id"):
            return target
        return {**target, "pool_id": [renamed.get(p, p) for p in target["pool_id"]]}

    def export_text(self, kind: str, item_id: str, with_pools: bool = True) -> str:
        """YAML of one automation or pool; an automation's pools are included so it imports anywhere."""
        d = self.get(kind, item_id)
        docs = [d]
        pools = []
        if kind == "automation" and with_pools:
            for pool_id in self._pools_used(d):
                try:
                    pools.append(self.get("pool", pool_id))
                except (OSError, ValueError, yaml.YAMLError):
                    pass
        elif kind == "pool":
            pools = [d]
        shape_ids: list[str] = []

        def add_shape(sid):
            if sid and sid not in shape_ids:
                shape_ids.append(sid)
                try:
                    for sl in self.get("shape", sid)["slots"]:
                        add_shape(sl.get("shape"))
                except (OSError, ValueError, yaml.YAMLError):
                    pass
        for p in pools:
            add_shape(p.get("shape"))
        shapes = []
        for sid in shape_ids:
            try:
                shapes.append(self.get("shape", sid))
            except (OSError, ValueError, yaml.YAMLError):
                pass
        if kind == "automation":
            docs = shapes + pools + docs
        elif kind == "pool":
            docs = shapes + docs
        return "\n---\n".join(self.dump(x) for x in docs)

    def _pools_used(self, d: dict, seen: set | None = None) -> list[str]:
        seen = seen if seen is not None else set()
        if "triggers" in d:
            refs = [p for s in generator.walk_steps(d) for p in (s.get("target") or {}).get("pool_id", [])]
            if d.get("for_each"):
                refs.insert(0, d["for_each"])
        else:
            refs = generator.pool_references(d)
        for pid in refs:
            if pid not in seen:
                seen.add(pid)
                try:
                    self._pools_used(self.get("pool", pid), seen)
                except (OSError, ValueError, yaml.YAMLError):
                    pass
        return sorted(seen)

    # ------------------------------------------------------------ deploy

    @staticmethod
    def _sha(path: pathlib.Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _write_if_changed(self, path: pathlib.Path, text: str, changed: list[str], label: str, dry_run: bool = False) -> None:
        existed = path.exists()
        if not existed or path.read_text(encoding="utf-8") != text:
            if not dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            changed.append(label if existed else f"{label} (added)")

    def sync_runtime(self, dry_run: bool = False) -> list[str]:
        changed = []
        wanted = {p.relative_to(self.runtime_source) for p in self.runtime_source.rglob("*.cs")}
        for rel in sorted(wanted):
            src, dst = self.runtime_source / rel, self.runtime / rel
            if not dst.exists() or self._sha(dst) != self._sha(src):
                changed.append(f"runtime/{rel}")
                if not dry_run:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
        if self.runtime.exists():
            for dst in self.runtime.rglob("*"):
                if dst.is_file() and dst.relative_to(self.runtime) not in wanted:
                    changed.append(f"runtime/{dst.relative_to(self.runtime)} (removed)")
                    if not dry_run:
                        dst.unlink()
        return changed

    @property
    def model_file(self) -> pathlib.Path:
        return self.netdaemon / "model.json"

    def _valid(self) -> tuple[list[dict], list[dict], dict[str, list[str]]]:
        """Valid pools and automations (all of them, on or off: the kill switch decides), and the problems."""
        problems: dict[str, list[str]] = {}
        pools = []
        for p in self.list_pools(with_parents=False):
            if "broken" in p:
                problems[f"pool:{p['id']}"] = [p["broken"]]
            else:
                pools.append(p)
        pool_ids = {p["id"] for p in pools}
        shapes = self._shapes_map()
        pool_shapes = {p["id"]: p.get("shape") for p in pools}
        valid_pools = []
        for p in pools:
            errs = generator.validate_pool(p, pool_ids, shapes, pool_shapes)
            if errs:
                problems[f"pool:{p['id']}"] = errs
            else:
                valid_pools.append(generator.fill_linked(p, shapes, self.linked_ids))
        valid_ids = {p["id"] for p in valid_pools}
        slots_of = {k: v for k, v in self.slots_of().items() if k in valid_ids}
        automations = []
        for path in sorted(self.automations.glob("*.yaml")):
            try:
                d = generator.normalize(self._read(path))
            except (OSError, ValueError, yaml.YAMLError) as e:
                problems[path.stem] = [f"Cannot read {path.name}: {e}"]
                continue
            errs = generator.validate(d, valid_ids, slots_of)
            if errs:
                problems[d["id"]] = errs
            else:
                automations.append(d)
        return valid_pools, automations, problems

    def generate_all(self, dry_run: bool = False, switches: dict | None = None, kill_all: str | None = None) -> tuple[list[str], dict[str, list[str]]]:
        """Write model.json (read live by the runtime) and Code.cs (the C# blocks, compiled on restart)."""
        changed: list[str] = []
        pools, automations, problems = self._valid()
        if not dry_run:
            self.generated.mkdir(parents=True, exist_ok=True)
        model = generator.model(automations, pools, switches, kill_all)
        text = json.dumps(model, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        self._write_if_changed(self.model_file, text, changed, "model.json", dry_run)
        self._write_if_changed(self.generated / "Code.cs", generator.generate_code(automations), changed, "automations/Code.cs", dry_run)
        for target in self.generated.glob("*"):  # classes from Companion 1.x
            if target.name != "Code.cs":
                changed.append(f"automations/{target.name} (removed)")
                if not dry_run:
                    target.unlink()
        self.problems = problems
        return changed, problems

    def deploy(self, reason: str, dry_run: bool = False, switches: dict | None = None, kill_all: str | None = None) -> DeployResult:
        """Bring NetDaemon's folder in line with the YAML. dry_run: only report what would change."""
        now = datetime.datetime.now().astimezone().isoformat()
        try:
            if not dry_run:
                self.ensure_folders()
            changed = self.sync_runtime(dry_run)
            more, problems = self.generate_all(dry_run, switches, kill_all)
            if not dry_run:
                self._snapshot_applied()
            return DeployResult(now, reason, changed + more, problems)
        except OSError as e:
            return DeployResult(now, reason, error=str(e))

    @staticmethod
    def needs_restart(changed: list[str]) -> bool:
        """Only compiled C# needs a NetDaemon restart; model.json is picked up live."""
        return any(c.split(" ")[0].endswith(".cs") for c in changed)

    def pending(self, switches: dict | None = None, kill_all: str | None = None) -> list[dict]:
        """Saved changes NetDaemon does not run yet, for people: [{what, change, restart}]."""
        result = self.deploy("pending", True, switches, kill_all)
        if result.error:
            return [{"what": "NetDaemon's folder", "change": f"cannot be read: {result.error}", "restart": False}]
        if not result.changed:
            return []
        out = []
        if any(c.startswith("runtime/") for c in result.changed):
            out.append({"what": "Companion update", "change": "new runtime", "restart": True})
        try:
            old = json.loads(self.model_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {"automations": [], "pools": []}
        pools, automations, _ = self._valid()
        new = generator.model(automations, pools, switches, kill_all)
        old_code = {k for a in old.get("automations", []) for k in _keys(a)}
        for kind, label in (("automations", None), ("pools", "pool")):
            before = {x["id"]: x for x in old.get(kind, [])}
            after = {x["id"]: x for x in new[kind]}
            for item_id in sorted(set(before) | set(after)):
                b, a = before.get(item_id), after.get(item_id)
                if b == a:
                    continue
                name = (a or b)["name"] + (f" ({label})" if label else "")
                change = "added" if b is None else "removed" if a is None else "changed"
                restart = a is not None and any(k not in old_code for k in _keys(a))
                out.append({"what": name, "change": change + (" (new C#)" if restart else ""), "restart": restart})
        if old.get("kill_all") != new.get("kill_all"):
            out.append({"what": "Kill switches", "change": "changed", "restart": False})
        if not out and self.needs_restart(result.changed):
            out.append({"what": "C# code", "change": "changed", "restart": True})
        if not out:
            out.append({"what": "NetDaemon's files", "change": "changed", "restart": self.needs_restart(result.changed)})
        return out

    # ------------------------------------------------------------ traces

    def read_traces(self, days: int = 2, automation: str = "", kind: str = "", text: str = "", limit: int = 500) -> list[dict]:
        out: list[dict] = []
        needle = text.lower()
        for path in sorted(self.traces.glob("*.jsonl"), reverse=True)[: max(1, min(14, days))]:
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if automation and r.get("automation") != automation:
                    continue
                if kind and r.get("kind") != kind:
                    continue
                if needle and needle not in json.dumps(r, ensure_ascii=False).lower():
                    continue
                out.append(r)
                if len(out) >= limit:
                    return out
        return out

    def clear_traces(self) -> None:
        for f in self.traces.glob("*.jsonl"):
            f.unlink()

    def read_status(self) -> dict:
        """What NetDaemon's automations are doing now (written by the runtime every few seconds)."""
        try:
            return json.loads((self.base / "status.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {"automations": []}

    def read_manifest(self) -> dict:
        try:
            return json.loads((self.base / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"automations": [], "conflicts": []}
