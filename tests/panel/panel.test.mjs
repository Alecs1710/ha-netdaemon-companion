// Opens every page and editor of the panel with a minimal stand-in for the browser, so an error that only
// shows when a page is drawn (like a variable used before it exists) fails here and not in Home Assistant.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import vm from "node:vm";

class Node {
  constructor(tag = "") { this.tag = tag; this.kids = []; this.attrs = {}; this.on = {}; this.isConnected = true; this.style = { setProperty() {} }; this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false }; this.dataset = {}; }
  append(...k) { this.kids.push(...k); }
  prepend(...k) { this.kids.unshift(...k); }
  replaceChildren(...k) { this.kids = k; }
  replaceWith() {}
  remove() {}
  addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }
  removeEventListener() {}
  dispatchEvent(e) { (this.on[e.type] || []).forEach((f) => f(e)); return true; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  attachShadow() { return (this.shadowRoot = new Node("shadow")); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  click() { this.dispatchEvent({ type: "click", currentTarget: this, target: this, stopPropagation() {}, preventDefault() {} }); }
  *all() { yield this; for (const k of this.kids) if (k instanceof Node) yield* k.all(); }
  get text() { return [this.textContent || "", ...this.kids.map((k) => (k instanceof Node ? k.text : String(k)))].join(" "); }
}

const shapes = [{ id: "plug", name: "Plug", slots: [{ name: "switch", label: "Switch", domain: ["switch"] }], problems: [] }];
const plug = (id, name) => ({ id, name, shape: "plug", slots: { switch: `switch.${id}` }, include: [], exclude: [], member_of: ["plugs"] });
const pools = [plug("desk", "Desk"), plug("bed", "Bed"),
  { id: "plugs", name: "All plugs", same_type: true, include: [{ target: { pool_id: ["desk", "bed"] } }], exclude: [], member_of: [] }];
const automation = { id: "a", name: "Night", enabled: true, dry_run: false, for_each: "plugs", triggers: [{ type: "interval", id: "tick", every: 60 }], conditions: [], actions: [{ type: "code", code: "return;" }] };

// The panel is a module that imports its copy of ha-panel-kit; for this stand-in the kit is put in front of it as
// plain script (its imports and exports taken out, in dependency order).
const FRONTEND = "../../custom_components/companion/frontend/";
const read = (rel) => fs.readFileSync(new URL(FRONTEND + rel, import.meta.url), "utf8");
const plain = (text) => text.replace(/^import .*$/gm, "").replace(/^export \{[^}]*\}.*$/gm, "").replace(/^export /gm, "");
const source = () => ["dom", "style", "guard", "dialogs", "router"].map((f) => plain(read(`kit/js/${f}.js`))).join("\n") + "\n" + plain(read("companion-panel.js"));
async function panel(timers = { setTimeout, clearTimeout }, initial = "") {
  let Panel;
  const sandbox = { console, URL, Intl, ...timers, setInterval: () => 0, clearInterval() {}, HTMLElement: Node, CustomEvent: class { constructor(type, o) { Object.assign(this, { type }, o); } },
    document: { createElement: (t) => new Node(t), createTextNode: (t) => t, body: new Node("body"), querySelector: () => null },
    customElements: { get: (name) => (name === "companion-panel" ? undefined : class {}), define: (_, c) => { Panel = c; }, whenDefined: async () => {} }, navigator: {}, location: { pathname: "/companion" + initial } };
  const events = new EventTarget();
  sandbox.addEventListener = events.addEventListener.bind(events);
  sandbox.removeEventListener = events.removeEventListener.bind(events);
  sandbox.dispatchEvent = (e) => events.dispatchEvent(Object.assign(new Event(e.type), { detail: e.detail, key: e.key }));
  const stack = [{ state: { ha: 42 }, path: sandbox.location.pathname }];
  let index = 0;
  function go(i) {
    if (!stack[i]) return;
    index = i;
    sandbox.location.pathname = stack[i].path;
    sandbox.dispatchEvent({ type: "popstate" });
  }
  sandbox.history = {
    get state() { return stack[index].state; },
    get length() { return stack.length; },
    pushState(state, _, path = sandbox.location.pathname) {
      stack.splice(++index, Infinity, { state, path });
      sandbox.location.pathname = path;
    },
    replaceState(state, _, path = sandbox.location.pathname) {
      stack[index] = { state, path };
      sandbox.location.pathname = path;
    },
    back() { go(index - 1); },
    forward() { go(index + 1); },
  };
  sandbox.window = sandbox;
  vm.runInNewContext(source(), sandbox);
  const answers = {
    "companion/lights": () => ({ lights: [], effects: [], bonds: [], pairs: [], settings: {} }),
    "companion/calibration/pair": () => ({}),
    "companion/calibration/show": () => ({}),
    "companion/calibration/done": () => ({}),
    "companion/save": (m) => ({ ok: true, item: { ...m.item, id: "a" } }),
    "companion/list": (m) => ({ pool: pools, shape: shapes, automation: [{ ...automation, triggers: 1, conditions: 0, actions: 1, problems: [] }] })[m.kind],
    "companion/get": (m) => ({ problems: [], item: structuredClone(m.kind === "automation" ? automation : (m.kind === "pool" ? pools : shapes).find((x) => x.id === m.item_id)) }) };
  const p = new Panel();
  p._hass = { states: {}, entities: {}, devices: {}, areas: {}, floors: {}, services: {}, localize: (k) => k, language: "en", connection: {},
    callWS: async (m) => { if (!answers[m.type]) throw new Error(`no answer for ${m.type}`); return answers[m.type](m); } };
  p.browser = sandbox;
  const route = () => { p.route = { prefix: "/companion", path: sandbox.location.pathname.slice("/companion".length) }; };
  sandbox.addEventListener("location-changed", route);
  sandbox.addEventListener("popstate", route);
  p.connectedCallback();
  if (initial) {
    route();
    await p._start();
    await settle();
    return p;
  }
  p._root = new Node("root");
  p._labels = {};
  p._ready = true;
  await p._loadPools();
  return p;
}
const settle = () => new Promise((r) => setTimeout(r, 5));
const assertDrawn = async (p) => { await settle(); assert.ok(!p._body.text.includes("Something went wrong"), p._body.text.slice(0, 400)); };

test("an update while the page is open loads the page again, once", () => {
  const kept = {};
  let reloads = 0;
  const load = () => {
    const sandbox = { console, URL, Intl, HTMLElement: Node, navigator: {}, document: { createElement: (t) => new Node(t) },
      customElements: { get: () => class {}, define: () => { throw new Error("already defined"); }, whenDefined: async () => {} },
      sessionStorage: { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } }, location: { pathname: "/companion", reload: () => { reloads += 1; } } };
    sandbox.window = sandbox;
    vm.runInNewContext(source(), sandbox);
  };
  load();
  assert.equal(reloads, 1);
  load();
  assert.equal(reloads, 1); // no endless reloading
});

test("New automation opens the editor", async () => {
  const p = await panel();
  p._tab = "automations";
  p._render();
  await assertDrawn(p);
  [...p._root.all()].find((n) => n.attrs.slot === "fab").click();
  await assertDrawn(p);
  assert.equal(p._editing.kind, "automation");
  assert.match(p._body.text, /New automation/);
});

for (const [kind, id] of [["automation", "a"], ["pool", "desk"], ["pool", "plugs"], ["shape", "plug"]]) {
  test(`the ${kind} editor opens for ${id}, with its history button`, async () => {
    const p = await panel();
    p._tab = kind === "automation" ? "automations" : "pools";
    await p._open(kind, id);
    await assertDrawn(p);
    assert.ok([...p._toolbarEl.all()].some((n) => n.label === "Earlier versions"));
  });
}

test("pools are listed inside the pool that contains them", async () => {
  const p = await panel();
  p._tab = "pools";
  p._render();
  await assertDrawn(p);
  const heads = () => [...p._body.all()].filter((n) => n.className === "item-head").map((n) => n.textContent);
  assert.deepEqual(heads(), ["All plugs", "Plug"]); // "Plug" is the blueprint
  [...p._body.all()].find((n) => n.label === "Show what is inside").click();
  assert.deepEqual(heads(), ["All plugs", "Desk", "Bed", "Plug"]);
  [...p._body.all()].find((n) => n.tag === "ha-button" && n.text.includes("New Plug in All plugs")).click();
  assert.equal(p._editing.item.shape, "plug");
  assert.equal(p._editing.item.member_of.join(), "plugs");
});

for (const [why, error] of [["the connection is lost", { type: "result", success: false, error: { code: 3, message: "Connection lost" } }], ["Companion is not loaded yet", { code: "unknown_command", message: "Unknown command." }]]) {
  for (const tab of ["automations", "pools", "lights", "timeline", "map", "status"]) {
    test(`the ${tab} page waits for Home Assistant and comes back when ${why}`, async () => {
      const retries = [];
      const p = await panel({ setTimeout: (f) => retries.push(f), clearTimeout() {} });
      const answer = p._hass.callWS;
      p._tab = tab;
      p._hass.callWS = async () => { throw error; };
      p._render();
      await settle();
      assert.match(p._body.text, /Home Assistant is restarting/);
      assert.equal(p._pools.length, 3); // what it knew is kept
      await retries.pop()(); // still away: waits again
      assert.match(p._body.text, /Home Assistant is restarting/);
      p._hass.callWS = answer;
      await retries.pop()();
      await settle();
      assert.doesNotMatch(p._body.text, /Home Assistant is restarting/);
    });
  }
}

test("other errors show their text", async () => {
  const p = await panel();
  p._tab = "automations";
  p._hass.callWS = async () => { throw { error: { code: "home_assistant_error", message: "Disk is full" } }; };
  p._render();
  await settle();
  assert.match(p._body.text, /Something went wrong: Disk is full/);
});

test("a save that fails during a restart says so and keeps the edit", async () => {
  const p = await panel();
  p._tab = "automations";
  p._newAutomation();
  await settle();
  p._editing.item.name = "Mine";
  const toasts = [];
  p._toast = (m) => toasts.push(m);
  p._hass.callWS = async () => { throw { error: { code: 3, message: "Connection lost" } }; };
  [...p._root.all()].find((n) => n.attrs.slot === "fab").click();
  await settle();
  assert.match(toasts[0], /^Not saved: Home Assistant is restarting/);
  assert.equal(p._editing.item.name, "Mine");
});

const change = (form, value) => form.dispatchEvent({ type: "value-changed", detail: { value: { ...form.data, ...value } }, stopPropagation() {} });
const fields = (form) => form.schema.flatMap((x) => x.schema || [x]).map((x) => x.name);
const slotForms = (p) => [...p._body.all()].filter((n) => n.tag === "ha-form" && fields(n).includes("kind"));

test("a blueprint slot can be an entity Companion makes, on another slot's device", async () => {
  const p = await panel();
  p._tab = "pools";
  await p._open("shape", "plug");
  await assertDrawn(p);
  [...p._body.all()].find((n) => n.tag === "ha-button" && n.text.includes("Add slot")).click();
  change(slotForms(p)[1], { name: "mode", label: "Mode", kind: "made" });
  assert.deepEqual({ ...p._editing.item.slots[1] }, { name: "mode", label: "Mode", required: false, make: "switch", on: "switch" });
  change(slotForms(p)[1], { make: "number" });
  assert.equal(fields(slotForms(p)[1]).slice(-7).join(), "on,min,max,step,default,unit,icon");
  assert.equal(p._editing.item.slots[1].max, 100);
  change(slotForms(p)[1], { make: "select" });
  assert.equal(p._editing.item.slots[1].max, undefined); // settings of another kind do not stay
  change(slotForms(p)[1], { options: ["Auto", "Off"] });
  change(slotForms(p)[1], { default: "Off" });
  change(slotForms(p)[1], { options: ["Auto"] });
  assert.equal(p._editing.item.slots[1].default, undefined);
  // Renaming the other slot (through an empty name, as when typing) keeps them together.
  change(slotForms(p)[0], { name: "" });
  change(slotForms(p)[0], { name: "plug" });
  assert.equal(p._editing.item.slots[1].on, "plug");
  assert.equal(slotForms(p)[1].data.on, "plug");
  await assertDrawn(p);
});

test("a pool shows the entities Companion made for it, and leaves them out of what is saved", async () => {
  const p = await panel();
  const made = { name: "mode", label: "Mode", required: false, make: "select", on: "switch", options: ["Auto"] };
  p._shapes = structuredClone(shapes);
  p._shapes[0].slots.push(made);
  p._pools = structuredClone(pools);
  p._pools.find((x) => x.id === "desk").linked = { mode: "select.desk_mode" };
  assert.equal([...p._resolvePool(p._pools.find((x) => x.id === "plugs"))].join(), "select.desk_mode,switch.bed,switch.desk");
  p._tab = "pools";
  p._editing = { kind: "pool", originalId: "desk", problems: [], item: structuredClone(pools[0]) };
  p._render();
  await assertDrawn(p);
  const slot = [...p._body.all()].filter((n) => n.tag === "ha-form").flatMap((f) => f.schema).find((x) => x.name === "mode");
  assert.ok(!slot.required);
  assert.match(slot.helper, /on the device of Switch \(now select\.desk_mode\)/);
  assert.ok([...p._body.all()].some((n) => n.text.includes("select.desk_mode")));
  assert.ok(!JSON.stringify(p._editing.item).includes("select.desk_mode"));
});

test("opening an item pushes a page, and the editor arrow and Forward traverse it", async () => {
  const p = await panel(undefined, "/pools");
  const { history, location } = p.browser;
  p._open("pool", "desk");
  await assertDrawn(p);
  assert.equal(location.pathname, "/companion/pools/pool/desk");
  assert.equal(history.state.ha, 42);
  p._close();
  assert.equal(location.pathname, "/companion/pools");
  assert.equal(p._editing, null);
  history.forward();
  await assertDrawn(p);
  assert.equal(p._editing.originalId, "desk");
});

test("tab clicks add a page, so Back returns to the tab before", async () => {
  const p = await panel(undefined, "/automations");
  const { history, location } = p.browser;
  const click = (href, extra = {}) => {
    const e = { type: "click", button: 0, defaultPrevented: false, stopped: false, ...extra,
      composedPath: () => [{ tagName: "HA-TAB", getAttribute: () => null }, { tagName: "A", getAttribute: (k) => (k === "href" ? href : null) }],
      preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; } };
    p.shadowRoot.on.click.forEach((f) => f(e));
    return e;
  };
  const e = click("/companion/pools");
  assert.ok(e.defaultPrevented && e.stopped); // Home Assistant's own (replacing) navigation does not run
  await assertDrawn(p);
  assert.equal(location.pathname, "/companion/pools");
  assert.equal(p._tab, "pools");
  history.back();
  await assertDrawn(p);
  assert.equal(location.pathname, "/companion/automations");
  assert.equal(p._tab, "automations");
  assert.equal(click("/companion/pools", { ctrlKey: true }).defaultPrevented, false); // a browser tab, as usual
  assert.equal(click("/config/dashboard").defaultPrevented, false); // not one of Companion's tabs
});

test("route changes within a tab open and close editors and ignore late answers", async () => {
  const p = await panel();
  const route = (path) => { p.route = { prefix: "/custom", path }; };
  route("/pools/pool/desk");
  await assertDrawn(p);
  assert.equal(p._editing.originalId, "desk");
  route("/pools");
  assert.equal(p._editing, null);
  route("/pools/pool/bed");
  route("/pools");
  await assertDrawn(p);
  assert.equal(p._editing, null);
});

test("a route before startup opens after loading and its arrow replaces the deep link", async () => {
  const p = await panel(undefined, "/pools/shape/plug");
  assert.equal(p._editing.originalId, "plug");
  p._close();
  assert.equal(p.browser.location.pathname, "/companion/pools");
  assert.equal(p.browser.history.length, 1);
  assert.equal(p._editing, null);
});

test("a missing item replaces the deep link with the list", async () => {
  const p = await panel(undefined, "/pools/pool/gone");
  assert.equal(p._editing, null);
  assert.equal(p.browser.location.pathname, "/companion/pools");
  assert.equal(p.browser.history.length, 1);
});

test("Lights sub-pages and calibration follow browser history", async () => {
  const p = await panel(undefined, "/lights");
  const { history, location } = p.browser;
  for (const [label, path] of [["Effects", "effects"], ["Settings", "settings"], ["Lights & Bonds", "lights"], ["Calibration", "calibration"]]) {
    [...p._body.all()].find((n) => n.tag === "button" && n.text.includes(label)).click();
    await assertDrawn(p);
    assert.equal(location.pathname, "/companion/lights/" + path);
  }
  let done = 0;
  const answer = p._hass.callWS;
  p._hass.callWS = (m) => {
    if (m.type === "companion/calibration/done") done++;
    return answer(m);
  };
  p._openCalibration();
  assert.equal(p._editing.kind, "calibrate");
  p._openCalibration("light.a", "light.b");
  await assertDrawn(p);
  assert.equal(location.pathname, "/companion/lights/calibration/light.a/light.b");
  history.back();
  assert.equal(done, 2); // left the picker, then the pair
  assert.equal(p._editing.a, "");
  history.back();
  assert.equal(p._editing, null);
  history.forward();
  assert.equal(p._editing.kind, "calibrate");
});

test("Back and Escape dismiss dialogs without losing edits or leaving extra entries", async () => {
  const p = await panel(undefined, "/automations/automation/new");
  const { history } = p.browser;
  p._editing.item.name = "Draft";
  p._modal("Preview");
  assert.equal(history.state.companionDialog, true);
  history.back();
  assert.equal(p._modalEl, null);
  p._modal("Preview");
  p.browser.dispatchEvent({ type: "keydown", key: "Escape" });
  assert.equal(p._modalEl, null);
  assert.equal(history.state.companionDialog, undefined);
  assert.equal(p._editing.item.name, "Draft");
  p._modal("Open");
  p._open("pool", "desk");
  await assertDrawn(p);
  assert.equal(history.length, 2);
  assert.equal(history.state.companionDialog, undefined);
  history.back();
  assert.equal(p._editing.kind, "automation");
});

test("saving replaces new with the real id and keeps the editor open", async () => {
  const p = await panel(undefined, "/automations");
  const { history, location } = p.browser;
  p._newAutomation();
  assert.equal(location.pathname, "/companion/automations/automation/new");
  const ed = p._editing;
  await p._save();
  assert.equal(p._editing, ed);
  assert.equal(location.pathname, "/companion/automations/automation/a");
  assert.equal(history.length, 2);
  p._close();
  assert.equal(location.pathname, "/companion/automations");
});

test("Removed lights suggests a match and confirms imports and deletions", async () => {
  const p = await panel(undefined, "/lights/settings");
  const answer = p._hass.callWS, calls = [];
  const key = "archived.one";
  const archive = [{ key, name: "Lamp", entity_id: "light.old", removed: "2026-01-01T10:00:00Z", match: "light.new",
    bonded: ["Desk"], calibrated: ["Shelf"], left_out: ["no_effects"], speed: 2, direction: "reverse", modes: 1 }];
  p._hass.callWS = async (m) => {
    if (m.type === "companion/lights") return { ...await answer(m), lights: [{ entity_id: "light.new" }], archive };
    if (m.type.startsWith("companion/archive/")) { calls.push({ ...m }); return { ok: true }; }
    return answer(m);
  };
  for (const sub of ["lights", "calibration", "effects"]) {
    p._lightsSub = sub;
    await p._lightsPage(p._body);
    assert.doesNotMatch(p._body.text, /Removed lights|Lamp|light\.old|archived\.one/);
  }
  p._lightsSub = "settings";
  await p._lightsPage(p._body);
  assert.match(p._body.text, /Removed lights.*Lamp.*Bonded with Desk.*Calibrated with Shelf.*Left out of effects.*reverse.*Saved colours/);
  const button = (root, label) => [...root.all()].find((n) => n.tag === "ha-button" && n.text.trim() === label);
  button(p._body, "Import into…").click();
  assert.equal([...p._modalEl.all()].find((n) => n.tag === "ha-form").data.entity_id, "light.new");
  button(p._modalEl, "Import").click();
  await assertDrawn(p);
  assert.deepEqual(calls, [{ type: "companion/archive/import", key, entity_id: "light.new" }]);
  button(p._body, "Delete").click();
  assert.equal(calls.length, 1);
  button(p._modalEl, "Delete").click();
  await assertDrawn(p);
  assert.deepEqual(calls[1], { type: "companion/archive/delete", key });
});

test("creating a bond reuses the dialog entry", async () => {
  const p = await panel(undefined, "/lights/lights");
  const answer = p._hass.callWS;
  const bond = { id: "pair", name: "Pair", members: ["switch.a", "switch.b"], kind: "switch", settings: {} };
  p._hass.callWS = async (m) => {
    if (m.type === "companion/bonds/create") return { ok: true, bond };
    if (m.type === "companion/lights") return { ...await answer(m), bonds: [bond] };
    return answer(m);
  };
  p._newBondDialog();
  [...p._modalEl.all()].find((n) => n.tag === "ha-button" && n.text.trim() === "Bond").click();
  await assertDrawn(p);
  assert.equal(p.browser.location.pathname, "/companion/lights/bond/pair");
  assert.equal(p._modalEl, null);
  assert.equal(p.browser.history.length, 2);
  p._close();
  assert.equal(p.browser.location.pathname, "/companion/lights/lights");
});

test("saved effects with encoded ids reopen on Forward", async () => {
  const p = await panel(undefined, "/lights/effects");
  const answer = p._hass.callWS;
  let effect;
  p._hass.callWS = async (m) => {
    if (m.type === "companion/effects/save") {
      effect = { ...m.effect, id: "one/two & three", name: "Colour" };
      return { ok: true, effect };
    }
    if (m.type === "companion/lights") return { ...await answer(m), effects: [effect] };
    return answer(m);
  };
  p._newEffect();
  await p._save();
  assert.equal(p.browser.location.pathname, "/companion/lights/effect/one%2Ftwo%20%26%20three");
  p.browser.history.back();
  assert.equal(p._lightsSub, "effects");
  p.browser.history.forward();
  await assertDrawn(p);
  assert.equal(p._editing.originalId, effect.id);
});

test("Import fills Home Assistant's multiline field from a hidden file input", async () => {
  const p = await panel();
  p._importDialog();
  const nodes = [...p._modalEl.all()];
  const file = nodes.find((n) => n.tag === "input" && n.attrs.type === "file");
  assert.equal(file.attrs.style, "display:none");
  const choose = nodes.find((n) => n.tag === "ha-button" && n.text.includes("Choose file…"));
  assert.ok([...choose.all()].some((n) => n.tag === "ha-svg-icon" && n.attrs.slot === "start" && n.path));
  let clicked = false;
  file.addEventListener("click", () => { clicked = true; });
  choose.click();
  assert.ok(clicked);
  const form = nodes.find((n) => n.tag === "ha-form");
  assert.equal(form.schema[0].label, "Or paste exported automations or pools here");
  assert.equal(form.schema[0].selector.text.multiline, true);
  const yaml = "pools:\n  - id: desk\n";
  file.files = [{ name: "desk.yaml", text: async () => yaml }];
  file.dispatchEvent({ type: "change" });
  await settle();
  assert.equal(form.data.text, yaml);
  assert.ok(nodes.some((n) => n.className === "hint" && n.textContent === "desk.yaml"));
});

test("Import rejects blank text locally and sends the current field without trimming YAML", async () => {
  const p = await panel();
  const calls = [];
  p._hass.callWS = async (m) => { calls.push(m); return {}; };
  p._importDialog();
  const form = [...p._modalEl.all()].find((n) => n.tag === "ha-form");
  const submit = [...p._modalEl.all()].find((n) => n.tag === "ha-button" && n.text.trim() === "Import");
  for (const text of ["", "  \n"]) {
    change(form, { text });
    submit.click();
    assert.equal(calls.length, 0);
    const alert = [...p._modalEl.all()].find((n) => n.tag === "ha-alert");
    assert.equal(alert.attrs["alert-type"], "error");
    assert.equal(alert.text.trim(), "Choose a file or paste its text.");
  }
  const text = "automations:\n  - id: night\n";
  change(form, { text });
  submit.click();
  await settle();
  assert.equal(calls.length, 1);
  assert.deepEqual({ ...calls[0] }, { type: "companion/import", text });
});

// ---- the dashboard (companion-features.js)
function features() {
  const sandbox = { HTMLElement: Node, customElements: { get: () => class {}, define() {} }, document: { createElement: (t) => new Node(t) } };
  sandbox.window = sandbox;
  return vm.runInNewContext(read("companion-features.js") + "\n;({ lightGroups, CompanionBondFeature, cards: window.customCards })", sandbox);
}
const lamp = (name, attributes = {}, state = "on") => ({ entity_id: `light.${name}_companion`, state, attributes: { original: `light.${name}`, friendly_name: name, ...attributes } });
const byId = (...list) => Object.fromEntries(list.map((s) => [s.entity_id, s]));
const pair = (x, y) => [lamp(x, { bond_id: "1", bonded_with: [`light.${y}`] }), lamp(y, { bond_id: "1", bonded_with: [`light.${x}`] })];
const plainly = (x) => JSON.parse(JSON.stringify(x));

test("the lights card shows a bond as one tile and other lights on their own", () => {
  const { lightGroups } = features();
  const groups = plainly(lightGroups(byId(...pair("a", "b"), lamp("c"), { entity_id: "light.a", state: "on", attributes: {} })));
  assert.deepEqual(groups.map((g) => [g.entity, g.name, g.bonded]), [["light.a_companion", "a + b", true], ["light.c_companion", "c", false]]);
});

test("a bond's tile uses a light that is available, and picked lights keep their order", () => {
  const { lightGroups } = features();
  const [a, b] = pair("a", "b");
  a.state = "unavailable";
  const states = byId(a, b, lamp("c"));
  const groups = plainly(lightGroups(states, { entities: ["light.c_companion", "light.a_companion", "light.b"] }));
  assert.deepEqual(groups.map((g) => [g.entity, g.name]), [["light.c_companion", "c"], ["light.b_companion", "a (unavailable) + b"]]);
  assert.deepEqual(plainly(lightGroups(states, { area: "x" }, (id) => (id.includes(".c") ? "x" : "y"))).map((g) => g.name), ["c"]);
});

test("the bond feature does not offer lights left out of bonds, and manages a whole bond", () => {
  const { CompanionBondFeature } = features();
  const draw = (states, id, config = {}) => {
    const f = new CompanionBondFeature(), menus = [], calls = [];
    f._menu = (label, value, options, onPick) => { menus.push({ label, options: plainly(options), onPick }); return new Node("menu"); };
    f.setConfig(config);
    f.context = { entity_id: id };
    f.hass = { states, callService: async (_, service, data) => calls.push([service, plainly(data)]) };
    return { menus, calls };
  };
  const out = lamp("d", { left_out_of: ["bonds"] });
  const states = byId(...pair("a", "b"), lamp("c"), out);
  assert.deepEqual(draw(states, "light.c_companion").menus[0].options.map((o) => o.label), ["Join a + b"]);
  assert.equal(draw(states, "light.d_companion").menus[0].label, "Left out of bonds");
  const whole = draw(states, "light.a_companion", { whole_bond: true });
  assert.deepEqual(whole.menus[1].options.map((o) => o.label), ["Add c", "End the bond"]);
  whole.menus[1].onPick("end");
  assert.deepEqual(whole.calls, [["unbond", { entity_id: ["light.a", "light.b"] }]]);
});
