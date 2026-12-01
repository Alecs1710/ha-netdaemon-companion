"""Turns an automation built in Companion (a dict, stored as YAML) into a NetDaemon C# app.

The generated class derives from Companion.Runtime.CompanionAutomation (in the runtime synced from GitHub),
so every trigger, condition and action is traced the same way.

Automation format (all keys optional except name and at least one trigger and one action):

    id: washer_done                  # letters, digits, _ ; derived from name when missing
    name: Washer done
    enabled: true
    dry_run: false
    triggers:
      - {type: state, entity: binary_sensor.door, from: "off", to: "on", for: 0}
      - {type: number, entity: sensor.washer_power, above: null, below: 3, for: 300}
      - {type: time, at: "07:30"}
      - {type: interval, every: 600}
      - {type: startup}
    conditions:
      - {type: state, entity: input_boolean.guests, states: ["on"]}
      - {type: not_state, entity: person.alex, states: ["home"]}
      - {type: number, entity: sensor.lux, above: null, below: 10}
      - {type: time, after: "22:00", before: "07:00"}
      - {type: code, label: "Weekend", code: "DateTime.Now.DayOfWeek >= DayOfWeek.Saturday"}
    actions:
      - {type: service, service: light.turn_on, targets: [light.porch], data: {brightness_pct: 40}}
      - {type: delay, seconds: 30}
      - {type: code, label: "Log it", code: "run.Trace.Note(null, \\"hello\\");"}

Durations ("for", "every", "seconds") are in seconds.
"""

import math
import re

ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SERVICE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
ID = re.compile(r"^[a-z0-9_]{1,60}$")
TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

TRIGGERS = ("state", "number", "time", "interval", "startup")
CONDITIONS = ("state", "not_state", "number", "time", "code")
ACTIONS = ("service", "delay", "code")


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


def seconds(value):
    if value is None or value == "":
        return None
    v = float(value)
    if not math.isfinite(v) or v < 0:
        raise ValueError
    return v


def as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v) != ""]
    return [str(value)]


def normalize(defn):
    """Fill defaults; returns a new dict."""
    d = dict(defn or {})
    d["name"] = str(d.get("name") or "").strip()
    d["id"] = str(d.get("id") or slug(d["name"]))
    d["enabled"] = bool(d.get("enabled", True))
    d["dry_run"] = bool(d.get("dry_run", False))
    for key in ("triggers", "conditions", "actions"):
        d[key] = [dict(x) for x in (d.get(key) or []) if isinstance(x, dict)]
    return d


def validate(defn):
    """A list of problems in plain language; empty when the automation can be generated."""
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

    def entity(where, value):
        if not ENTITY.match(str(value or "")):
            errors.append(f"{where}: choose an entity (like light.porch).")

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
            errors.append(f"{where}: enter a duration of zero or more seconds.")

    for i, t in enumerate(d["triggers"], 1):
        where = f"Trigger {i}"
        kind = t.get("type")
        if kind not in TRIGGERS:
            errors.append(f"{where}: unknown type '{kind}'.")
        elif kind == "state":
            entity(where, t.get("entity"))
            duration(where, t.get("for"))
        elif kind == "number":
            entity(where, t.get("entity"))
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
        elif kind in ("state", "not_state"):
            entity(where, c.get("entity"))
            if not as_list(c.get("states")):
                errors.append(f"{where}: enter at least one state.")
        elif kind == "number":
            entity(where, c.get("entity"))
            number_range(where, c)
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
                errors.append(f"{where}: choose a service (like light.turn_on).")
            for target in as_list(a.get("targets")):
                entity(where, target)
            if a.get("data") not in (None, "") and not isinstance(a.get("data"), dict):
                errors.append(f"{where}: data must be a list of name: value pairs.")
        elif kind == "delay":
            duration(where, a.get("seconds"), required=True)
        elif kind == "code":
            if not str(a.get("code") or "").strip():
                errors.append(f"{where}: enter C# statements.")
    return errors


def class_name(automation_id):
    return "Automation_" + re.sub(r"[^A-Za-z0-9_]", "_", automation_id)


def _time(value):
    h, m = TIME.match(str(value)).groups()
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
            reads.append(t["entity"])
            args = [cs_string(t["entity"])]
            if t.get("from") not in (None, ""):
                args.append(f"from: {cs_string(t['from'])}")
            if t.get("to") not in (None, ""):
                args.append(f"to: {cs_string(t['to'])}")
            if seconds(t.get("for")):
                args.append(f"forTime: {_timespan(seconds(t['for']))}")
            triggers.append(f"WhenState({', '.join(args)});")
        elif kind == "number":
            reads.append(t["entity"])
            args = [cs_string(t["entity"]), f"above: {cs_nullable_number(t.get('above'))}", f"below: {cs_nullable_number(t.get('below'))}"]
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
            reads.append(c["entity"])
            states = ", ".join(cs_string(s) for s in as_list(c["states"]))
            method = "StateIs" if kind == "state" else "StateIsNot"
            conditions.append(f"run.{method}({cs_string(c['entity'])}, {states})")
        elif kind == "number":
            reads.append(c["entity"])
            conditions.append(f"run.NumberIn({cs_string(c['entity'])}, above: {cs_nullable_number(c.get('above'))}, below: {cs_nullable_number(c.get('below'))})")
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
            targets = as_list(a.get("targets"))
            writes.extend(targets)
            data = a.get("data") or {}
            data_cs = f", {cs_dictionary(data)}" if data else ""
            actions.append(f"await run.Service({cs_string(a['service'])}, {cs_string_array(targets)}{data_cs});")
        elif kind == "delay":
            actions.append(f"await run.Delay({_timespan(seconds(a['seconds']))});")
        elif kind == "code":
            label = re.sub(r"[\r\n]+", " ", str(a.get("label") or f"C# block {i}"))
            body = _indent(a["code"], 4)
            actions.append("// " + label + "\n{\n" + body + "\n}")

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
    public {cls}(IHaContext ha, IScheduler scheduler, ILogger<{cls}> log)
        : base(new HaHome(ha), scheduler, log, {cs_string(d["name"])}, dryRun: {"true" if d["dry_run"] else "false"})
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
