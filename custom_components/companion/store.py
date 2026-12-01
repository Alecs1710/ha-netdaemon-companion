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


class Store:
    """Automations, pools, traces and deploys under one base folder (normally /config/companion)."""

    def __init__(self, base: pathlib.Path, runtime_source: pathlib.Path = RUNTIME_SOURCE) -> None:
        self.base = base
        self.automations = base / "automations"
        self.pools = base / "pools"
        self.netdaemon = base / "netdaemon"
        self.runtime = self.netdaemon / "runtime"
        self.generated = self.netdaemon / "automations"
        self.traces = base / "traces"
        self.runtime_source = runtime_source
        self.problems: dict[str, list[str]] = {}

    def ensure_folders(self) -> None:
        for folder in (self.automations, self.pools, self.runtime, self.generated, self.traces):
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

    def list_pools(self) -> list[dict]:
        out = []
        for path in sorted(self.pools.glob("*.yaml")):
            try:
                out.append(generator.normalize_pool(self._read(path)))
            except (OSError, ValueError, yaml.YAMLError) as e:
                out.append({"id": path.stem, "name": path.stem, "broken": f"Cannot read {path.name}: {e}"})
        return out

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

    def get(self, kind: str, item_id: str) -> dict:
        folder = self.automations if kind == "automation" else self.pools
        data = self._read(self._path(folder, item_id))
        return generator.normalize(data) if kind == "automation" else generator.normalize_pool(data)

    def exists(self, kind: str, item_id: str) -> bool:
        folder = self.automations if kind == "automation" else self.pools
        try:
            return self._path(folder, item_id).exists()
        except ValueError:
            return False

    def save(self, kind: str, defn: dict, original_id: str | None = None) -> tuple[list[str], dict]:
        """Validate and save. Returns (problems, saved definition)."""
        if kind == "automation":
            d = generator.normalize(defn)
            problems = generator.validate(d, self.pool_ids())
            folder = self.automations
        else:
            d = generator.normalize_pool(defn)
            problems = generator.validate_pool(d, self.pool_ids() | {d["id"]})
            folder = self.pools
        if not problems and (original_id != d["id"]) and self.exists(kind, d["id"]):
            problems = [f"Something with the id '{d['id']}' already exists. Choose another name or id."]
        if problems:
            return problems, d
        folder.mkdir(parents=True, exist_ok=True)
        self._path(folder, d["id"]).write_text(self.dump(d), encoding="utf-8")
        if original_id and original_id != d["id"]:
            self._path(folder, original_id).unlink(missing_ok=True)
        return [], d

    def delete(self, kind: str, item_id: str) -> list[str]:
        """Delete; refuses a pool that automations or other pools still use."""
        if kind == "pool":
            users = self.pool_users(item_id)
            if users:
                return [f"'{item_id}' is used by: {', '.join(users)}. Remove it there first."]
        folder = self.automations if kind == "automation" else self.pools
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
            steps = d["triggers"] + d["conditions"] + d["actions"]
            if any(pool_id in (s.get("target") or {}).get("pool_id", []) for s in steps):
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
        pools = [i for i in items if isinstance(i, dict) and ("include" in i or "target" in i) and "triggers" not in i]
        automations = [i for i in items if isinstance(i, dict) and i not in pools]
        imported, problems = [], []
        if any(not isinstance(i, dict) for i in items if i is not None):
            problems.append("Part of the file is not an automation or pool.")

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
            for step in d["triggers"] + d["conditions"] + d["actions"]:
                if isinstance(step.get("target"), dict):
                    step["target"] = self._rename_pools(step["target"], renamed)
            d["id"] = self._free_id("automation", d["id"]) if self.exists("automation", d["id"]) else d["id"]
            errs, saved = self.save("automation", d)
            problems.extend(f"{d['name'] or 'automation'}: {e}" for e in errs)
            if not errs:
                imported.append(f"automation {saved['name']}")
        return imported, problems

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
        if kind == "automation" and with_pools:
            for pool_id in self._pools_used(d):
                try:
                    docs.insert(0, self.get("pool", pool_id))
                except (OSError, ValueError, yaml.YAMLError):
                    pass
        return "\n---\n".join(self.dump(x) for x in docs)

    def _pools_used(self, d: dict, seen: set | None = None) -> list[str]:
        seen = seen if seen is not None else set()
        if "triggers" in d:
            refs = [p for s in d.get("triggers", []) + d.get("conditions", []) + d.get("actions", []) for p in (s.get("target") or {}).get("pool_id", [])]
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

    def generate_all(self, dry_run: bool = False) -> tuple[list[str], dict[str, list[str]]]:
        changed: list[str] = []
        problems: dict[str, list[str]] = {}
        wanted: set[str] = set()
        if not dry_run:
            self.generated.mkdir(parents=True, exist_ok=True)

        pools = []
        for p in self.list_pools():
            if "broken" in p:
                problems[f"pool:{p['id']}"] = [p["broken"]]
            else:
                pools.append(p)
        pool_ids = {p["id"] for p in pools}
        valid_pools = []
        for p in pools:
            errs = generator.validate_pool(p, pool_ids)
            if errs:
                problems[f"pool:{p['id']}"] = errs
            else:
                valid_pools.append(p)
        self._write_if_changed(self.generated / "Pools.cs", generator.generate_pools(valid_pools), changed, "automations/Pools.cs", dry_run)
        wanted.add("Pools.cs")
        valid_ids = {p["id"] for p in valid_pools}

        for path in sorted(self.automations.glob("*.yaml")):
            try:
                d = generator.normalize(self._read(path))
            except (OSError, ValueError, yaml.YAMLError) as e:
                problems[path.stem] = [f"Cannot read {path.name}: {e}"]
                continue
            errs = generator.validate(d, valid_ids)
            if errs:
                problems[d["id"]] = errs
                continue
            if not d["enabled"]:
                continue
            name = f"{d['id']}.cs"
            wanted.add(name)
            self._write_if_changed(self.generated / name, generator.generate(d, f"companion/automations/{path.name}"), changed, f"automations/{name}", dry_run)
        for target in self.generated.glob("*"):
            if target.name not in wanted:
                changed.append(f"automations/{target.name} (removed)")
                if not dry_run:
                    target.unlink()
        self.problems = problems
        return changed, problems

    def deploy(self, reason: str, dry_run: bool = False) -> DeployResult:
        """Bring NetDaemon's folder in line with the YAML. dry_run: only report what would change."""
        now = datetime.datetime.now().astimezone().isoformat()
        try:
            if not dry_run:
                self.ensure_folders()
            changed = self.sync_runtime(dry_run)
            more, problems = self.generate_all(dry_run)
            return DeployResult(now, reason, changed + more, problems)
        except OSError as e:
            return DeployResult(now, reason, error=str(e))

    def pending(self) -> list[dict]:
        """Saved changes NetDaemon does not run yet, for people: [{what, change}], e.g.
        {"what": "Lights off at night", "change": "changed"}."""
        result = self.deploy("pending", dry_run=True)
        if result.error:
            return [{"what": "NetDaemon's folder", "change": f"cannot be read: {result.error}"}]
        names = {}
        for path in self.automations.glob("*.yaml"):
            try:
                names[path.stem] = str(self._read(path).get("name") or path.stem)
            except (OSError, ValueError, yaml.YAMLError):
                names[path.stem] = path.stem
        out, runtime = [], False
        for label in result.changed:
            change = "removed" if label.endswith("(removed)") else "added" if label.endswith("(added)") else "changed"
            if label.startswith("runtime/"):
                runtime = True
                continue
            file = label.split("/", 1)[1].split(" ")[0]
            if file == "Pools.cs":
                out.append({"what": "Pools", "change": "changed"})
                continue
            item_id = file.removesuffix(".cs")
            if change == "removed" and item_id in names:
                change = "turned off"
            elif change == "added" and item_id in names:
                change = "added or turned on"
            out.append({"what": names.get(item_id, item_id), "change": change})
        if runtime:
            out.insert(0, {"what": "Companion update", "change": "new runtime"})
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

    def read_manifest(self) -> dict:
        try:
            return json.loads((self.base / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"automations": [], "conflicts": []}
