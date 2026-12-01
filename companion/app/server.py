"""Companion web UI: a small HTTP server for Home Assistant ingress (standard library only).

Serves the page and a JSON API over what the other parts write:
  /data/status.json                  sync status, written by run.sh
  <HA config>/companion/manifest.json automations, what they read/write, conflicts (tracing layer)
  <HA config>/companion/traces/*.jsonl decisions, actions, errors (tracing layer)
and talks to the Supervisor for NetDaemon's state, log and restart.
"""

import datetime
import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = pathlib.Path(os.environ.get("COMPANION_DATA", "/data"))
HA_CONFIG = pathlib.Path(os.environ.get("COMPANION_HA_CONFIG", "/homeassistant"))
TRACES = HA_CONFIG / "companion"
STATIC = pathlib.Path(__file__).parent / "static"
PORT = int(os.environ.get("COMPANION_PORT", "8099"))
SUPERVISOR = os.environ.get("COMPANION_SUPERVISOR", "http://supervisor")
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
# Ingress traffic always comes from the Supervisor; refuse anything else.
ALLOWED = set(os.environ.get("COMPANION_ALLOWED", "172.30.32.2,127.0.0.1").split(","))
MAX_RECORDS = 2000


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def supervisor(method, path, raw=False):
    """Call the Supervisor API; returns (ok, data-or-text)."""
    if not TOKEN:
        return False, "No Supervisor token (not running as an add-on)."
    req = urllib.request.Request(SUPERVISOR + path, method=method, headers={"Authorization": "Bearer " + TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            body = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, f"Supervisor answered {e.code} for {path}"
    except OSError as e:
        return False, f"Supervisor not reachable: {e}"
    if raw:
        return True, body
    try:
        return True, json.loads(body).get("data", {})
    except ValueError:
        return False, "Unexpected answer from the Supervisor"


def netdaemon_slug():
    return read_json(DATA / "status.json", {}).get("netdaemon") or ""


def traces(query):
    """Trace records, newest first, filtered by the query string."""
    days = max(1, min(14, int(query.get("days", ["2"])[0] or 2)))
    automation = query.get("automation", [""])[0]
    scope = query.get("scope", [""])[0]
    kind = query.get("kind", [""])[0]
    text = query.get("q", [""])[0].lower()
    limit = max(1, min(MAX_RECORDS, int(query.get("limit", ["500"])[0] or 500)))

    files = sorted((TRACES / "traces").glob("*.jsonl"), reverse=True)[:days]
    out = []
    for path in files:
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
            if scope and r.get("scope") != scope:
                continue
            if kind and r.get("kind") != kind:
                continue
            if text and text not in json.dumps(r, ensure_ascii=False).lower():
                continue
            out.append(r)
            if len(out) >= limit:
                return out
    return out


def netdaemon_info():
    slug = netdaemon_slug()
    if not slug:
        return {"found": False}
    ok, data = supervisor("GET", f"/addons/{slug}/info")
    if not ok:
        return {"found": True, "slug": slug, "error": data}
    return {
        "found": True,
        "slug": slug,
        "state": data.get("state"),
        "version": data.get("version"),
        "updateAvailable": data.get("update_available"),
        "options": {k: data.get("options", {}).get(k) for k in ("app_config_folder", "app_assembly")},
    }


def netdaemon_log():
    slug = netdaemon_slug()
    if not slug:
        return {"lines": [], "error": "NetDaemon add-on not found."}
    ok, text = supervisor("GET", f"/addons/{slug}/logs", raw=True)
    if not ok:
        return {"lines": [], "error": text}
    return {"lines": text.splitlines()[-400:]}


class Handler(BaseHTTPRequestHandler):
    server_version = "Companion"

    def log_message(self, fmt, *args):  # keep the add-on log for sync messages
        pass

    def _allowed(self):
        if "*" in ALLOWED or self.client_address[0] in ALLOWED:
            return True
        self.send_error(403)
        return False

    def _json(self, value, status=200):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _static(self, name, ctype):
        try:
            body = (STATIC / name).read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return
        url = urllib.parse.urlparse(self.path)
        path, query = url.path.rstrip("/") or "/", urllib.parse.parse_qs(url.query)
        if path == "/":
            self._static("index.html", "text/html; charset=utf-8")
        elif path == "/api/status":
            self._json({
                "sync": read_json(DATA / "status.json", {}),
                "updatePending": (DATA / "update-now").exists(),
                "now": datetime.datetime.now().astimezone().isoformat(),
            })
        elif path == "/api/netdaemon":
            self._json(netdaemon_info())
        elif path == "/api/netdaemon/log":
            self._json(netdaemon_log())
        elif path == "/api/manifest":
            self._json(read_json(TRACES / "manifest.json", {"automations": [], "conflicts": []}))
        elif path == "/api/traces":
            try:
                self._json(traces(query))
            except ValueError:
                self._json({"error": "bad query"}, 400)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._allowed():
            return
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        if path == "/api/update":
            (DATA / "update-now").touch()
            self._json({"ok": True, "message": "Update requested; it starts within 10 seconds."})
        elif path == "/api/netdaemon/restart":
            slug = netdaemon_slug()
            if not slug:
                self._json({"ok": False, "message": "NetDaemon add-on not found."}, 404)
                return
            ok, data = supervisor("POST", f"/addons/{slug}/restart")
            self._json({"ok": ok, "message": "NetDaemon is restarting." if ok else data}, 200 if ok else 502)
        else:
            self.send_error(404)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
