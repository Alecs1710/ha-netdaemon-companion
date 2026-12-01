"""Companion web UI and deployer (Python standard library + PyYAML).

What lives where (in Home Assistant's config folder, seen here as /homeassistant):
  companion/automations/<id>.yaml        your automations: the source, made in the editor, exported/imported
  companion/netdaemon/                   NetDaemon's app folder (app_config_folder = /config/companion/netdaemon)
    runtime/                             the C# runtime shipped with this add-on (copied on start)
    automations/<id>.cs                  generated from the YAML; never edited by hand
  companion/traces/*.jsonl, manifest.json  written by the runtime: what ran and why

On start and after every change it copies the runtime, regenerates the automations and restarts NetDaemon
(which compiles the folder) when something changed.
"""

import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yaml

import generator

HA_CONFIG = pathlib.Path(os.environ.get("COMPANION_HA_CONFIG", "/homeassistant"))
BASE = HA_CONFIG / "companion"
AUTOMATIONS = BASE / "automations"
ND_FOLDER = BASE / "netdaemon"
ND_RUNTIME = ND_FOLDER / "runtime"
ND_GENERATED = ND_FOLDER / "automations"
NETDAEMON_PATH = "/config/companion/netdaemon"  # the same folder as NetDaemon sees it
RUNTIME_SRC = pathlib.Path(os.environ.get("COMPANION_RUNTIME", "/runtime"))
STATIC = pathlib.Path(__file__).parent / "static"
PORT = int(os.environ.get("COMPANION_PORT", "8099"))
SUPERVISOR = os.environ.get("COMPANION_SUPERVISOR", "http://supervisor")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
VERSION = os.environ.get("COMPANION_VERSION", "dev")
RESTART = os.environ.get("COMPANION_RESTART_NETDAEMON", "true") == "true"
NETDAEMON_OVERRIDE = os.environ.get("COMPANION_NETDAEMON_ADDON", "")
# Ingress traffic always comes from the Supervisor; refuse anything else.
ALLOWED = set(os.environ.get("COMPANION_ALLOWED", "172.30.32.2,127.0.0.1").split(","))
OLD_CLONE = HA_CONFIG / "ha-netdaemon-companion"  # used by Companion 0.1/0.2

LOCK = threading.Lock()
STATE = {"deploy": {}, "problems": {}}
CACHE = {}


def log(message):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {message}", flush=True)


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- Supervisor and Home Assistant

def supervisor(method, path, body=None, raw=False):
    """Call the Supervisor (or, with /core/api/..., Home Assistant). Returns (ok, data-or-message)."""
    if not TOKEN:
        return False, "No Supervisor token (not running as an add-on)."
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(SUPERVISOR + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            text = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode()).get("message", "")
        except (ValueError, OSError):
            pass
        return False, f"{e.code} from {path}" + (f": {detail}" if detail else "")
    except OSError as e:
        return False, f"Supervisor not reachable: {e}"
    if raw:
        return True, text
    try:
        parsed = json.loads(text)
    except ValueError:
        return False, "Unexpected answer"
    return True, parsed.get("data", parsed) if isinstance(parsed, dict) and "data" in parsed else parsed


def netdaemon_slug():
    if NETDAEMON_OVERRIDE:
        return NETDAEMON_OVERRIDE
    if "slug" in CACHE:
        return CACHE["slug"]
    ok, data = supervisor("GET", "/addons")
    slug = ""
    if ok:
        for a in data.get("addons", []):
            if str(a.get("slug", "")).endswith("netdaemon6"):
                slug = a["slug"]
                break
        CACHE["slug"] = slug
    return slug


def netdaemon_info():
    slug = netdaemon_slug()
    if not slug:
        return {"found": False}
    ok, data = supervisor("GET", f"/addons/{slug}/info")
    if not ok:
        return {"found": True, "slug": slug, "error": data}
    options = data.get("options", {})
    folder, assembly = options.get("app_config_folder"), options.get("app_assembly")
    return {
        "found": True, "slug": slug, "state": data.get("state"), "version": data.get("version"),
        "updateAvailable": data.get("update_available"),
        "folder": folder, "assembly": assembly,
        "configured": folder == NETDAEMON_PATH and not assembly,
        "expectedFolder": NETDAEMON_PATH,
    }


def configure_netdaemon():
    """Point NetDaemon at Companion's folder (source mode) and restart it."""
    slug = netdaemon_slug()
    if not slug:
        return False, "NetDaemon add-on not found."
    ok, data = supervisor("GET", f"/addons/{slug}/info")
    if not ok:
        return False, data
    options = dict(data.get("options", {}))
    options.update({"app_config_folder": NETDAEMON_PATH, "app_assembly": ""})
    ok, msg = supervisor("POST", f"/addons/{slug}/options", {"options": options})
    if not ok:
        return False, f"Home Assistant did not allow Companion to change NetDaemon's settings ({msg}). Set app_config_folder to {NETDAEMON_PATH} on NetDaemon's Configuration tab."
    ok, msg = supervisor("POST", f"/addons/{slug}/restart")
    return ok, "NetDaemon now uses Companion's folder and is restarting." if ok else f"Settings saved, but the restart failed: {msg}"


def restart_netdaemon(reason):
    slug = netdaemon_slug()
    if not slug:
        return False, "NetDaemon add-on not found."
    info = netdaemon_info()
    if info.get("state") != "started":
        return False, "NetDaemon is stopped; it loads the changes when you start it."
    log(f"Restarting NetDaemon: {reason}")
    ok, msg = supervisor("POST", f"/addons/{slug}/restart")
    return ok, "NetDaemon is restarting to load the changes." if ok else msg


def ha_entities():
    cached = CACHE.get("entities")
    if cached and time.time() - cached[0] < 30:
        return cached[1]
    ok, data = supervisor("GET", "/core/api/states")
    if not ok or not isinstance(data, list):
        return []
    entities = sorted(({"id": s["entity_id"], "name": s.get("attributes", {}).get("friendly_name") or "",
                        "state": s.get("state")} for s in data), key=lambda e: e["id"])
    CACHE["entities"] = (time.time(), entities)
    return entities


def ha_services():
    cached = CACHE.get("services")
    if cached and time.time() - cached[0] < 300:
        return cached[1]
    ok, data = supervisor("GET", "/core/api/services")
    if not ok or not isinstance(data, list):
        return []
    services = []
    for domain in data:
        for name, info in (domain.get("services") or {}).items():
            fields = info.get("fields") or {}
            services.append({
                "id": f"{domain['domain']}.{name}", "name": info.get("name") or "",
                "description": info.get("description") or "",
                "fields": [{"name": k, "description": (v or {}).get("description", ""),
                            "example": (v or {}).get("example")} for k, v in fields.items() if isinstance(v, dict)],
            })
    services.sort(key=lambda s: s["id"])
    CACHE["services"] = (time.time(), services)
    return services


# ---------------------------------------------------------------- Automations (YAML source)

def automation_path(automation_id):
    if not generator.ID.match(automation_id or ""):
        raise ValueError("bad id")
    return AUTOMATIONS / f"{automation_id}.yaml"


def load_automation(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("not an automation")
    data.setdefault("id", path.stem)
    return generator.normalize(data)


def list_automations():
    out = []
    for path in sorted(AUTOMATIONS.glob("*.yaml")):
        try:
            d = load_automation(path)
        except (OSError, ValueError, yaml.YAMLError) as e:
            out.append({"id": path.stem, "name": path.stem, "broken": f"Cannot read {path.name}: {e}"})
            continue
        out.append({
            "id": d["id"], "name": d["name"], "enabled": d["enabled"], "dryRun": d["dry_run"],
            "triggers": len(d["triggers"]), "conditions": len(d["conditions"]), "actions": len(d["actions"]),
            "problems": STATE["problems"].get(d["id"], []),
        })
    return out


def dump_yaml(d):
    return yaml.safe_dump(d, sort_keys=False, allow_unicode=True, default_flow_style=False)


def save_automation(defn, original_id=None):
    d = generator.normalize(defn)
    problems = generator.validate(d)
    if problems:
        return False, problems, d
    AUTOMATIONS.mkdir(parents=True, exist_ok=True)
    automation_path(d["id"]).write_text(dump_yaml(d), encoding="utf-8")
    if original_id and original_id != d["id"]:
        try:
            automation_path(original_id).unlink(missing_ok=True)
        except ValueError:
            pass
    return True, [], d


def unique_id(automation_id):
    candidate, n = automation_id, 2
    while automation_path(candidate).exists():
        candidate = f"{automation_id[:56]}_{n}"
        n += 1
    return candidate


# ---------------------------------------------------------------- Deploy into NetDaemon's folder

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_runtime():
    """Copy the runtime shipped with the add-on into NetDaemon's folder; returns the changed files."""
    changed = []
    wanted = {p.relative_to(RUNTIME_SRC) for p in RUNTIME_SRC.rglob("*.cs")}
    for rel in sorted(wanted):
        src, dst = RUNTIME_SRC / rel, ND_RUNTIME / rel
        if not dst.exists() or sha(dst) != sha(src):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            changed.append(f"runtime/{rel}")
    if ND_RUNTIME.exists():
        for dst in ND_RUNTIME.rglob("*"):
            if dst.is_file() and dst.relative_to(ND_RUNTIME) not in wanted:
                dst.unlink()
                changed.append(f"runtime/{dst.relative_to(ND_RUNTIME)} (removed)")
    return changed


def generate_all():
    """Regenerate every enabled, valid automation; returns the changed files."""
    changed, problems, wanted = [], {}, set()
    ND_GENERATED.mkdir(parents=True, exist_ok=True)
    for path in sorted(AUTOMATIONS.glob("*.yaml")):
        try:
            d = load_automation(path)
        except (OSError, ValueError, yaml.YAMLError) as e:
            problems[path.stem] = [f"Cannot read {path.name}: {e}"]
            continue
        errs = generator.validate(d)
        if errs:
            problems[d["id"]] = errs
            continue
        if not d["enabled"]:
            continue
        target = ND_GENERATED / f"{d['id']}.cs"
        wanted.add(target.name)
        source = generator.generate(d, source_name=f"companion/automations/{path.name}")
        if not target.exists() or target.read_text(encoding="utf-8") != source:
            target.write_text(source, encoding="utf-8")
            changed.append(f"automations/{target.name}")
    for target in ND_GENERATED.glob("*"):
        if target.name not in wanted:
            target.unlink()
            changed.append(f"automations/{target.name} (removed)")
    STATE["problems"] = problems
    return changed


def remove_old_clone():
    """Companion 0.1/0.2 kept a git clone in /config/ha-netdaemon-companion; it is no longer used."""
    git_config = OLD_CLONE / ".git" / "config"
    try:
        if git_config.exists() and "ha-netdaemon-companion" in git_config.read_text(encoding="utf-8"):
            shutil.rmtree(OLD_CLONE)
            log(f"Removed the old download folder {OLD_CLONE} (not used any more).")
    except OSError as e:
        log(f"Could not remove {OLD_CLONE}: {e}")


def deploy(reason, restart=True):
    with LOCK:
        try:
            changed = sync_runtime() + generate_all()
        except OSError as e:
            STATE["deploy"] = {"time": now_iso(), "reason": reason, "error": str(e)}
            log(f"Deploy failed: {e}")
            return STATE["deploy"]
        result = {"time": now_iso(), "reason": reason, "changed": changed, "restart": None}
        if changed:
            log(f"{reason}: {len(changed)} file(s) changed in {NETDAEMON_PATH}")
            if restart and RESTART:
                ok, msg = restart_netdaemon(reason)
                result["restart"] = {"ok": ok, "message": msg}
        STATE["deploy"] = result
        return result


def now_iso():
    return datetime.datetime.now().astimezone().isoformat()


# ---------------------------------------------------------------- Traces

def traces(query):
    days = max(1, min(14, int(query.get("days", ["2"])[0] or 2)))
    automation = query.get("automation", [""])[0]
    kind = query.get("kind", [""])[0]
    text = query.get("q", [""])[0].lower()
    limit = max(1, min(2000, int(query.get("limit", ["500"])[0] or 500)))
    out = []
    for path in sorted((BASE / "traces").glob("*.jsonl"), reverse=True)[:days]:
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
            if text and text not in json.dumps(r, ensure_ascii=False).lower():
                continue
            out.append(r)
            if len(out) >= limit:
                return out
    return out


def netdaemon_log():
    slug = netdaemon_slug()
    if not slug:
        return {"lines": [], "error": "NetDaemon add-on not found."}
    ok, text = supervisor("GET", f"/addons/{slug}/logs", raw=True)
    if not ok:
        return {"lines": [], "error": text}
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", l) for l in text.splitlines()[-600:]]
    # NetDaemon logs "Failed to compile applications" with the C# errors when an automation does not compile.
    compile_error = None
    for i in range(len(lines) - 1, -1, -1):
        if "Failed to compile applications" in lines[i]:
            compile_error = "\n".join(lines[i:i + 15])
            break
        if "Successfully connected" in lines[i] or "Application" in lines[i] and "started" in lines[i]:
            break
    return {"lines": lines[-400:], "compileError": compile_error}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "Companion"

    def log_message(self, fmt, *args):
        pass

    def _allowed(self):
        if "*" in ALLOWED or self.client_address[0] in ALLOWED:
            return True
        self.send_error(403)
        return False

    def _send(self, body, ctype, status=200, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value, status=200):
        self._send(json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(min(length, 2_000_000)).decode("utf-8") if length else ""

    def _route(self):
        url = urllib.parse.urlparse(self.path)
        return (url.path.rstrip("/") or "/"), urllib.parse.parse_qs(url.query)

    def do_GET(self):
        if not self._allowed():
            return
        path, query = self._route()
        m = re.fullmatch(r"/api/automations/([a-z0-9_]+)(/export)?", path)
        if path == "/":
            try:
                self._send((STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            except OSError:
                self.send_error(404)
        elif path == "/api/status":
            self._json({"version": VERSION, "deploy": STATE["deploy"], "netdaemonFolder": NETDAEMON_PATH,
                        "automations": len(list(AUTOMATIONS.glob("*.yaml"))), "now": now_iso()})
        elif path == "/api/netdaemon":
            self._json(netdaemon_info())
        elif path == "/api/netdaemon/log":
            self._json(netdaemon_log())
        elif path == "/api/manifest":
            self._json(read_json(BASE / "manifest.json", {"automations": [], "conflicts": []}))
        elif path == "/api/traces":
            try:
                self._json(traces(query))
            except ValueError:
                self._json({"error": "bad query"}, 400)
        elif path == "/api/entities":
            self._json(ha_entities())
        elif path == "/api/services":
            self._json(ha_services())
        elif path == "/api/automations":
            self._json(list_automations())
        elif m:
            try:
                p = automation_path(m.group(1))
                d = load_automation(p)
            except (OSError, ValueError, yaml.YAMLError):
                self._json({"error": "Automation not found."}, 404)
                return
            if m.group(2):
                self._send(dump_yaml(d).encode("utf-8"), "text/yaml; charset=utf-8",
                           headers={"Content-Disposition": f'attachment; filename="{d["id"]}.yaml"'})
            else:
                self._json({"automation": d, "yaml": dump_yaml(d), "problems": STATE["problems"].get(d["id"], [])})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._allowed():
            return
        path, _ = self._route()
        try:
            body = self._body()
        except (OSError, UnicodeDecodeError):
            self._json({"ok": False, "message": "Could not read the request."}, 400)
            return

        if path == "/api/automations":
            try:
                payload = json.loads(body or "{}")
            except ValueError:
                self._json({"ok": False, "problems": ["Invalid request."]}, 400)
                return
            defn, original = payload.get("automation") or {}, payload.get("originalId")
            d = generator.normalize(defn)
            if not original or original != d["id"]:
                if generator.ID.match(d["id"]) and automation_path(d["id"]).exists():
                    self._json({"ok": False, "problems": [f"An automation with id '{d['id']}' already exists. Choose another name or id."]})
                    return
            ok, problems, d = save_automation(defn, original)
            if not ok:
                self._json({"ok": False, "problems": problems})
                return
            result = deploy(f"Saved '{d['name']}'", restart=bool(payload.get("deploy", True)))
            self._json({"ok": True, "automation": d, "deploy": result})
        elif path == "/api/preview":
            try:
                defn = json.loads(body or "{}").get("automation") or {}
            except ValueError:
                defn = {}
            problems = generator.validate(defn)
            self._json({"problems": problems, "csharp": "" if problems else generator.generate(defn),
                        "yaml": dump_yaml(generator.normalize(defn))})
        elif path == "/api/import":
            try:
                data = yaml.safe_load(body)
            except yaml.YAMLError as e:
                self._json({"ok": False, "problems": [f"Not valid YAML: {e}"]})
                return
            items = data if isinstance(data, list) else [data]
            imported, problems = [], []
            for item in items:
                if not isinstance(item, dict):
                    problems.append("The file does not contain an automation.")
                    continue
                d = generator.normalize(item)
                errs = generator.validate(d)
                if errs:
                    problems.extend(f"{d['name'] or 'Automation'}: {e}" for e in errs)
                    continue
                d["id"] = unique_id(d["id"])
                save_automation(d)
                imported.append(d["name"])
            result = deploy(f"Imported {len(imported)} automation(s)") if imported else None
            self._json({"ok": bool(imported) and not problems, "imported": imported, "problems": problems, "deploy": result})
        elif path == "/api/deploy":
            self._json(deploy("Deploy requested from the web UI"))
        elif path == "/api/netdaemon/restart":
            ok, msg = restart_netdaemon("restart requested from the web UI")
            self._json({"ok": ok, "message": msg})
        elif path == "/api/netdaemon/configure":
            ok, msg = configure_netdaemon()
            self._json({"ok": ok, "message": msg})
        elif path == "/api/traces/clear":
            for f in (BASE / "traces").glob("*.jsonl"):
                f.unlink()
            self._json({"ok": True})
        else:
            self.send_error(404)

    def do_DELETE(self):
        if not self._allowed():
            return
        path, _ = self._route()
        m = re.fullmatch(r"/api/automations/([a-z0-9_]+)", path)
        if not m:
            self.send_error(404)
            return
        p = automation_path(m.group(1))
        if not p.exists():
            self._json({"ok": False, "message": "Automation not found."}, 404)
            return
        p.unlink()
        self._json({"ok": True, "deploy": deploy(f"Deleted '{m.group(1)}'")})


def main():
    for folder in (AUTOMATIONS, ND_RUNTIME, ND_GENERATED, BASE / "traces"):
        folder.mkdir(parents=True, exist_ok=True)
    remove_old_clone()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=lambda: deploy(f"Companion {VERSION} started"), daemon=True).start()
    log(f"Web UI listening on port {PORT}; NetDaemon folder {NETDAEMON_PATH}")
    server.serve_forever()


if __name__ == "__main__":
    main()
