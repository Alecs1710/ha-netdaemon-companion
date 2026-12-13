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

async function panel() {
  let Panel;
  const sandbox = { console, URL, Intl, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {}, HTMLElement: Node, CustomEvent: class { constructor(type, o) { Object.assign(this, { type }, o); } },
    document: { createElement: (t) => new Node(t), createTextNode: (t) => t, body: new Node("body"), querySelector: () => null },
    customElements: { get: () => class {}, define: (_, c) => { Panel = c; }, whenDefined: async () => {} }, navigator: {}, location: { pathname: "/companion" }, history: { pushState() {}, replaceState() {} } };
  sandbox.window = sandbox;
  vm.runInNewContext(fs.readFileSync(new URL("../../custom_components/companion/frontend/companion-panel.js", import.meta.url), "utf8"), sandbox);
  const answers = { "companion/list": (m) => ({ pool: pools, shape: shapes, automation: [{ ...automation, triggers: 1, conditions: 0, actions: 1, problems: [] }] })[m.kind],
    "companion/get": (m) => ({ problems: [], item: structuredClone(m.kind === "automation" ? automation : (m.kind === "pool" ? pools : shapes).find((x) => x.id === m.item_id)) }) };
  const p = new Panel();
  p._hass = { states: {}, entities: {}, devices: {}, areas: {}, floors: {}, services: {}, localize: (k) => k, language: "en", connection: {},
    callWS: async (m) => { if (!answers[m.type]) throw new Error(`no answer for ${m.type}`); return answers[m.type](m); } };
  p._root = new Node("root");
  p._labels = {};
  p._ready = true;
  await p._loadPools();
  return p;
}
const settle = () => new Promise((r) => setTimeout(r, 5));
const assertDrawn = async (p) => { await settle(); assert.ok(!p._body.text.includes("Something went wrong"), p._body.text.slice(0, 400)); };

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
