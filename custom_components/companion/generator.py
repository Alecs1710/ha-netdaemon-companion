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

TRIGGERS = ("state", "number", "time", "interval", "startup", "sun", "event")
CONDITIONS = ("state", "not_state", "number", "time", "code")
ACTIONS = ("service", "delay", "code", "repeat", "if", "wait", "stop")
REPEATS = ("forever", "while", "until", "count")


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
    has_slots = isinstance(target, dict) and bool(as_list(target.get("slot_id")))
    return not has_slots and not any(normalize_target(target).values())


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
    slots = as_list((step.get("target") or {}).get("slot_id")) if isinstance(step.get("target"), dict) else []
    if slots:
        t["slot_id"] = list(dict.fromkeys(slots))
    exclude = (step.get("target") or {}).get("exclude") if isinstance(step.get("target"), dict) else None
    if isinstance(exclude, dict):
        ex = {k: v for k, v in normalize_target(exclude).items() if v}
        if ex:
            t["exclude"] = ex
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
NESTED = {"repeat": ("conditions", "actions"), "if": ("conditions", "actions", "else"), "wait": ("conditions",)}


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
    d["for_each"] = str(d["for_each"]) if d.get("for_each") else None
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
    d.pop("linked", None)  # the entities Companion makes for it; worked out from the blueprint, never stored
    d["include"] = _pool_rows(d.get("include"))
    d["exclude"] = _pool_rows(d.get("exclude"))
    if d.pop("members_shape", None):  # 2.4 collections: "holds pools of one shape" is now "require same type"
        d["same_type"] = True
    if d.get("same_type"):
        d["same_type"] = True
    else:
        d.pop("same_type", None)
    if d.get("shape"):
        d["shape"] = str(d["shape"])
    else:
        d.pop("shape", None)
    if d.get("shape"):
        d["slots"] = {str(k): _slot_value(v) for k, v in (d.get("slots") or {}).items() if _slot_value(v)}
    else:
        d.pop("slots", None)
    return d


# ---------------------------------------------------------------- shapes

# What Companion can make for a slot ("make"), each with the helper kinds that can stand in for it.
MAKES = {"select": ("select", "input_select"), "number": ("number", "input_number"),
         "switch": ("switch", "input_boolean"), "sensor": ("sensor", "input_text")}


def _normalize_made(x, slot, slots):
    """A slot Companion fills itself with a linked entity, on the device of the entity in the slot "on":
    {name: mode, make: select, options: [Auto, Manual], default: Auto, on: switch}
    {name: limit, make: number, min: 50, max: 100, step: 5, unit: "%", default: 80, on: battery}
    {name: away, make: switch, on: battery}        {name: device, make: sensor, on: switch}"""
    kind = slot["make"] = str(x["make"])
    slot["required"] = False  # Companion fills it; a pool may still name an entity of its own
    anchors = [str(s.get("name") or "").strip() for s in slots if isinstance(s, dict) and not s.get("make") and not s.get("shape")]
    on = str(x.get("on") or "") or (anchors[0] if anchors else "")
    if on:
        slot["on"] = on
    if x.get("icon"):
        slot["icon"] = str(x["icon"])
    if kind == "select":
        slot["options"] = list(dict.fromkeys(as_list(x.get("options"))))
    if kind == "number":
        for key, usual in (("min", 0), ("max", 100), ("step", 1)):
            slot[key] = _plain_number(x.get(key), usual)
        if x.get("unit"):
            slot["unit"] = str(x["unit"])
    default = x.get("default")
    if default not in (None, ""):
        slot["default"] = _plain_number(default, default) if kind == "number" else _truthy(default) if kind == "switch" else str(default)


def _truthy(value):
    return value.strip().lower() in ("on", "true", "yes", "1") if isinstance(value, str) else bool(value)


def _plain_number(value, otherwise):
    """A number as YAML would write it (5, not 5.0); anything else is kept for validate_shape to report."""
    if value in (None, ""):
        return otherwise
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    return int(v) if math.isfinite(v) and v == int(v) else v


def normalize_shape(defn):
    """A shape: named slots a pool can fill. A slot holds one entity (optionally of some domains and device
    classes), one pool of another shape, or an entity Companion makes for it (see _normalize_made)."""
    d = dict(defn or {})
    d["name"] = str(d.get("name") or "").strip()
    d["id"] = str(d.get("id") or slug(d["name"]))
    slots = []
    for x in d.get("slots") or []:
        if not isinstance(x, dict):
            continue
        slot = {"name": str(x.get("name") or "").strip(), "label": str(x.get("label") or x.get("name") or "").strip(),
                "required": bool(x.get("required", True))}
        if x.get("make"):
            _normalize_made(x, slot, d.get("slots") or [])
        elif x.get("shape"):
            slot["shape"] = str(x["shape"])
        else:
            if as_list(x.get("domain")):
                slot["domain"] = as_list(x.get("domain"))
            if as_list(x.get("device_class")):
                slot["device_class"] = as_list(x.get("device_class"))
        slots.append(slot)
    d["slots"] = slots
    return d


def validate_shape(defn, shapes=None):
    d = normalize_shape(defn)
    errors = []
    if not d["name"]:
        errors.append("Give the shape a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    if not d["slots"]:
        errors.append("Add at least one slot.")
    seen = set()
    for i, slot in enumerate(d["slots"], 1):
        where = f"Slot {i}"
        if not ID.match(slot["name"]):
            errors.append(f"{where}: give it a name of lowercase letters, digits and _ (like power).")
        elif slot["name"] in seen:
            errors.append(f"{where}: there is already a slot '{slot['name']}'.")
        seen.add(slot["name"])
        if slot.get("shape"):
            if slot["shape"] == d["id"]:
                errors.append(f"{where}: a shape cannot contain itself.")
            elif shapes is not None and slot["shape"] not in shapes:
                errors.append(f"{where}: there is no shape '{slot['shape']}'.")
        for dom in slot.get("domain", []):
            if not DOMAIN.match(dom):
                errors.append(f"{where}: '{dom}' is not a domain (like sensor).")
        if slot.get("make"):
            errors.extend(f"{where}: {e}" for e in _made_problems(slot, d["slots"]))
    return errors


def _made_problems(slot, slots):
    kind, default = slot["make"], slot.get("default")
    if kind not in MAKES:
        return [f"Companion cannot make a '{kind}' (only {', '.join(MAKES)})."]
    errors = []
    if slot.get("on") and not any(s["name"] == slot["on"] and not s.get("make") and not s.get("shape") for s in slots):
        errors.append(f"'{slot['on']}' is not a slot with an entity, so its device is not known.")
    if kind == "select":
        if not slot["options"]:
            errors.append("add the options to choose from.")
        elif default is not None and default not in slot["options"]:
            errors.append(f"'{default}' (the start value) is not one of the options.")
    if kind == "number":
        numbers = [slot["min"], slot["max"], slot["step"], *([] if default is None else [default])]
        if not all(isinstance(n, (int, float)) and math.isfinite(n) for n in numbers):
            errors.append("the lowest, highest, step and start values must be numbers.")
        elif slot["min"] >= slot["max"] or slot["step"] <= 0:
            errors.append("the lowest value must be below the highest, and the step above 0.")
        elif default is not None and not slot["min"] <= default <= slot["max"]:
            errors.append("the start value must be between the lowest and the highest.")
    return errors


def linked_slots(pool, shape):
    """The slots of a (normalized) pool that Companion fills with an entity of its own."""
    filled = pool.get("slots") or {}
    return [s for s in normalize_shape(shape)["slots"] if s.get("make") in MAKES and not filled.get(s["name"])]


def linked_entity_id(pool_id, slot):
    """The id a linked entity gets, unless it is taken or you rename it in Home Assistant."""
    return f"{slot['make']}.{pool_id}_{slot['name']}"


def linked(pool, shape, entity_ids=None):
    """Slot name -> entity id of the entities Companion makes for a pool.
    entity_ids: (pool id, slot name) -> the id it really has."""
    return {s["name"]: (entity_ids or {}).get((pool["id"], s["name"])) or linked_entity_id(pool["id"], s) for s in linked_slots(pool, shape)}


def fill_linked(pool, shapes, entity_ids=None):
    """The pool with the slots Companion fills itself filled in, as it runs."""
    made = linked(pool, shapes[pool["shape"]], entity_ids) if pool.get("shape") in shapes else {}
    return {**pool, "slots": {**(pool.get("slots") or {}), **made}} if made else pool


def slot_names(shape):
    return [s["name"] for s in normalize_shape(shape)["slots"]]


def _slot_value(v):
    """A slot's value: an entity id, or 'pool:<id>' for a pool slot."""
    return str(v).strip() if v not in (None, "") else None


def pool_slot_target(pool):
    """The target made of a shaped pool's filled slots."""
    entities = [v for v in (pool.get("slots") or {}).values() if v and not str(v).startswith("pool:")]
    pools = [str(v)[5:] for v in (pool.get("slots") or {}).values() if v and str(v).startswith("pool:")]
    t = {}
    if entities:
        t["entity_id"] = entities
    if pools:
        t["pool_id"] = pools
    return t


def pool_references(pool):
    """Ids of the pools a (normalized) pool includes or excludes."""
    refs = list(pool_slot_target(pool).get("pool_id", []))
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

def _validate_target(where, target, errors, pools, slots=None):
    t = normalize_target(target)
    used_slots = as_list((target or {}).get("slot_id")) if isinstance(target, dict) else []
    for name in used_slots:
        if slots is None:
            errors.append(f"{where}: slots (like '{name}') only work in an automation that runs For each.")
        elif name not in slots:
            errors.append(f"{where}: there is no slot '{name}' in the shape it runs for.")
    if not any(t.values()) and not used_slots:
        errors.append(f"{where}: choose what it applies to (entities, areas, devices, labels or pools).")
        return
    for e in t["entity_id"]:
        if not ENTITY.match(e):
            errors.append(f"{where}: '{e}' is not an entity id (like light.porch).")
    if pools is not None:
        for p in t["pool_id"]:
            if p not in pools:
                errors.append(f"{where}: there is no pool '{p}'.")


def validate(defn, pools=None, slots_of=None):
    """Problems in plain language; empty when the automation can be generated.
    pools: the existing pool ids, to check references (None skips that check).
    slots_of: pool id -> slot names, for the pools an automation can run For each (None skips that check)."""
    d = normalize(defn)
    errors = []
    slots = None
    if d["for_each"]:
        if slots_of is None:
            slots = _ANY
        elif d["for_each"] not in slots_of:
            errors.append(f"For each: '{d['for_each']}' is not a pool with a shape or a collection.")
            slots = _ANY
        else:
            slots = slots_of[d["for_each"]]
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
            _validate_target(where, t.get("target"), errors, pools, slots)
            if kind == "number":
                number_range(where, t)
            duration(where, t.get("for"))
        elif kind == "time":
            if not TIME.match(str(t.get("at") or "")):
                errors.append(f"{where}: enter a time like 07:30.")
        elif kind == "interval":
            duration(where, t.get("every"), required=True)
        elif kind == "sun":
            if t.get("event") not in ("sunrise", "sunset"):
                errors.append(f"{where}: choose sunrise or sunset.")
            try:
                float(t.get("offset") or 0)
            except (TypeError, ValueError):
                errors.append(f"{where}: the offset must be a number of seconds (negative: before).")
        elif kind == "event":
            if not re.match(r"^[A-Za-z0-9_.\-]+$", str(t.get("event_type") or "")):
                errors.append(f"{where}: enter an event type (like zha_event).")

    def check_conditions(conditions, prefix):
        for i, c in enumerate(conditions, 1):
            where = f"{prefix}Condition {i}"
            kind = c.get("type")
            if kind not in CONDITIONS:
                errors.append(f"{where}: unknown type '{kind}'.")
            elif kind in ("state", "not_state", "number"):
                _validate_target(where, c.get("target"), errors, pools, slots)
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

    def check_actions(actions, prefix):
        for i, a in enumerate(actions, 1):
            where = f"{prefix}Action {i}"
            kind = a.get("type")
            if kind not in ACTIONS:
                errors.append(f"{where}: unknown type '{kind}'.")
            elif kind == "service":
                if not SERVICE.match(str(a.get("service") or "")):
                    errors.append(f"{where}: choose an action (like light.turn_on).")
                if not target_is_empty(a.get("target")):
                    _validate_target(where, a.get("target"), errors, pools, slots)
                if a.get("data") not in (None, "") and not isinstance(a.get("data"), dict):
                    errors.append(f"{where}: data must be a list of name: value pairs.")
            elif kind == "delay":
                duration(where, a.get("seconds"), required=True)
            elif kind == "code":
                if not str(a.get("code") or "").strip():
                    errors.append(f"{where}: enter C# statements.")
            elif kind == "repeat":
                how = a.get("repeat") or "forever"
                if how not in REPEATS:
                    errors.append(f"{where}: unknown repeat '{how}'.")
                if how == "count":
                    try:
                        if int(a.get("count")) < 1:
                            raise ValueError
                    except (TypeError, ValueError):
                        errors.append(f"{where}: enter how many times (1 or more).")
                if how in ("while", "until") and not a.get("conditions"):
                    errors.append(f"{where}: add the conditions to check.")
                if not a.get("actions"):
                    errors.append(f"{where}: add the steps to repeat.")
                elif how != "count" and not _waits(a["actions"]):
                    errors.append(f"{where}: a loop needs a Wait inside (or C# that waits), or it would run as fast as it can.")
                check_conditions(a.get("conditions") or [], f"{where} › ")
                check_actions(a.get("actions") or [], f"{where} › ")
            elif kind == "wait":
                if not a.get("conditions"):
                    errors.append(f"{where}: add the conditions to wait for.")
                duration(where, a.get("timeout"))
                check_conditions(a.get("conditions") or [], f"{where} › ")
            elif kind == "if":
                if not a.get("conditions"):
                    errors.append(f"{where}: add the conditions to check.")
                if not a.get("actions") and not a.get("else"):
                    errors.append(f"{where}: add steps for yes, no, or both.")
                check_conditions(a.get("conditions") or [], f"{where} › ")
                check_actions(a.get("actions") or [], f"{where} › yes › ")
                check_actions(a.get("else") or [], f"{where} › no › ")

    check_conditions(d["conditions"], "")
    check_actions(d["actions"], "")
    return errors


class _AnySlots:
    def __contains__(self, item):
        return True


_ANY = _AnySlots()


def _waits(actions):
    """Whether a list of actions (or anything inside it) waits: a delay, or C# that may wait."""
    for a in actions:
        if a.get("type") in ("delay", "code", "wait"):
            return True
        if a.get("type") in NESTED and any(_waits(a.get(k) or []) for k in ("actions", "else")):
            return True
    return False


def validate_pool(defn, pools=None, shapes=None, pool_shapes=None):
    """shapes: shape id -> shape; pool_shapes: pool id -> its shape id (None for none). Both optional."""
    d = normalize_pool(defn)
    errors = []
    if not d["name"]:
        errors.append("Give the pool a name.")
    if not ID.match(d["id"]):
        errors.append("The id may only contain lowercase letters, digits and _.")
    if not d["include"] and not d.get("shape"):
        errors.append("Add what the pool contains.")
    if d.get("shape") and shapes is not None:
        shape = shapes.get(d["shape"])
        if shape is None:
            errors.append(f"There is no shape '{d['shape']}'.")
        else:
            by_name = {x["name"]: x for x in normalize_shape(shape)["slots"]}
            for name in d["slots"]:
                if name not in by_name:
                    errors.append(f"Slot '{name}' is not in the shape {shape['name']}.")
            for name, slot in by_name.items():
                v = d["slots"].get(name)
                label = slot["label"] or name
                if not v:
                    if slot["required"]:
                        errors.append(f"Fill the slot '{label}'.")
                elif slot.get("shape"):
                    if not v.startswith("pool:"):
                        errors.append(f"Slot '{label}': choose a pool of shape {slot['shape']}.")
                    elif pool_shapes is not None and pool_shapes.get(v[5:], "") != slot["shape"]:
                        errors.append(f"Slot '{label}': the pool '{v[5:]}' is not of shape {slot['shape']}.")
                else:
                    if not ENTITY.match(v):
                        errors.append(f"Slot '{label}': '{v}' is not an entity id.")
                    elif (domains := slot.get("domain") or MAKES.get(slot.get("make"))) and v.split(".")[0] not in domains:
                        errors.append(f"Slot '{label}': {v} is not a {' or '.join(domains)}.")
    if d.get("same_type"):
        errors.extend(same_type_problems(d, pool_shapes, shapes))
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


def element_type(kind, value, pool_shapes=None):
    """The type of one element of a pool: an entity's domain, or a pool's blueprint (None: not known yet)."""
    if kind == "entity_id":
        return ("domain", value.split(".")[0])
    if kind == "pool_id":
        shape = (pool_shapes or {}).get(value)
        return ("shape", shape) if shape else ("pool", None)
    return None


def first_type(d, pool_shapes=None):
    """With "require same type", the first entity or pool a pool contains sets the type of all the others."""
    for row in d.get("include") or []:
        for kind in ("entity_id", "pool_id"):
            for v in row["target"].get(kind) or []:
                return element_type(kind, v, pool_shapes)
    return None


def same_type_problems(d, pool_shapes=None, shapes=None):
    want = first_type(d, pool_shapes)
    if want is None:
        return []
    def label(t):
        if t[0] == "domain":
            return f"a {t[1]}"
        if t[0] == "shape":
            name = ((shapes or {}).get(t[1]) or {}).get("name") or t[1]
            return f"a pool made from the blueprint {name}"
        return "a pool without a blueprint"
    out = []
    for row in d["include"]:
        for kind in ("entity_id", "pool_id"):
            for v in row["target"].get(kind) or []:
                t = element_type(kind, v, pool_shapes)
                if pool_shapes is None and kind == "pool_id" and want[0] != "domain":
                    continue  # can't tell without the other pools
                if t != want:
                    out.append(f"Same type is required: {v} is not {label(want)} like the first element.")
        if want[0] != "domain" and any(row["target"].get(k) for k in ("area_id", "device_id", "floor_id", "label_id")):
            out.append("Same type is required: this pool holds pools, so areas, devices, floors and labels can't be added.")
    return out


def effective_rows(d):
    """Rows as they resolve: with "require same type" and an entity first, areas and devices only add that domain."""
    rows = d.get("include") or []
    t = first_type(d) if d.get("same_type") else None
    if t and t[0] == "domain":
        rows = [r if r.get("only") else {**r, "only": [t[1]]} for r in rows]
    return rows


# ---------------------------------------------------------------- generation

def _time(value):
    h, m = TIME.match(str(value)).groups()[:2]
    return f"{int(h):02d}:{int(m):02d}"


def _indent(code, spaces):
    pad = " " * spaces
    return "\n".join(pad + line if line.strip() else "" for line in str(code).replace("\r\n", "\n").split("\n"))


def code_key(kind, code):
    """Stable key of a C# block: its kind and text. Editing other steps never changes it."""
    import hashlib
    return kind[0] + hashlib.sha256(f"{kind}\n{str(code).strip()}".encode()).hexdigest()[:16]


def _model_target(t):
    t = t if isinstance(t, dict) else {}
    out = {k: v for k, v in normalize_target(t).items() if v}
    if isinstance(t.get("exclude"), dict):
        ex = _model_target(t["exclude"])
        if ex:
            out["exclude"] = ex
    if as_list(t.get("only")):
        out["only"] = as_list(t.get("only"))
    return out


def _model_steps(steps, key, reads, writes):
    out = []
    for st in steps:
        kind = st.get("type")
        m = {"type": kind}
        if "target" in st:
            m["target"] = _model_target(st.get("target"))
            (writes if key == "actions" else reads).extend(describe_target(st.get("target")))
        if key == "triggers":
            if str(st.get("id") or "").strip():
                m["id"] = str(st["id"]).strip()  # run.Trigger in C#: which trigger started the run
            if kind == "state":
                m["from"] = None if st.get("from") in (None, "") else str(st["from"])
                m["to"] = None if st.get("to") in (None, "") else str(st["to"])
            if kind == "number":
                m["above"], m["below"] = _num(st.get("above")), _num(st.get("below"))
            if kind in ("state", "number"):
                m["for"] = seconds(st.get("for"))
            if kind == "time":
                m["at"] = _time(st["at"])
            if kind == "interval":
                m["every"] = seconds(st["every"])
            if kind == "state" and st.get("attribute"):
                m["attribute"] = str(st["attribute"])
            if kind == "state" and _truthy(st.get("on_return")):
                m["on_return"] = True  # coming back from unavailable counts as a change, whatever it was before
            if kind == "sun":
                m["event"] = st["event"]
                m["offset"] = float(st.get("offset") or 0)
            if kind == "event":
                m["event_type"] = st["event_type"]
                m["data"] = {str(k): str(v) for k, v in (st.get("data") or {}).items()} if isinstance(st.get("data"), dict) else {}
        elif key == "conditions":
            if kind in ("state", "not_state"):
                m["states"] = [str(x) for x in as_list(st.get("states"))]
            if kind == "number":
                m["above"], m["below"] = _num(st.get("above")), _num(st.get("below"))
            if kind in ("state", "not_state", "number"):
                m["match"] = st.get("match", "any")
            if kind == "time":
                m["after"], m["before"] = _time(st["after"]), _time(st["before"])
            if kind == "code":
                m["key"] = code_key("condition", st["code"])
                m["label"] = st.get("label") or "C# condition"
        else:
            if kind == "service":
                m["service"] = st["service"]
                m["data"] = st.get("data") or {}
                if target_is_empty(st.get("target")):
                    m.pop("target", None)
            if kind == "delay":
                m["seconds"] = seconds(st["seconds"])
            if kind == "code":
                m["key"] = code_key("action", st["code"])
                m["label"] = st.get("label") or "C# block"
            if kind == "repeat":
                m["repeat"] = st.get("repeat") or "forever"
                if m["repeat"] == "count":
                    m["count"] = int(st.get("count") or 1)
                m["conditions"] = _model_steps(st.get("conditions") or [], "conditions", reads, writes)
                m["actions"] = _model_steps(st.get("actions") or [], "actions", reads, writes)
            if kind == "wait":
                m["conditions"] = _model_steps(st.get("conditions") or [], "conditions", reads, writes)
                m["timeout"] = seconds(st.get("timeout"))
                m["continue_on_timeout"] = bool(st.get("continue_on_timeout"))
            if kind == "stop":
                m["reason"] = str(st.get("reason") or "")
            if kind == "if":
                m["conditions"] = _model_steps(st.get("conditions") or [], "conditions", reads, writes)
                m["actions"] = _model_steps(st.get("actions") or [], "actions", reads, writes)
                m["else"] = _model_steps(st.get("else") or [], "actions", reads, writes)
        out.append(m)
    return out


def _num(v):
    return None if v in (None, "") else float(v)


def model_automation(defn, switch=None):
    """What NetDaemon runs for one (valid) automation: plain JSON, read by Companion's runtime."""
    d = normalize(defn)
    reads, writes = [], []
    m = {"id": d["id"], "name": d["name"], "dry_run": d["dry_run"], "mode": d["mode"], "switch": switch}
    if defn.get("slots"):
        m["slots"] = dict(defn["slots"])
    for key in ("triggers", "conditions", "actions"):
        m[key] = _model_steps(d[key], key, reads, writes)
    m["reads"] = list(dict.fromkeys(reads))
    m["writes"] = list(dict.fromkeys(writes))
    return m


def model_pool(defn):
    p = normalize_pool(defn)
    slot_rows = [pool_slot_target(p)] if pool_slot_target(p) else []
    return {"id": p["id"], "name": p["name"], **({"slots": dict(p["slots"])} if p.get("slots") else {}),
            "include": [_model_target(t) for t in slot_rows] + [_model_target({**r["target"], **({"only": r["only"]} if r.get("only") else {})}) for r in effective_rows(p)],
            "exclude": [_model_target({**r["target"], **({"only": r["only"]} if r.get("only") else {})}) for r in p["exclude"]]}


def instances(defn, pools_by_id):
    """An automation as it runs: once, or once per member when it runs For each (a shaped pool runs for itself,
    a collection for each of its pools). Slots in targets become that member's entities and pools."""
    import copy

    d = normalize(defn)
    if not d["for_each"]:
        return [d]
    pool = pools_by_id.get(d["for_each"])
    if pool is None:
        return []
    if pool.get("shape"):
        members = [pool]
    else:
        members = [pools_by_id[x] for row in pool.get("include", []) for x in row["target"].get("pool_id", []) if x in pools_by_id]
    out = []
    for member in members:
        slots = member.get("slots") or {}
        inst = copy.deepcopy(d)
        inst["base_id"] = d["id"]
        inst["id"] = f"{d['id']}__{member['id']}"
        inst["name"] = f"{d['name']} · {member['name']}"
        inst["for_each"] = None
        inst["slots"] = dict(slots)
        for step in walk_steps(inst):
            t = step.get("target")
            if isinstance(t, dict) and t.get("slot_id"):
                for name in t.pop("slot_id"):
                    v = slots.get(name)
                    if v and v.startswith("pool:"):
                        t.setdefault("pool_id", []).append(v[5:])
                    elif v:
                        t.setdefault("entity_id", []).append(v)
        out.append(inst)
    return out


def model(automations, pools, switches=None, kill_all=None):
    """The whole model.json. automations/pools: valid definitions; switches: automation id -> kill switch entity."""
    switches = switches or {}
    by_id = {p["id"]: normalize_pool(p) for p in pools}
    runs = [inst for a in automations for inst in instances(a, by_id)]
    return {
        "version": 1,
        "kill_all": kill_all,
        "pools": [model_pool(p) for p in sorted(pools, key=lambda x: x["id"])],
        "automations": [model_automation(a, switches.get(a.get("base_id") or a["id"])) for a in sorted(runs, key=lambda x: x["id"])],
    }


def code_blocks(defn):
    """(key, kind, label, code) of every C# block in an automation, nested ones included."""
    d = normalize(defn)
    out = []

    def walk(steps, key):
        for st in steps:
            if st.get("type") == "code":
                kind = "condition" if key == "conditions" else "action"
                out.append((code_key(kind, st["code"]), kind, st.get("label") or f"C# {kind}", st["code"]))
            for inner in NESTED.get(st.get("type"), ()) if key == "actions" else ():
                walk(st.get(inner) or [], "conditions" if inner == "conditions" else "actions")
    walk(d["conditions"], "conditions")
    walk(d["actions"], "actions")
    return out


def generate_code(automations):
    """Code.cs: every C# block of the given automations, compiled by NetDaemon. Other changes need no compile."""
    # Only the code itself goes in (no names or labels), so renaming an automation needs no compile.
    blocks = {}
    for a in automations:
        for key, kind, _label, code in code_blocks(a):
            blocks.setdefault(key, (kind, code))
    lines = []
    for key, (kind, code) in sorted(blocks.items()):
        if kind == "condition":
            lines.append(f"        conditions[{cs_string(key)}] = (run, Ha) => (\n{_indent(code, 12)}\n        );")
        else:
            lines.append(f"        actions[{cs_string(key)}] = async (run, Ha) =>\n        {{\n{_indent(code, 12)}\n            await Task.CompletedTask;\n        }};")
    body = "\n\n".join(lines)
    return f"""#nullable enable
// Generated by Companion: the C# blocks of your automations. Do not edit this file: change them in Companion.
#pragma warning disable CS1998
using Companion.Runtime;
using Microsoft.Extensions.Logging;
using NetDaemon.HassModel;
using NetDaemon.HassModel.Entities;

namespace Companion.Runtime;

public static partial class CodeBlocks
{{
    static partial void Load(Dictionary<string, Func<AutomationRun, IHaContext?, bool>> conditions, Dictionary<string, Func<AutomationRun, IHaContext?, Task>> actions)
    {{
{body}
    }}
}}
"""
