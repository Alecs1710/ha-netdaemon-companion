// Companion panel: build NetDaemon automations and pools with Home Assistant's own controls,
// and see what they did and why. Talks to the integration over Home Assistant's websocket.

const MDI = {
  up: "M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z",
  down: "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  back: "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
};
const TABS = [["automations", "Automations"], ["pools", "Pools"], ["timeline", "Timeline"], ["map", "Map"], ["status", "Status"]];
const TRIGGERS = { state: "Entity changes state", number: "Number goes above / below", time: "Time of day", interval: "Repeat every", startup: "When NetDaemon starts" };
const CONDITIONS = { state: "Is in a state", not_state: "Is not in a state", number: "Number is above / below", time: "Time is between", code: "C# expression" };
const ACTIONS = { service: "Perform an action", delay: "Wait", code: "C# code" };
const TARGET_KEYS = ["entity_id", "device_id", "area_id", "floor_id", "label_id"];

// Home Assistant loads its editor controls lazily; loading the automation editor makes them available.
async function loadHaElements() {
  if (customElements.get("ha-selector") && customElements.get("ha-service-control")) return;
  await customElements.whenDefined("partial-panel-resolver");
  const ppr = document.createElement("partial-panel-resolver");
  ppr.hass = { panels: [{ url_path: "tmp", component_name: "config" }] };
  ppr._updateRoutes();
  await ppr.routerOptions.routes.tmp.load();
  await customElements.whenDefined("ha-panel-config");
  const cpr = document.createElement("ha-panel-config");
  await cpr.routerOptions.routes.automation.load();
}

const el = (tag, attrs, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith(".")) { if (v !== undefined) e[k.slice(1)] = v; continue; } // properties, including false
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k === "style") e.setAttribute("style", v);
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));
  return e;
};
const clone = (x) => JSON.parse(JSON.stringify(x ?? null));
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");
const secondsToDuration = (s) => (s == null || s === "" ? undefined : typeof s === "object" ? s : { hours: Math.floor(s / 3600), minutes: Math.floor((s % 3600) / 60), seconds: s % 60 });
const slug = (s) => (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 60);

const STYLE = `
:host{display:block;height:100%;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--paper-font-body1_-_font-family,Roboto,sans-serif)}
*{box-sizing:border-box}
.toolbar{position:sticky;top:0;z-index:4;display:flex;align-items:center;gap:8px;height:var(--header-height,56px);padding:0 12px;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,var(--text-primary-color));border-bottom:var(--app-header-border-bottom,none)}
.toolbar .title{font-size:20px;font-weight:400;margin-right:auto;white-space:nowrap}
.tabs{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none}
.tabs button{all:unset;cursor:pointer;padding:0 12px;height:var(--header-height,56px);display:flex;align-items:center;font-size:14px;font-weight:500;opacity:.75;border-bottom:2px solid transparent;white-space:nowrap}
.tabs button.on{opacity:1;border-bottom-color:currentColor}
.narrow .toolbar{flex-wrap:wrap;height:auto;padding-bottom:0}
.narrow .tabs{width:100%}
.narrow .tabs button{height:44px}
.content{max-width:1000px;margin:0 auto;padding:16px}
ha-card{display:block;margin-bottom:16px}
.card-content{padding:16px}
.head{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:16px 16px 0}
.head h2{margin:0;font-size:20px;font-weight:400;margin-right:auto}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.item{display:flex;align-items:center;gap:12px;padding:12px 16px;border-top:1px solid var(--divider-color)}
.item:first-child{border-top:none}
.item .grow{flex:1;min-width:0}
.item .name{font-size:16px}
.secondary{color:var(--secondary-text-color);font-size:14px}
.chip{display:inline-block;font-size:12px;font-weight:500;padding:2px 8px;border-radius:10px;background:var(--secondary-background-color);color:var(--secondary-text-color);white-space:nowrap}
.chip.ok{background:rgba(var(--rgb-success-color,67,160,71),.15);color:var(--success-color,#43a047)}
.chip.warn{background:rgba(var(--rgb-warning-color,255,166,0),.15);color:var(--warning-color,#ffa600)}
.chip.bad{background:rgba(var(--rgb-error-color,219,68,55),.15);color:var(--error-color,#db4437)}
.chip.dry{background:rgba(var(--rgb-primary-color,3,169,244),.15);color:var(--primary-color)}
.mono{font-family:var(--code-font-family,monospace);font-size:13px}
ha-alert{display:block;margin-bottom:12px}
.section{margin-top:24px}
.section-title{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin-bottom:8px}
.section-title h3{margin:0;font-size:16px;font-weight:500}
.step{border:1px solid var(--divider-color);border-radius:var(--ha-card-border-radius,12px);padding:12px;margin-bottom:8px;background:var(--card-background-color)}
.step-head{display:flex;align-items:center;gap:4px;margin-bottom:8px}
.step-head ha-selector{flex:1;max-width:320px}
.step-head .tools{margin-left:auto;display:flex}
.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:8px 12px}
.fields .wide{grid-column:1/-1}
.hint{font-size:12px;color:var(--secondary-text-color);margin-top:4px}
.bar{position:sticky;bottom:0;display:flex;gap:8px;align-items:center;padding:12px 16px;background:var(--card-background-color);border-top:1px solid var(--divider-color);border-radius:0 0 var(--ha-card-border-radius,12px) var(--ha-card-border-radius,12px)}
.filters{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
.filters ha-selector{min-width:180px;flex:1}
.day{font-weight:500;color:var(--secondary-text-color);margin:12px 16px 4px;font-size:13px}
.ev{display:grid;grid-template-columns:64px 1fr;gap:10px;padding:8px 16px;border-top:1px solid var(--divider-color)}
.ev.newrun{border-top:2px solid var(--divider-color)}
.ev time{color:var(--secondary-text-color);font-size:13px;font-variant-numeric:tabular-nums}
.ev .txt{overflow-wrap:anywhere}
.members{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.members .chip{font-family:var(--code-font-family,monospace)}
.members .chip.conf{background:rgba(var(--rgb-error-color,219,68,55),.15);color:var(--error-color)}
.log{background:var(--secondary-background-color);border-radius:8px;padding:10px 12px;max-height:60vh;overflow:auto;font:12px/1.55 var(--code-font-family,monospace);white-space:pre-wrap;overflow-wrap:anywhere}
.log .e{color:var(--error-color)}.log .w{color:var(--warning-color)}.log .t{color:var(--primary-color)}
pre.code{background:var(--secondary-background-color);border-radius:8px;padding:12px;overflow:auto;max-height:50vh;font:12px/1.5 var(--code-font-family,monospace);margin:8px 0}
dl.kv{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;margin:0}
dl.kv dt{color:var(--secondary-text-color)}dl.kv dd{margin:0;overflow-wrap:anywhere}
.empty{padding:32px 16px;text-align:center;color:var(--secondary-text-color)}
.modal{position:fixed;inset:0;z-index:10;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;padding:16px}
.modal .box{background:var(--card-background-color);color:var(--primary-text-color);border-radius:var(--ha-dialog-border-radius,24px);width:min(760px,100%);max-height:90vh;overflow:auto;padding:20px 24px;box-shadow:var(--ha-card-box-shadow,0 8px 30px rgba(0,0,0,.3))}
.modal .box h2{margin:0 0 12px;font-size:22px;font-weight:400}
textarea.import{width:100%;min-height:200px;font:13px var(--code-font-family,monospace);background:var(--secondary-background-color);color:var(--primary-text-color);border:1px solid var(--divider-color);border-radius:8px;padding:10px}
`;

class CompanionPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "automations";
    this._editing = null; // {kind, item, originalId, problems}
    this._pools = [];
    this._selectors = new Set();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    for (const s of this._selectors) if (s.isConnected) s.hass = hass; else this._selectors.delete(s);
    this.shadowRoot.querySelectorAll("ha-menu-button").forEach((m) => (m.hass = hass));
    if (first) this._start();
  }
  get hass() { return this._hass; }
  set narrow(n) { this._narrow = n; this.shadowRoot.host.classList.toggle("narrow", !!n); this.shadowRoot.querySelectorAll("ha-menu-button").forEach((m) => (m.narrow = n)); }
  set panel(p) { this._panel = p; }
  set route(r) { this._route = r; }

  async _start() {
    this.shadowRoot.append(el("style", { text: STYLE }));
    this._root = el("div", { class: this._narrow ? "narrow" : "" });
    this.shadowRoot.append(this._root);
    this._root.append(el("div", { class: "content" }, el("div", { class: "empty", text: "Loading…" })));
    try { await loadHaElements(); } catch (e) { console.warn("Companion: could not preload Home Assistant controls", e); }
    const hash = location.hash.slice(1);
    if (TABS.some(([t]) => t === hash)) this._tab = hash;
    window.addEventListener("hashchange", () => { const h = location.hash.slice(1); if (TABS.some(([t]) => t === h) && h !== this._tab) { this._tab = h; this._editing = null; this._render(); } });
    await this._loadPools();
    this._render();
    this._startTimer();
  }
  // Refresh lists and status every 20 s while the panel is shown (never while editing).
  _startTimer() {
    if (this._timer) return;
    this._timer = setInterval(() => { if (!this._editing && !this._modalEl && ["automations", "timeline", "status"].includes(this._tab)) this._renderBody(); }, 20000);
  }
  disconnectedCallback() { clearInterval(this._timer); this._timer = null; }
  connectedCallback() { if (this._root) this._startTimer(); }

  ws(msg) { return this._hass.callWS(msg); }
  async _loadPools() { try { this._pools = await this.ws({ type: "companion/list", kind: "pool" }); } catch { this._pools = []; } }

  // ---------------------------------------------------------------- frame
  _render() {
    const menu = el("ha-menu-button", { ".hass": this._hass, ".narrow": this._narrow });
    const tabs = el("div", { class: "tabs" }, TABS.map(([t, label]) => el("button", { class: t === this._tab ? "on" : "", text: label, onclick: () => this._go(t) })));
    this._body = el("div", { class: "content" });
    this._root.className = this._narrow ? "narrow" : "";
    this._root.replaceChildren(el("div", { class: "toolbar" }, menu, el("div", { class: "title", text: "Companion" }), tabs), this._body);
    this._renderBody();
  }
  _go(tab) { this._tab = tab; this._editing = null; history.replaceState(null, "", "#" + tab); this._render(); }

  async _renderBody() {
    const body = this._body;
    const banners = el("div");
    const view = el("div");
    body.replaceChildren(banners, view);
    this._banners(banners);
    try {
      if (this._editing?.kind === "automation") this._automationEditor(view);
      else if (this._editing?.kind === "pool") this._poolEditor(view);
      else if (this._tab === "automations") await this._automationList(view);
      else if (this._tab === "pools") await this._poolList(view);
      else if (this._tab === "timeline") await this._timeline(view);
      else if (this._tab === "map") await this._map(view);
      else if (this._tab === "status") await this._status(view);
    } catch (e) {
      view.replaceChildren(this._alert("error", `Something went wrong: ${e.message || e}`));
    }
  }

  _alert(type, text, action) { return el("ha-alert", { "alert-type": type }, text, action ? el("ha-button", { slot: "action", onclick: action[1] }, action[0]) : null); }
  _toast(type, text) {
    const a = this._alert(type, text);
    this._body.prepend(a);
    setTimeout(() => a.remove(), 10000);
  }

  async _banners(box) {
    let nd, log;
    try { [nd, log] = await Promise.all([this.ws({ type: "companion/netdaemon" }), this.ws({ type: "companion/netdaemon/log" })]); } catch { return; }
    const out = [];
    if (nd.available === false) out.push(this._alert("info", nd.message));
    else if (!nd.found) out.push(this._alert("warning", "NetDaemon is not installed. Add the repository https://github.com/net-daemon/homeassistant-addon in the add-on store and install “NetDaemon V6 (.NET 10)”."));
    else if (!nd.configured) out.push(this._alert("warning", `NetDaemon looks in ${nd.folder || "?"}${nd.assembly ? " and uses " + nd.assembly : ""}, so it does not run your automations.`, ["Point NetDaemon here", () => this._ndAction("configure")]));
    else if (nd.state !== "started") out.push(this._alert("warning", "NetDaemon is stopped, so your automations are not running.", ["Start", () => this._ndAction("start")]));
    if (log?.compile_error) out.push(el("ha-alert", { "alert-type": "error", title: "NetDaemon could not compile your automations, so none of them run" }, "Usually a C# block has a mistake:", el("pre", { class: "code", text: log.compile_error })));
    box.replaceChildren(...out);
  }
  async _ndAction(action) {
    const r = await this.ws({ type: "companion/netdaemon/action", action });
    this._toast(r.ok ? "success" : "error", r.message);
    setTimeout(() => this._renderBody(), 4000);
  }

  // ---------------------------------------------------------------- HA controls
  _sel(selector, value, label, onChange, extra = {}) {
    const s = el("ha-selector", { ".hass": this._hass, ".selector": selector, ".value": value, ".label": label, ".required": false, ".helper": extra.helper, class: extra.class });
    s.addEventListener("value-changed", (ev) => { ev.stopPropagation(); onChange(ev.detail.value); });
    this._selectors.add(s);
    return s;
  }
  _btn(label, onClick, opts = {}) {
    return el("ha-button", { onclick: onClick, appearance: opts.appearance || (opts.primary ? "accent" : "plain"), variant: opts.danger ? "danger" : "brand", ".disabled": !!opts.disabled }, label);
  }
  _iconBtn(path, label, onClick) { return el("ha-icon-button", { ".path": path, ".label": label, title: label, onclick: onClick }); }
  _poolOptions(exclude) { return this._pools.filter((p) => !p.broken && p.id !== exclude).map((p) => ({ value: p.id, label: p.name })); }

  // Target = Home Assistant's target picker + pools.
  _targetField(step, key, label, opts = {}) {
    step[key] = step[key] || {};
    const t = step[key];
    const haValue = {}; for (const k of TARGET_KEYS) if (t[k]?.length) haValue[k] = t[k];
    const preview = el("div", { class: "hint" });
    const describe = () => {
      const ids = this._resolve(t);
      preview.textContent = ids.length ? `Right now: ${ids.slice(0, 8).map((id) => this._name(id)).join(", ")}${ids.length > 8 ? ` and ${ids.length - 8} more` : ""}` : "Nothing selected yet.";
    };
    const wrap = el("div", { class: "wide" },
      this._sel({ target: opts.filter ? { entity: opts.filter } : {} }, haValue, label, (v) => {
        for (const k of TARGET_KEYS) { const x = v?.[k]; if (x == null || (Array.isArray(x) && !x.length)) delete t[k]; else t[k] = Array.isArray(x) ? x : [x]; }
        describe();
      }),
      this._pools.length ? this._sel({ select: { options: this._poolOptions(opts.excludePool), multiple: true, mode: "dropdown" } }, t.pool_id || [], "Pools", (v) => { if (v?.length) t.pool_id = v; else delete t.pool_id; describe(); }) : null,
      preview,
    );
    describe();
    return wrap;
  }
  _name(id) { return this._hass.states[id]?.attributes?.friendly_name || id; }

  // Live preview of what a target covers, from Home Assistant's registries (mirrors the runtime).
  _resolve(target, seen = new Set()) {
    const h = this._hass, out = new Set(target.entity_id || []);
    const areaOf = (e) => e.area_id || h.devices?.[e.device_id]?.area_id;
    for (const [id, e] of Object.entries(h.entities || {})) {
      const area = areaOf(e);
      const labels = [...(e.labels || []), ...(h.devices?.[e.device_id]?.labels || [])];
      if ((area && target.area_id?.includes(area)) || (e.device_id && target.device_id?.includes(e.device_id)) ||
          (area && target.floor_id?.includes(h.areas?.[area]?.floor_id)) || labels.some((l) => target.label_id?.includes(l))) out.add(id);
    }
    for (const pid of target.pool_id || []) {
      if (seen.has(pid)) continue; seen.add(pid);
      const pool = this._pools.find((p) => p.id === pid);
      if (pool) this._resolve(pool.target || {}, seen).forEach((x) => (!pool.domains?.length || pool.domains.includes(x.split(".")[0])) && out.add(x));
    }
    return [...out].sort();
  }

  // ---------------------------------------------------------------- automations
  async _automationList(view) {
    const list = await this.ws({ type: "companion/list", kind: "automation" });
    const card = el("ha-card", {},
      el("div", { class: "head" }, el("h2", { text: "Automations" }), this._btn("Import", () => this._importDialog()), this._btn("New automation", () => this._newAutomation(), { primary: true, appearance: "filled" })));
    const content = el("div", { style: "padding:8px 0" });
    if (!list.length) content.append(el("div", { class: "empty" }, "No automations yet. Create one, or import a .yaml file."));
    for (const a of list) {
      const chips = el("div", { class: "row" });
      if (a.broken) chips.append(el("span", { class: "chip bad", text: "cannot read file" }));
      else {
        chips.append(el("span", { class: "chip " + (a.enabled ? "ok" : ""), text: a.enabled ? "enabled" : "disabled" }));
        if (a.dry_run) chips.append(el("span", { class: "chip dry", text: "dry run" }));
        if (a.problems?.length) chips.append(el("span", { class: "chip bad", text: `${a.problems.length} problem(s)` }));
        chips.append(el("span", { class: "secondary", text: `${a.triggers} trigger(s) · ${a.conditions} condition(s) · ${a.actions} action(s)` }));
      }
      content.append(el("div", { class: "item" }, el("div", { class: "grow" }, el("div", { class: "name", text: a.name }), chips),
        this._btn("History", () => { this._timelineFilter = a.name; this._go("timeline"); }),
        this._btn("Edit", () => this._open("automation", a.id))));
    }
    card.append(content);
    view.replaceChildren(card);
  }
  _newAutomation() {
    this._editing = { kind: "automation", originalId: null, problems: [], item: { name: "", id: "", enabled: true, dry_run: true, triggers: [{ type: "state", target: {} }], conditions: [], actions: [{ type: "service", target: {} }] } };
    this._renderBody();
  }
  async _open(kind, id) {
    try {
      const r = await this.ws({ type: "companion/get", kind, item_id: id });
      this._editing = { kind, originalId: id, problems: r.problems || [], item: r.item };
      this._renderBody();
    } catch (e) { this._toast("error", e.message || "Not found."); }
  }

  _automationEditor(view) {
    const ed = this._editing, a = ed.item;
    const idField = this._sel({ text: {} }, a.id, "Id (file name)", (v) => { a.id = v; });
    const card = el("ha-card", {},
      el("div", { class: "head" },
        this._iconBtn(MDI.back, "Back", () => this._close()),
        el("h2", { text: ed.originalId ? a.name : "New automation" }),
        this._btn("Preview code", () => this._preview("automation", a)),
        ed.originalId ? this._btn("Export", () => this._export("automation", ed.originalId)) : null,
        ed.originalId ? this._btn("Delete", () => this._delete("automation", ed.originalId, a.name), { danger: true }) : null),
      el("div", { class: "card-content" },
        ...ed.problems.map((p) => this._alert("error", p)),
        el("div", { class: "fields" },
          this._sel({ text: {} }, a.name, "Name", (v) => { a.name = v; if (!ed.originalId) { a.id = slug(v); idField.value = a.id; } }),
          idField,
          this._sel({ boolean: {} }, a.enabled !== false, "Enabled", (v) => { a.enabled = v; }),
          this._sel({ boolean: {} }, !!a.dry_run, "Dry run: only show in the Timeline what it would do", (v) => { a.dry_run = v; })),
        this._steps("triggers", "When", "Any of these starts a run.", TRIGGERS, { type: "state", target: {} }),
        this._steps("conditions", "And if", "All of these must be true (optional).", CONDITIONS, { type: "state", target: {}, match: "any", states: [] }),
        this._steps("actions", "Then do", "In this order.", ACTIONS, { type: "service", target: {} })),
      el("div", { class: "bar" }, this._btn("Save", () => this._save(), { primary: true, appearance: "filled" }), this._btn("Cancel", () => this._close())));
    view.replaceChildren(card);
  }

  _steps(key, title, help, types, blank) {
    const a = this._editing.item;
    a[key] = a[key] || [];
    const box = el("div");
    const draw = () => box.replaceChildren(...a[key].map((step, i) => this._stepCard(key, a[key], step, i, types, draw)));
    draw();
    return el("div", { class: "section" },
      el("div", { class: "section-title" }, el("h3", { text: title }), el("span", { class: "secondary", text: help })),
      box,
      this._btn({ triggers: "+ Add trigger", conditions: "+ Add condition", actions: "+ Add action" }[key], () => { a[key].push(clone(blank)); draw(); }));
  }

  _stepCard(key, list, step, i, types, redraw) {
    const move = (d) => { const j = i + d; if (j < 0 || j >= list.length) return; [list[i], list[j]] = [list[j], list[i]]; redraw(); };
    const typeSel = this._sel({ select: { options: Object.entries(types).map(([value, label]) => ({ value, label })), mode: "dropdown" } }, step.type, "Type",
      (v) => { if (!v || v === step.type) { redraw(); return; } list[i] = { type: v, target: {}, ...(key === "conditions" ? { match: "any", states: [] } : {}) }; redraw(); });
    return el("div", { class: "step" },
      el("div", { class: "step-head" }, typeSel, el("div", { class: "tools" },
        this._iconBtn(MDI.up, "Move up", () => move(-1)), this._iconBtn(MDI.down, "Move down", () => move(1)),
        this._iconBtn(MDI.delete, "Remove", () => { list.splice(i, 1); redraw(); }))),
      this._stepFields(key, step));
  }

  _stepFields(key, s) {
    const f = el("div", { class: "fields" });
    const t = s.type;
    const firstEntity = () => (s.target?.entity_id?.length === 1 && !TARGET_KEYS.slice(1).some((k) => s.target[k]?.length) && !s.target.pool_id?.length ? s.target.entity_id[0] : null);
    const stateField = (prop, label) => {
      const ent = firstEntity();
      return ent ? this._sel({ state: { entity_id: ent } }, s[prop] ?? "", label, (v) => { s[prop] = v || undefined; })
                 : this._sel({ text: {} }, s[prop] ?? "", label, (v) => { s[prop] = v || undefined; }, { helper: "Any state when empty" });
    };
    const num = (prop, label) => this._sel({ number: { mode: "box", step: "any" } }, s[prop] ?? undefined, label, (v) => { s[prop] = v === "" || v == null ? null : Number(v); });
    const dur = (prop, label, helper) => this._sel({ duration: {} }, secondsToDuration(s[prop]), label, (v) => { s[prop] = v; }, { helper });
    const code = (prop, label, helper) => el("div", { class: "wide" }, this._sel({ text: { multiline: true } }, s[prop] || "", label, (v) => { s[prop] = v; }),
      el("div", { class: "hint", text: helper + " NetDaemon compiles all automations together: a mistake here stops all of them until fixed; Companion then shows the error at the top." }));

    if (key === "triggers") {
      if (t === "state") f.append(this._targetField(s, "target", "Entities"), stateField("from", "From (optional)"), stateField("to", "To (optional)"), dur("for", "And stays like that for (optional)"),
        el("div", { class: "wide hint", text: "With several entities, any of them starts a run. Changes to or from “unavailable” / “unknown” are ignored unless you choose them in From or To." }));
      if (t === "number") f.append(this._targetField(s, "target", "Entities"), num("above", "Above"), num("below", "Below"), dur("for", "For at least (optional)"));
      if (t === "time") f.append(this._sel({ time: {} }, s.at || "", "At", (v) => { s.at = v; }));
      if (t === "interval") f.append(dur("every", "Every"));
      if (t === "startup") f.append(el("div", { class: "hint wide", text: "Runs once each time NetDaemon starts, which includes after every save." }));
    } else if (key === "conditions") {
      const matchSel = () => this._sel({ select: { options: [{ value: "any", label: "Any of them" }, { value: "all", label: "All of them" }], mode: "dropdown" } }, s.match || "any", "Must match", (v) => { s.match = v; });
      if (t === "state" || t === "not_state") f.append(this._targetField(s, "target", "Entities"), matchSel(),
        this._sel({ text: { multiple: true } }, s.states?.length ? s.states : [""], t === "state" ? "State is one of" : "State is none of", (v) => { s.states = (v || []).filter((x) => x !== ""); }));
      if (t === "number") f.append(this._targetField(s, "target", "Entities"), matchSel(), num("above", "Above"), num("below", "Below"));
      if (t === "time") f.append(this._sel({ time: {} }, s.after || "", "After", (v) => { s.after = v; }), this._sel({ time: {} }, s.before || "", "Before", (v) => { s.before = v; }),
        el("div", { class: "hint wide", text: "Can cross midnight, e.g. after 22:00 and before 07:00." }));
      if (t === "code") f.append(this._sel({ text: {} }, s.label || "", "Description", (v) => { s.label = v; }), code("code", "C# expression, true or false", "Example: DateTime.Now.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday."));
    } else {
      if (t === "service") f.append(...this._serviceFields(s));
      if (t === "delay") f.append(dur("seconds", "Wait for"));
      if (t === "code") f.append(this._sel({ text: {} }, s.label || "", "Description", (v) => { s.label = v; }),
        code("code", "C# statements", "Available: run (State, Number, Pool, Service, Trace), Ha (NetDaemon), Pools.Entities(\"id\")."));
    }
    return f;
  }

  // Home Assistant's own action picker (with its target and data fields), plus pools as extra targets.
  _serviceFields(s) {
    s.target = s.target || {};
    const haTarget = {}; for (const k of TARGET_KEYS) if (s.target[k]?.length) haTarget[k] = s.target[k];
    const value = { action: s.service || "", target: haTarget, data: s.data || {} };
    const out = [];
    if (customElements.get("ha-service-control")) {
      const sc = el("ha-service-control", { ".hass": this._hass, ".value": value, ".narrow": !!this._narrow, ".showAdvanced": true, class: "wide" });
      sc.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        const v = ev.detail.value || {};
        s.service = v.action || v.service || "";
        const pools = s.target.pool_id;
        s.target = {}; for (const k of TARGET_KEYS) { const x = v.target?.[k]; if (x != null && (!Array.isArray(x) || x.length)) s.target[k] = Array.isArray(x) ? x : [x]; }
        if (pools?.length) s.target.pool_id = pools;
        s.data = v.data && Object.keys(v.data).length ? v.data : undefined;
      });
      this._selectors.add(sc);
      out.push(el("div", { class: "wide" }, sc));
    } else {
      out.push(this._sel({ text: {} }, s.service || "", "Action (like light.turn_on)", (v) => { s.service = v; }), this._targetField(s, "target", "Targets"));
    }
    if (this._pools.length) out.push(el("div", { class: "wide" }, this._sel({ select: { options: this._poolOptions(), multiple: true, mode: "dropdown" } }, s.target.pool_id || [], "Also on these pools", (v) => { if (v?.length) s.target.pool_id = v; else delete s.target.pool_id; }),
      el("div", { class: "hint", text: "Only the entities of the action's own kind are used (light.turn_on on a pool only reaches its lights)." })));
    return out;
  }

  async _save() {
    const ed = this._editing;
    const r = await this.ws({ type: "companion/save", kind: ed.kind, item: ed.item, original_id: ed.originalId });
    if (!r.ok) { ed.problems = r.problems || ["Could not save."]; this._renderBody(); this._body.scrollIntoView(); return; }
    const restart = r.deploy?.restart;
    if (ed.kind === "pool") await this._loadPools();
    this._editing = null;
    await this._renderBody();
    this._toast(restart && !restart.ok ? "warning" : "success", `Saved “${r.item.name}”. ${restart ? restart.message : r.deploy?.changed?.length ? "Changes are in place." : "Nothing changed."}`);
  }
  _close() { this._editing = null; this._renderBody(); }

  _delete(kind, id, name) {
    this._modal(`Delete ${kind}`, el("p", { text: `Delete “${name}”? Its file is removed; export it first if you may want it back.` }),
      el("div", { class: "row" }, this._btn("Delete", async () => {
        const r = await this.ws({ type: "companion/delete", kind, item_id: id });
        this._closeModal();
        if (!r.ok) { this._toast("error", (r.problems || []).join(" ")); return; }
        if (kind === "pool") await this._loadPools();
        this._editing = null; this._renderBody();
      }, { danger: true, appearance: "filled" }), this._btn("Cancel", () => this._closeModal())));
  }

  async _preview(kind, item) {
    const r = await this.ws({ type: "companion/preview", kind, item });
    this._modal("Preview", ...(r.problems || []).map((p) => this._alert("error", p)),
      el("h3", { text: "File (.yaml)" }), el("pre", { class: "code", text: r.yaml }),
      r.csharp ? el("h3", { text: "Generated NetDaemon code (.cs)" }) : null, r.csharp ? el("pre", { class: "code", text: r.csharp }) : null);
  }

  async _export(kind, id) {
    const r = await this.ws({ type: "companion/export", kind, item_id: id });
    const url = URL.createObjectURL(new Blob([r.yaml], { type: "text/yaml" }));
    const link = el("a", { href: url, download: r.filename, style: "text-decoration:none" }, this._btn(`Download ${r.filename}`, () => {}, { primary: true, appearance: "filled" }));
    this._modal("Export", el("p", { class: "secondary", text: kind === "automation" ? "The file includes the pools this automation uses, so it imports on any Companion." : "Import it on any Companion." }),
      link, el("pre", { class: "code", text: r.yaml }));
  }

  _importDialog() {
    const ta = el("textarea", { class: "import", placeholder: "Paste exported automations or pools here" });
    const file = el("input", { type: "file", accept: ".yaml,.yml,text/yaml", onchange: async () => { ta.value = await file.files[0].text(); } });
    const msg = el("div");
    this._modal("Import", el("p", { class: "secondary", text: "Choose a .yaml file or paste its text. Automations and pools are both accepted." }), file, el("div", { style: "height:8px" }), ta, msg,
      el("div", { class: "row", style: "margin-top:12px" }, this._btn("Import", async () => {
        const r = await this.ws({ type: "companion/import", text: ta.value });
        msg.replaceChildren(...(r.imported?.length ? [this._alert("success", "Imported: " + r.imported.join(", "))] : []), ...(r.problems || []).map((p) => this._alert("error", p)));
        if (r.imported?.length) { await this._loadPools(); this._renderBody(); }
      }, { primary: true, appearance: "filled" }), this._btn("Close", () => this._closeModal())));
  }

  _modal(title, ...content) {
    this._closeModal();
    this._modalEl = el("div", { class: "modal", onclick: (e) => { if (e.target === this._modalEl) this._closeModal(); } },
      el("div", { class: "box" }, el("div", { class: "row" }, el("h2", { text: title, style: "margin-right:auto" }), this._iconBtn(MDI.close, "Close", () => this._closeModal())), ...content.filter(Boolean)));
    this.shadowRoot.append(this._modalEl);
  }
  _closeModal() { this._modalEl?.remove(); this._modalEl = null; }

  // ---------------------------------------------------------------- pools
  async _poolList(view) {
    await this._loadPools();
    const card = el("ha-card", {}, el("div", { class: "head" }, el("h2", { text: "Pools" }), this._btn("Import", () => this._importDialog()), this._btn("New pool", () => this._newPool(), { primary: true, appearance: "filled" })));
    const content = el("div", { style: "padding:8px 0" });
    content.append(el("div", { class: "secondary", style: "padding:0 16px 8px", text: "A pool is a reusable group: entities, areas, devices, floors, labels and other pools, optionally only some kinds (like lights). It stays up to date: a new light in an area is in the pool right away. Use pools in triggers, conditions, actions and C#." }));
    if (!this._pools.length) content.append(el("div", { class: "empty", text: "No pools yet." }));
    for (const p of this._pools) {
      const ids = p.broken ? [] : this._resolve(p.target || {}).filter((x) => !p.domains?.length || p.domains.includes(x.split(".")[0]));
      content.append(el("div", { class: "item" },
        el("div", { class: "grow" }, el("div", { class: "name", text: p.name }),
          el("div", { class: "secondary", text: p.broken || `${ids.length} entit${ids.length === 1 ? "y" : "ies"} now${p.domains?.length ? " · only " + p.domains.join(", ") : ""} · id ${p.id}` })),
        this._btn("Edit", () => this._open("pool", p.id))));
    }
    card.append(content);
    view.replaceChildren(card);
  }
  _newPool() { this._editing = { kind: "pool", originalId: null, problems: [], item: { name: "", id: "", target: {}, domains: [] } }; this._renderBody(); }

  _poolEditor(view) {
    const ed = this._editing, p = ed.item;
    p.target = p.target || {};
    const idField = this._sel({ text: {} }, p.id, "Id (use it in C# as Pools.Entities(\"id\"))", (v) => { p.id = v; });
    const domains = [...new Set(Object.keys(this._hass.states).map((id) => id.split(".")[0]))].sort().map((d) => ({ value: d, label: d }));
    const members = el("div", { class: "members" });
    const drawMembers = () => {
      const ids = this._resolve(p.target).filter((x) => !p.domains?.length || p.domains.includes(x.split(".")[0]));
      members.replaceChildren(...(ids.length ? ids.map((id) => el("span", { class: "chip", title: id, text: this._name(id) })) : [el("span", { class: "secondary", text: "Nothing in it right now." })]));
    };
    const target = this._targetField(p, "target", "Contains", { excludePool: ed.originalId || p.id });
    target.addEventListener("value-changed", () => setTimeout(drawMembers));
    const card = el("ha-card", {},
      el("div", { class: "head" }, this._iconBtn(MDI.back, "Back", () => this._close()), el("h2", { text: ed.originalId ? p.name : "New pool" }),
        ed.originalId ? this._btn("Export", () => this._export("pool", ed.originalId)) : null,
        ed.originalId ? this._btn("Delete", () => this._delete("pool", ed.originalId, p.name), { danger: true }) : null),
      el("div", { class: "card-content" },
        ...ed.problems.map((x) => this._alert("error", x)),
        el("div", { class: "fields" },
          this._sel({ text: {} }, p.name, "Name", (v) => { p.name = v; if (!ed.originalId) { p.id = slug(v); idField.value = p.id; } }), idField,
          target,
          el("div", { class: "wide" }, this._sel({ select: { options: domains, multiple: true, mode: "dropdown", custom_value: true } }, p.domains || [], "Only these kinds (optional)", (v) => { p.domains = v || []; drawMembers(); }),
            el("div", { class: "hint", text: "For example only “light”, so an area’s sensors are left out." }))),
        el("div", { class: "section" }, el("div", { class: "section-title" }, el("h3", { text: "In this pool right now" })), members)),
      el("div", { class: "bar" }, this._btn("Save", () => this._save(), { primary: true, appearance: "filled" }), this._btn("Cancel", () => this._close())));
    drawMembers();
    view.replaceChildren(card);
  }

  // ---------------------------------------------------------------- timeline
  async _timeline(view) {
    const autos = await this.ws({ type: "companion/list", kind: "automation" });
    this._tl = this._tl || { automation: this._timelineFilter || "", kind: "", days: 2, q: "" };
    if (this._timelineFilter) { this._tl.automation = this._timelineFilter; this._timelineFilter = null; }
    const f = this._tl;
    const list = el("div", { style: "padding:4px 0" });
    const load = async () => {
      const recs = await this.ws({ type: "companion/traces", automation: f.automation, kind: f.kind, days: f.days, q: f.q, limit: 600 });
      list.replaceChildren();
      if (!recs.length) { list.append(el("div", { class: "empty", text: "Nothing recorded for this filter yet. Runs appear here when an automation is triggered." })); return; }
      let day = "", lastRun = "";
      for (const r of recs) {
        const d = new Date(r.time).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
        if (d !== day) { day = d; list.append(el("div", { class: "day", text: d })); lastRun = ""; }
        const runKey = r.automation + "#" + r.run;
        const chips = el("div", { class: "row" }, el("span", { class: "chip", text: r.automation }));
        if (r.kind === "trigger") chips.append(el("span", { class: "chip", text: "trigger" }));
        if (r.kind === "condition") chips.append(el("span", { class: "chip " + (r.passed ? "ok" : "warn"), text: r.passed ? "condition met" : "condition not met" }));
        if (r.kind === "action") chips.append(el("span", { class: "chip " + (r.dryRun ? "dry" : "ok"), text: r.dryRun ? "dry run" : "action" }));
        if (r.kind === "error") chips.append(el("span", { class: "chip bad", text: "error" }));
        const text = r.kind === "action" ? `${r.service} → ${r.entity}` : r.text;
        list.append(el("div", { class: "ev" + (lastRun && runKey !== lastRun ? " newrun" : "") }, el("time", { text: fmtTime(r.time) }),
          el("div", {}, chips, el("div", { class: "txt", text }), r.kind === "action" && r.text && r.text !== "no data" ? el("div", { class: "secondary", text: r.text }) : null)));
        lastRun = runKey;
      }
    };
    const names = [...new Set(autos.map((a) => a.name))];
    let typing;
    view.replaceChildren(
      el("div", { class: "filters" },
        this._sel({ select: { options: [{ value: "", label: "All automations" }, ...names.map((n) => ({ value: n, label: n }))], mode: "dropdown" } }, f.automation, "Automation", (v) => { f.automation = v || ""; load(); }),
        this._sel({ select: { options: [["", "Everything"], ["trigger", "Triggers"], ["condition", "Conditions"], ["action", "Actions"], ["error", "Errors"]].map(([value, label]) => ({ value, label })), mode: "dropdown" } }, f.kind, "Show", (v) => { f.kind = v || ""; load(); }),
        this._sel({ select: { options: [["1", "Today"], ["2", "2 days"], ["7", "7 days"], ["14", "14 days"]].map(([value, label]) => ({ value, label })), mode: "dropdown" } }, String(f.days), "Period", (v) => { f.days = Number(v) || 2; load(); }),
        this._sel({ text: {} }, f.q, "Search text or entity", (v) => { f.q = v || ""; clearTimeout(typing); typing = setTimeout(load, 300); }),
        this._btn("Clear history", () => this._modal("Clear history", el("p", { text: "Delete all recorded runs? Automations are not affected." }),
          this._btn("Clear history", async () => { await this.ws({ type: "companion/traces/clear" }); this._closeModal(); load(); }, { danger: true, appearance: "filled" })))),
      el("ha-card", {}, list));
    await load();
  }

  // ---------------------------------------------------------------- map
  async _map(view) {
    const m = await this.ws({ type: "companion/manifest" });
    const conflicted = new Set((m.conflicts || []).map((c) => c.entity));
    const label = (ref) => (ref.includes(":") ? ref : this._name(ref));
    const chip = (ref) => el("span", { class: "chip" + (conflicted.has(ref) ? " conf" : ""), title: ref, text: label(ref) });
    const box = el("div");
    let filter = "";
    const draw = () => {
      const q = filter.toLowerCase();
      const autos = (m.automations || []).filter((a) => !q || a.reads.concat(a.writes).some((r) => r.toLowerCase().includes(q) || label(r).toLowerCase().includes(q)));
      box.replaceChildren(
        ...(m.conflicts || []).map((c) => this._alert("error", `Conflict: ${label(c.entity)} is changed by ${c.automations.join(" and ")}.`)),
        ...(autos.length ? autos.map((a) => el("ha-card", { header: a.name }, el("div", { class: "card-content" },
          el("div", { class: "secondary", text: `Changes (${a.writes.length})` }), el("div", { class: "members", style: "margin-bottom:12px" }, a.writes.map(chip)),
          el("div", { class: "secondary", text: `Reads (${a.reads.length})` }), el("div", { class: "members" }, a.reads.map(chip)))))
          : [el("ha-card", {}, el("div", { class: "empty", text: q ? `No automation uses “${filter}”.` : "Nothing yet. Automations appear here once NetDaemon runs them." }))]));
    };
    view.replaceChildren(el("div", { class: "filters" }, this._sel({ text: {} }, "", "Which automations use… (entity, area:, pool:)", (v) => { filter = v || ""; draw(); })), box);
    draw();
  }

  // ---------------------------------------------------------------- status
  async _status(view) {
    const [st, nd] = await Promise.all([this.ws({ type: "companion/status" }), this.ws({ type: "companion/netdaemon" })]);
    const kv = (pairs) => el("dl", { class: "kv" }, pairs.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v ?? "—" })]));
    const dep = st.deploy || {};
    const logBox = el("div", { class: "log", text: "…" });
    let important = true;
    const loadLog = async () => {
      const r = await this.ws({ type: "companion/netdaemon/log" });
      logBox.replaceChildren();
      if (r.error) { logBox.textContent = r.error; return; }
      const lines = r.lines.filter((l) => !important || /\[(ERR|WRN|FTL)\]|error|warn|fail|\[trace\]|exception/i.test(l));
      for (const l of lines.slice(-300)) logBox.append(el("div", { class: /\[(ERR|FTL)\]|error|exception|fail/i.test(l) ? "e" : /\[WRN\]|warn/i.test(l) ? "w" : /\[trace\]/.test(l) ? "t" : "", text: l }));
      if (!lines.length) logBox.textContent = "No matching lines.";
      logBox.scrollTop = logBox.scrollHeight;
    };
    const problems = Object.entries(st.problems || {});
    view.replaceChildren(
      el("ha-card", { header: "Companion" }, el("div", { class: "card-content" },
        kv([["Version", st.version], ["Automations", String(st.automations)], ["Pools", String(st.pools)], ["NetDaemon folder", st.netdaemon_folder],
          ["Last deploy", dep.time ? `${fmtWhen(dep.time)} · ${dep.reason}` : "—"], ["Changed", dep.error ? "failed: " + dep.error : dep.changed ? (dep.changed.length ? `${dep.changed.length} file(s)` : "nothing") : "—"]]),
        ...problems.map(([id, errs]) => this._alert("warning", `${id}: ${errs.join(" ")}`)),
        el("div", { class: "row", style: "margin-top:12px" }, this._btn("Redeploy now", async () => { const r = await this.ws({ type: "companion/deploy" }); this._toast("info", r.changed?.length ? `${r.changed.length} file(s) updated. ${r.restart?.message || ""}` : "Everything was already up to date."); this._renderBody(); })))),
      el("ha-card", { header: "NetDaemon" }, el("div", { class: "card-content" },
        nd.found ? kv([["Add-on", nd.slug], ["State", nd.state], ["Version", nd.version], ["App folder", nd.folder + (nd.configured ? " ✓" : ` (should be ${nd.expected_folder})`)], ["App assembly", nd.assembly || "empty (source mode) ✓"]])
          : el("div", { class: "secondary", text: nd.message || "The NetDaemon V6 add-on is not installed." }),
        el("div", { class: "row", style: "margin-top:12px" },
          this._btn("Point NetDaemon here", () => this._ndAction("configure"), { disabled: !nd.found || nd.configured }),
          this._btn("Restart NetDaemon", () => this._ndAction("restart"), { disabled: !nd.found })))),
      el("ha-card", {}, el("div", { class: "head" }, el("h2", { text: "NetDaemon log" }),
        this._sel({ boolean: {} }, true, "Only errors, warnings and traces", (v) => { important = v; loadLog(); }), this._btn("Refresh", () => loadLog())),
        el("div", { class: "card-content" }, logBox)));
    loadLog();
  }
}

customElements.define("companion-panel", CompanionPanel);
