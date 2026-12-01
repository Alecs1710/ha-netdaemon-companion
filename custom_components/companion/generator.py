"""Turns automations and pools made in Companion into NetDaemon C# (no Home Assistant imports here).

A *target* is what something applies to, in Home Assistant's target format plus pools:

    {entity_id: [...], device_id: [...], area_id: [...], floor_id: [...], label_id: [...], pool_id: [...]}

Automation (stored as YAML in /config/companion/automations/<id>.yaml):

    id: porch_light                  # lowercase letters, digits, _ ; from the name when missing
    name: Porch light
    enabled: true
    dry_run: false
    triggers:
      - {type: state, target: {...}, from: "off", to: "on", for: 0}
      - {type: number, target: {...}, above: null, below: 3, for: 300}
      - {type: time, at: "07:30"}
      - {type: interval, every: 600}
      - {type: startup}
    conditions:
      - {type: state, target: {...}, match: any, states: ["on"]}     # match: any | all
      - {type: not_state, target: {...}, match: all, states: ["home"]}
      - {type: number, target: {...}, match: any, above: null, below: 10}
      - {type: time, after: "22:00", before: "07:00"}
      - {type: code, label: "Weekend", code: "DateTime.Now.DayOfWeek >= DayOfWeek.Saturday"}
    actions:
      - {type: service, service: light.turn_on, target: {...}, data: {brightness_pct: 40}}
      - {type: delay, seconds: 30}
      - {type: code, label: "Log it", code: "run.Trace.Note(null, \\"hello\\");"}

Pool (stored in /config/companion/pools/<id>.yaml): a named, reusable set of entities. It is everything its
"include" rows cover minus everything its "exclude" rows cover. Each row is a target (which can name other
pools), optionally only some domains.

    id: downstairs_lights
    name: Downstairs lights
    include:
      - {target: {floor_id: [ground]}, only: [light]}
      - {target: {entity_id: [light.porch], pool_id: [garden]}}
    exclude:
      - {target: {entity_id: [light.garage]}}

An older pool with a single "target" and "domains" is read as one include row.

Durations ("for", "every", "seconds") are in seconds. A legacy "entity: x" or "targets: [x]" is accepted.
"""

import math
import re

ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SERVICE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
ID = re.compile(r"^[a-z0-9_]{1,60}$")
DOMAIN = re.compile(r"^[a-z0-9_]+$")
TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$")
TARGET_KEYS = ("entity_id", "device_id", "area_id", "floor_id", "label_id", "pool_id")
CS_TARGET_ARGS = {"entity_id": "entities", "device_id": "devices", "area_id": "areas",
                  "floor_id": "floors", "label_id": "labels", "pool_id": "pools"}

TRIGGERS = ("state", "number", "time", "interval", "startup")
CONDITIONS = ("state", "not_state", "number", "time", "code")
ACTIONS = ("service", "delay", "code")


# ---------------------------------------------------------------- C# literals

def slug(name):
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return s[:60] or "automation"


def cs_string(value):
    """A C# string literal for any text."""
    out = ['"']
    for ch in str(value):
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0 or ch in "  ":
            out.append("\\u%04x" % ord(ch))
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def cs_number(value):
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("not a finite number")
    return repr(v) if v != int(v) or abs(v) >= 1e15 else str(int(v)) + ".0"


def cs_nullable_number(value):
    return "null" if value is None or value == "" else cs_number(value)


def cs_value(value):
    """A C# expression for a service data value (text, number, true/false, list, nested object)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return cs_number(value)
    if isinstance(value, (list, tuple)):
        return "new object?[] { " + ", ".join(cs_value(v) for v in value) + " }"
    if isinstance(value, dict):
        return cs_dictionary(value)
    return cs_string(value)


def cs_dictionary(data):
    items = ", ".join(f"[{cs_string(k)}] = {cs_value(v)}" for k, v in data.items())
    return "new Dictionary<string, object?> { " + items + " }"


def cs_string_array(values):
    return "new string[] { " + ", ".join(cs_string(v) for v in values) + " }"


def cs_target(target, domains=None):
    t = normalize_target(target)
    args = [f"{CS_TARGET_ARGS[k]}: {cs_string_array(t[k])}" for k in TARGET_KEYS if t[k]]
    if domains:
        args.append(f"domains: {cs_string_array(domains)}")
    return "Target.Of(" + ", ".join(args) + ")"


# ---------------------------------------------------------------- normalizing

def as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v is not None and str(v) != ""]
    return [str(value)]


def normalize_target(target):
    t = target if isinstance(target, dict) else {}
    return {k: list(dict.fromkeys(as_list(t.get(k)))) for k in TARGET_KEYS}


def target_is_empty(target):
    return not any(normalize_target(target).values())


def describe_target(target):
    """Entity ids plus area:/device:/floor:/label:/pool: references, for the map."""
    t = normalize_target(target)
    out = list(t["entity_id"])
    for key, prefix in (("area_id", "area"), ("device_id", "device"), ("floor_id", "floor"), ("label_id", "label"), ("pool_id", "pool")):
        out.extend(f"{prefix}:{v}" for v in t[key])
    return out


def _step_target(step):
    """Target of a step, accepting the older entity / targets fields."""
    if isinstance(step.get("target"), dict):
        t = normalize_target(step["target"])
    else:
        t = normalize_target({})
    for legacy in as_list(step.get("entity")) + as_list(step.get("targets")):
        if legacy not in t["entity_id"]:
            t["entity_id"].append(legacy)
    return t


def seconds(value):
    if value is None or value == "":
        return None
    if isinstance(value, dict):  # Home Assistant's duration selector
        v = float(value.get("days", 0)) * 86400 + float(value.get("hours", 0)) * 3600 + \
            float(value.get("minutes", 0)) * 60 + float(value.get("seconds", 0))
    else:
        v = float(value)
    if not math.isfinite(v) or v < 0:
        raise ValueError
    return v


# Action types that hold their own steps: repeat (actions, plus conditions for while/until) and
# if (conditions, actions, else).
NESTED = {"repeat": ("conditions", "actions"), "if": ("conditions", "actions", "else")}


def _normalize_steps(items, key):
    steps = []
    for x in items or []:
        if not isinstance(x, dict):
            continue
        step = dict(x)
        if key != "actions" or step.get("type") == "service":
            if step.get("type") in ("state", "not_state", "number", "service"):
                step["target"] = {k: v for k, v in _step_target(step).items() if v}
                step.pop("entity", None)
                step.pop("targets", None)
        if key == "conditions" and step.get("type") in ("state", "not_state", "number"):
            step["match"] = "all" if step.get("match") == "all" else "any"
        if step.get("type") == "service" and "action" in step and not step.get("service"):
            step["service"] = step.pop("action")
        if key == "actions" and step.get("type") in NESTED:
            for inner in NESTED[step["type"]]:
                step[inner] = _normalize_steps(step.get(inner), "conditions" if inner == "conditions" else "actions")
        steps.append(step)
    return steps


def normalize(defn):
    """Fill defaults and move legacy fields into targets; returns a new dict."""
    d = dict(defn or {})
    d["name"] = str(d.get("name") or "").strip()
    d["id"] = str(d.get("id") or slug(d["name"]))
    d["enabled"] = bool(d.get("enabled", True))
    d["dry_run"] = bool(d.get("dry_run", False))
    d["mode"] = d.get("mode") if d.get("mode") in MODES else "single"
    for key in ("triggers", "conditions", "actions"):
        d[key] = _normalize_steps(d.get(key), key)
    return d


MODES = ("single", "restart", "queued", "parallel")


def walk_steps(d):
    """Every trigger, condition and action of a (normalized) automation, including nested ones."""
    def walk(steps):
        for s in steps:
            yield s
            for inner in NESTED.get(s.get("type"), ()) if "type" in s else ():
                if isinstance(s.get(inner), list):
                    yield from walk(s[inner])
    yield from walk(d.get("triggers", []))
    yield from walk(d.get("conditions", []))
    yield from walk(d.get("actions", []))


def _pool_rows(value):
    rows = []
    for r in value if isinstance(value, list) else [value] if isinstance(value, dict) else []:
        if not isinstance(r, dict):
            continue
        row = {"target": {k: v for k, v in normalize_target(r.get("target")).items() if v}}
        only = list(dict.fromkeys(as_list(r.get("only"))))
        if only:
            row["only"] = only
        rows.append(row)
    return rows


def normalize_pool(defn):
    d = dict(defn or {})
    d["name"] = str(d.get("name") or "").strip()
    d["id"] = str(d.get("id") or slug(d["name"]))
    if "include" not in d and ("target" in d or "domains" in d):  # older pools: one target, optional domains
        d["include"] = [{"target": d.get("target"), "only": d.get("domains")}]
    d.pop("target", None)
    d.pop("domains", None)
    d.pop("member_of", None)  # stored in the parent pools, not here
    d["include"] = _pool_rows(d.get("include"))
    d["exclude"] = _pool_rows(d.get("exclude"))
    return d


def pool_references(pool):
    """Ids of the pools a (normalized) pool includes or excludes."""
    refs = []
    for row in pool.get("include", []) + pool.get("exclude", []):
        refs.extend(p for p in row["target"].get("pool_id", []) if p not in refs)
    return refs


def rename_pool_references(pool, renamed):
    """A copy of a (normalized) pool with pool ids renamed."""
    d = dict(pool)
    for key in ("include", "exclude"):
        d[key] = [{**row, "target": {**row["target"], "pool_id": [renamed.get(p, p) for p in row["target"]["pool_id"]]}}
                  if row["target"].get("pool_id") else row for row in d[key]]
    return d


# ---------------------------------------------------------------- validation

def _validate_target(where, target, errors, pools):
    t = normalize_target(target)
    if not any(t.values()):
        errors.append(f"{where}: choose what it applies to (entities, areas, devices, labels or pools).")
        return
    for e in t["entity_id"]:
        if not ENTITY.match(e):
            errors.append(f"{where}: '{e}' is not an entity id (like light.porch).")
    if pools is not None:
        for p in t["pool_id"]:
            if p not in pools:
                errors.append(f"{where}: there is no pool '{p}'.")


def validate(defn, pools=None):
    """Problems in plain language; empty when the automation can be generated.
    pools: the existing pool ids, to check references (None skips that check)."""
    d = normalize(defn)
    errors = []
    if not d["name"]:
        errors.append("Give the automation a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    if not d["triggers"]:
        errors.append("Add at least one trigger under When.")
    if not d["actions"]:
        errors.append("Add at least one action under Then.")

    def number_range(where, item):
        try:
            above = None if item.get("above") in (None, "") else float(item["above"])
            below = None if item.get("below") in (None, "") else float(item["below"])
        except (TypeError, ValueError):
            errors.append(f"{where}: above/below must be numbers.")
            return
        if above is None and below is None:
            errors.append(f"{where}: set above, below or both.")
        elif above is not None and below is not None and above >= below:
            errors.append(f"{where}: 'above' must be smaller than 'below'.")

    def duration(where, value, required=False):
        if value in (None, "") and not required:
            return
        try:
            s = seconds(value)
            if s is None or (required and s <= 0):
                raise ValueError
        except (TypeError, ValueError):
            errors.append(f"{where}: enter a duration{' longer than zero' if required else ''}.")

    for i, t in enumerate(d["triggers"], 1):
        where = f"Trigger {i}"
        kind = t.get("type")
        if kind not in TRIGGERS:
            errors.append(f"{where}: unknown type '{kind}'.")
        elif kind in ("state", "number"):
            _validate_target(where, t.get("target"), errors, pools)
            if kind == "number":
                number_range(where, t)
            duration(where, t.get("for"))
        elif kind == "time":
            if not TIME.match(str(t.get("at") or "")):
                errors.append(f"{where}: enter a time like 07:30.")
        elif kind == "interval":
            duration(where, t.get("every"), required=True)

    for i, c in enumerate(d["conditions"], 1):
        where = f"Condition {i}"
        kind = c.get("type")
        if kind not in CONDITIONS:
            errors.append(f"{where}: unknown type '{kind}'.")
        elif kind in ("state", "not_state", "number"):
            _validate_target(where, c.get("target"), errors, pools)
            if kind == "number":
                number_range(where, c)
            elif not as_list(c.get("states")):
                errors.append(f"{where}: enter at least one state.")
        elif kind == "time":
            if not TIME.match(str(c.get("after") or "")) or not TIME.match(str(c.get("before") or "")):
                errors.append(f"{where}: enter times like 22:00 and 07:00.")
        elif kind == "code":
            if not str(c.get("code") or "").strip():
                errors.append(f"{where}: enter a C# expression.")

    for i, a in enumerate(d["actions"], 1):
        where = f"Action {i}"
        kind = a.get("type")
        if kind not in ACTIONS:
            errors.append(f"{where}: unknown type '{kind}'.")
        elif kind == "service":
            if not SERVICE.match(str(a.get("service") or "")):
                errors.append(f"{where}: choose an action (like light.turn_on).")
            if not target_is_empty(a.get("target")):
                _validate_target(where, a.get("target"), errors, pools)
            if a.get("data") not in (None, "") and not isinstance(a.get("data"), dict):
                errors.append(f"{where}: data must be a list of name: value pairs.")
        elif kind == "delay":
            duration(where, a.get("seconds"), required=True)
        elif kind == "code":
            if not str(a.get("code") or "").strip():
                errors.append(f"{where}: enter C# statements.")
    return errors


def validate_pool(defn, pools=None):
    d = normalize_pool(defn)
    errors = []
    if not d["name"]:
        errors.append("Give the pool a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    if not d["include"]:
        errors.append("Add what the pool contains.")
    for key, label in (("include", "Contains"), ("exclude", "Leave out")):
        for i, row in enumerate(d[key], 1):
            where = f"{label} {i}"
            _validate_target(where, row["target"], errors, pools)
            if d["id"] in row["target"].get("pool_id", []):
                errors.append(f"{where}: a pool cannot contain itself.")
            for dom in row.get("only", []):
                if not DOMAIN.match(dom):
                    errors.append(f"{where}: '{dom}' is not a domain (like light).")
    return errors


# ---------------------------------------------------------------- generation

def class_name(automation_id):
    return "Automation_" + re.sub(r"[^A-Za-z0-9_]", "_", automation_id)


def _time(value):
    h, m = TIME.match(str(value)).groups()[:2]
    return int(h), int(m)


def _timespan(secs):
    return f"TimeSpan.FromSeconds({cs_number(secs)})"


def _indent(code, spaces):
    pad = " " * spaces
    return "\n".join(pad + line if line.strip() else "" for line in str(code).replace("\r\n", "\n").split("\n"))


def generate(defn, source_name=None):
    """C# source for one automation. Call validate() first."""
    d = normalize(defn)
    cls = class_name(d["id"])
    reads, writes = [], []

    triggers = []
    for t in d["triggers"]:
        kind = t["type"]
        if kind == "state":
            reads.extend(describe_target(t["target"]))
            args = [cs_target(t["target"])]
            if t.get("from") not in (None, ""):
                args.append(f"from: {cs_string(t['from'])}")
            if t.get("to") not in (None, ""):
                args.append(f"to: {cs_string(t['to'])}")
            if seconds(t.get("for")):
                args.append(f"forTime: {_timespan(seconds(t['for']))}")
            triggers.append(f"WhenState({', '.join(args)});")
        elif kind == "number":
            reads.extend(describe_target(t["target"]))
            args = [cs_target(t["target"]), f"above: {cs_nullable_number(t.get('above'))}", f"below: {cs_nullable_number(t.get('below'))}"]
            if seconds(t.get("for")):
                args.append(f"forTime: {_timespan(seconds(t['for']))}")
            triggers.append(f"WhenNumber({', '.join(args)});")
        elif kind == "time":
            h, m = _time(t["at"])
            triggers.append(f"AtTime({h}, {m});")
        elif kind == "interval":
            triggers.append(f"Every({_timespan(seconds(t['every']))});")
        elif kind == "startup":
            triggers.append("AtStartup();")

    conditions = []
    for i, c in enumerate(d["conditions"], 1):
        kind = c["type"]
        if kind in ("state", "not_state"):
            reads.extend(describe_target(c["target"]))
            states = ", ".join(cs_string(s) for s in as_list(c["states"]))
            method = "StateIs" if kind == "state" else "StateIsNot"
            conditions.append(f"run.{method}({cs_target(c['target'])}, all: {'true' if c['match'] == 'all' else 'false'}, {states})")
        elif kind == "number":
            reads.extend(describe_target(c["target"]))
            conditions.append(f"run.NumberIn({cs_target(c['target'])}, all: {'true' if c['match'] == 'all' else 'false'}, "
                              f"above: {cs_nullable_number(c.get('above'))}, below: {cs_nullable_number(c.get('below'))})")
        elif kind == "time":
            ah, am = _time(c["after"])
            bh, bm = _time(c["before"])
            conditions.append(f"run.TimeBetween({ah}, {am}, {bh}, {bm})")
        elif kind == "code":
            label = c.get("label") or f"C# condition {i}"
            conditions.append(f"run.Check({cs_string(label)}, () => (\n{_indent(c['code'], 16)}\n            ))")

    actions = []
    for i, a in enumerate(d["actions"], 1):
        kind = a["type"]
        if kind == "service":
            target = a.get("target") or {}
            writes.extend(describe_target(target))
            data = a.get("data") or {}
            data_cs = f", {cs_dictionary(data)}" if data else ""
            target_cs = "Target.Empty" if target_is_empty(target) else cs_target(target)
            actions.append(f"await run.Service({cs_string(a['service'])}, {target_cs}{data_cs});")
        elif kind == "delay":
            actions.append(f"await run.Delay({_timespan(seconds(a['seconds']))});")
        elif kind == "code":
            label = re.sub(r"[\r\n]+", " ", str(a.get("label") or f"C# block {i}"))
            actions.append("// " + label + "\n{\n" + _indent(a["code"], 4) + "\n}")

    def unique(xs):
        return list(dict.fromkeys(xs))

    cond_body = "true" if not conditions else "run.All(\n            " + ",\n            ".join(conditions) + ")"
    if not any(a["type"] in ("service", "delay") for a in d["actions"]):
        actions.append("await Task.CompletedTask;")
    action_body = "\n".join(_indent(x, 8) for x in actions)
    trigger_body = "\n".join(" " * 8 + x for x in triggers)
    source = source_name or f"automations/{d['id']}.yaml"

    return f"""#nullable enable
// Generated by Companion from {source}. Do not edit this file: change the automation in Companion.
using System.Reactive.Concurrency;
using Companion.Runtime;
using Microsoft.Extensions.Logging;
using NetDaemon.AppModel;
using NetDaemon.HassModel;

namespace Companion.Automations;

[NetDaemonApp(Id = {cs_string("companion." + d["id"])})]
public sealed class {cls} : CompanionAutomation
{{
    public {cls}(IHaContext ha, IScheduler scheduler, ILogger<{cls}> log, IServiceProvider services)
        : base(new HaHome(ha, services), scheduler, log, {cs_string(d["name"])}, dryRun: {"true" if d["dry_run"] else "false"})
    {{
        Ha = ha;
        Declare(reads: {cs_string_array(unique(reads))}, writes: {cs_string_array(unique(writes))});
{trigger_body}
    }}

    protected override bool Conditions(AutomationRun run) =>
        {cond_body};

    protected override async Task Actions(AutomationRun run)
    {{
{action_body}
    }}
}}
"""


def generate_pools(pools):
    """C# that defines every pool (Pools.cs). pools: list of pool dicts."""
    lines = []
    for p in sorted((normalize_pool(x) for x in pools), key=lambda x: x["id"]):
        def rows(key):
            items = [cs_target(r["target"], r.get("only")) for r in p[key]]
            return "new Target[] { " + ", ".join(items) + " }" if items else "Array.Empty<Target>()"
        lines.append(f"        pools[{cs_string(p['id'])}] = new PoolDefinition({cs_string(p['name'])}, {rows('include')}, {rows('exclude')});")
    body = "\n".join(lines)
    return f"""#nullable enable
// Generated by Companion from companion/pools/*.yaml. Do not edit this file: change the pools in Companion.
namespace Companion.Runtime;

public static partial class Pools
{{
    static partial void Load(Dictionary<string, PoolDefinition> pools)
    {{
{body}
    }}
}}
"""
