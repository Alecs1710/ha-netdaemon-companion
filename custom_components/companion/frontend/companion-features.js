// What Companion adds to dashboards: the "Companion lights" card (a tile per bond, at the end of this file) and
// a tile card feature, "Bond with…" on any light card (Edit card → Features → Companion bond).
// Bonded: who it's bonded with, the bond's mode and a Leave button. Not bonded: a list to bond it with another
// light or join that light's bond. Drawn with Home Assistant's own feature controls (the dropdown and button
// other tile features use); a plain dropdown only if those aren't there. Uses Companion's services only, so
// any user can use it.

const MODES = { mirror: "Mirror", wave: "Wave", random: "Random delay", independent: "Independent" };
const NATIVE = ["ha-control-select-menu", "ha-control-button"];

class CompanionBondFeature extends HTMLElement {
  static getStubConfig() { return { type: "custom:companion-bond" }; }
  setConfig(config) { this._config = config; this._key = null; this._draw(); }
  set hass(hass) { this._hass = hass; this._draw(); }
  set stateObj(s) { this._stateObj = s; this._draw(); }
  set context(c) { this._context = c; this._draw(); }

  connectedCallback() {
    // HA loads its controls with the first tile feature that needs them: draw again once they exist.
    for (const tag of NATIVE) if (!customElements.get(tag)) customElements.whenDefined(tag).then(() => { this._key = null; this._draw(); });
  }

  get _entityId() { return this._context?.entity_id || this._stateObj?.entity_id; }

  // Companion lights carry the bond's details: original -> {bonded_with, bond_mode}
  _bondInfo() {
    const out = {};
    for (const s of Object.values(this._hass.states)) {
      const a = s.attributes;
      if (s.entity_id.startsWith("light.") && a.original) out[a.original] = { ...a, state: s.state };
    }
    return out;
  }

  _name(id, info) { return String(info?.[id]?.friendly_name || this._hass.states[id]?.attributes?.friendly_name || id).trim(); }

  // What a light (or its bond) is doing: its effect, "no effect" or "off".
  _mode(info, id) {
    const a = info[id];
    if (!a || a.state === "off") return "off";
    return a.effect && a.effect !== "None" ? a.effect : "on, no effect";
  }
  _group(info, id) { return [id, ...(info[id]?.bonded_with || [])].map((x) => this._name(x, info)).join(" + "); }

  // Which of the two modes the bond keeps: a small dialog over the page, in Home Assistant's colours.
  _ask(title, choices) {
    return new Promise((resolve) => {
      const shade = document.createElement("div");
      shade.style.cssText = "position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;padding:16px";
      const box = document.createElement("div");
      box.style.cssText = "background:var(--card-background-color,var(--ha-card-background,#fff));color:var(--primary-text-color);border-radius:var(--ha-dialog-border-radius,28px);padding:24px;max-width:420px;width:100%;box-shadow:0 8px 24px rgba(0,0,0,.35);font-family:var(--ha-font-family-body,Roboto,sans-serif)";
      const h = document.createElement("div");
      h.textContent = title;
      h.style.cssText = "font-size:20px;margin-bottom:16px";
      box.append(h);
      const close = (v) => { shade.remove(); resolve(v); };
      for (const [value, label] of choices) {
        const b = document.createElement("button");
        b.textContent = label;
        b.style.cssText = "display:block;width:100%;text-align:left;margin:8px 0;padding:12px 16px;border:none;border-radius:12px;cursor:pointer;font:inherit;font-size:15px;background:var(--secondary-background-color);color:var(--primary-text-color)";
        b.onclick = () => close(value);
        box.append(b);
      }
      const cancel = document.createElement("button");
      cancel.textContent = "Cancel";
      cancel.style.cssText = "margin-top:8px;padding:8px 12px;border:none;background:none;cursor:pointer;font:inherit;color:var(--primary-color)";
      cancel.onclick = () => close(null);
      box.append(cancel);
      shade.onclick = (e) => { if (e.target === shade) close(null); };
      shade.append(box);
      document.body.append(shade);
    });
  }

  _menu(label, value, options, onPick) {
    if (customElements.get("ha-control-select-menu")) {
      const m = document.createElement("ha-control-select-menu");
      m.setAttribute("show-arrow", "");
      Object.assign(m, { label, value, options });
      const pick = (ev) => { const v = ev.detail?.value ?? ev.detail?.item?.value; if (v != null && v !== value) onPick(v); };
      m.addEventListener("wa-select", pick);
      m.addEventListener("value-changed", pick);
      return m;
    }
    const sel = document.createElement("select");
    sel.title = label;
    if (!options.some((o) => o.value === value)) sel.append(new Option(label, ""));
    for (const o of options) sel.append(new Option(o.label, o.value, false, o.value === value));
    sel.onchange = () => sel.value && onPick(sel.value);
    return sel;
  }

  _button(label, onclick) {
    const b = document.createElement(customElements.get("ha-control-button") ? "ha-control-button" : "button");
    b.textContent = label;
    b.setAttribute("label", label);
    b.addEventListener("click", onclick);
    return b;
  }

  _draw() {
    if (!this._hass || !this._entityId) return;
    const st = this._hass.states[this._entityId];
    if (!st) return;
    const me = st.attributes.original || this._entityId;
    const info = this._bondInfo();
    const mine = info[me];
    const leftOut = (id) => !!info[id]?.left_out_of?.includes("bonds");
    const names = Object.keys(info).map((x) => `${this._name(x, info)}${leftOut(x) ? "-" : ""}`).join("|");
    const groups = Object.entries(info).map(([x, a]) => [x, a.bond_id]);
    const key = JSON.stringify([me, mine?.bonded_with, mine?.bond_mode, mine?.bond_keep, names, groups, NATIVE.map((t) => !!customElements.get(t))]);
    if (key === this._key) return;
    this._key = key;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const call = (service, data) => this._hass.callService("companion", service, data).catch((e) => alert(e?.error?.message || e?.message || e));
    const row = document.createElement("div");
    row.className = "row";
    // Lights to bond this one with: first the other bonds, then single lights. Left out ones are not offered.
    const choices = (verb) => {
      const options = [], seen = new Set([me, ...(mine?.bonded_with || [])]);
      for (const [orig, a] of Object.entries(info)) {
        if (seen.has(orig) || !a.bonded_with?.length) continue;
        const group = [orig, ...a.bonded_with];
        group.forEach((x) => seen.add(x));
        options.push({ value: orig, label: `${verb || "Join"} ${group.map((x) => this._name(x, info)).join(" + ")}` });
      }
      for (const orig of Object.keys(info).sort((x, y) => this._name(x, info).localeCompare(this._name(y, info)))) {
        if (!seen.has(orig) && !leftOut(orig)) options.push({ value: orig, label: `${verb ? `${verb} ` : ""}${this._name(orig, info)}` });
      }
      return options;
    };
    const bondWith = async (v) => {
      // Lights → Settings → When bonding: ask here, or let Companion keep the newest's or the group's mode.
      if ((info[me]?.bond_keep || "ask") !== "ask") { call("bond", { entity_id: [me, v], start: me }); return; }
      const keep = await this._ask("Which mode should the bond keep?", [
        [v, `${this._group(info, v)}: ${this._mode(info, v)}`],
        [me, `${this._group(info, me)}: ${this._mode(info, me)}`]]);
      if (keep) call("bond", { entity_id: [me, v], keep });
      else { this._key = null; this._draw(); }
    };
    if (mine?.bonded_with?.length && this._config?.whole_bond) {
      // The tile stands for the whole bond (Companion lights card): who is in it is changed here.
      const group = [me, ...mine.bonded_with];
      row.append(
        this._menu("How they follow", mine.bond_mode, Object.entries(MODES).map(([value, label]) => ({ value, label })),
          (v) => call("bond_settings", { entity_id: [me], mode: v })),
        this._menu(`${group.length} lights`, "", [
          ...choices("Add").map((o) => ({ ...o, value: `add:${o.value}` })),
          ...(group.length > 2 ? group.map((x) => ({ value: `out:${x}`, label: `Take out ${this._name(x, info)}` })) : []),
          { value: "end", label: "End the bond" },
        ], (v) => {
          if (v === "end") call("unbond", { entity_id: group });
          else if (v.startsWith("out:")) call("unbond", { entity_id: [v.slice(4)] });
          else bondWith(v.slice(4));
        }));
    } else if (mine?.bonded_with?.length) {
      row.append(
        this._menu(`Bonded with ${mine.bonded_with.map((x) => this._name(x, info)).join(", ")}`, mine.bond_mode,
          Object.entries(MODES).map(([value, label]) => ({ value, label })), (v) => call("bond_settings", { entity_id: [me], mode: v })),
        this._button("Leave", () => call("unbond", { entity_id: [me] })));
    } else if (leftOut(me)) {
      const m = this._menu("Left out of bonds", "", [], () => {});
      m.disabled = true;
      row.append(m);
    } else {
      row.append(this._menu("Bond with…", "", choices(), bondWith));
    }
    this.shadowRoot.replaceChildren(Object.assign(document.createElement("style"), { textContent: `
      :host { display: block; }
      .row { display: flex; gap: 8px; height: var(--feature-height, 42px); }
      ha-control-select-menu, select { flex: 1; min-width: 0; height: 100%; }
      ha-control-button { flex: 0 0 auto; width: auto; min-width: 72px; height: 100%; padding: 0 12px; font-size: 14px; font-weight: 500;
        --control-button-border-radius: var(--feature-border-radius, 12px); }
      select, button { border-radius: var(--feature-border-radius, 12px); border: none; padding: 0 12px; font: inherit; font-size: 14px;
        background: var(--secondary-background-color); color: var(--primary-text-color); }
      button { cursor: pointer; } ` }), row);
  }
}

if (!customElements.get("companion-bond")) customElements.define("companion-bond", CompanionBondFeature);
window.customCardFeatures = window.customCardFeatures || [];
if (!window.customCardFeatures.some((f) => f.type === "companion-bond")) {
  window.customCardFeatures.push({
    type: "companion-bond",
    name: "Companion bond",
    configurable: false,
    // Older Home Assistant passes the state object, newer (hass, context).
    supported: (a, b) => String(b?.entity_id || a?.entity_id || "").startsWith("light."),
  });
}

// ---------------------------------------------------------------- the Companion lights card

// What a tile can have, in this order: the first control Home Assistant has and the light can use.
const CONTROLS = {
  effect: ["Effect", (a) => (a.effect_list || []).some((e) => e !== "None") && ["light-effect"]],
  brightness: ["Brightness", (a) => (a.supported_color_modes || []).some((m) => m !== "onoff") && ["light-brightness"]],
  color: ["Colour", (a) => {
    const modes = a.supported_color_modes || [];
    if (modes.some((m) => ["hs", "rgb", "rgbw", "rgbww", "xy"].includes(m))) return ["light-color", "light-color-favorites"];
    return modes.includes("color_temp") && ["light-color-temp"];
  }],
  bond: ["Bond", () => ["custom:companion-bond"]],
};

// Which tiles to show: one for each bond with a light in it, one for each other light.
// states: hass.states; wanted: {entities, area}; areaOf: entity id -> area id. Lights are known by their original.
function lightGroups(states, wanted = {}, areaOf = () => null) {
  const lights = {};
  for (const s of Object.values(states)) if (s.entity_id.startsWith("light.") && s.attributes.original) lights[s.attributes.original] = s;
  const picked = (wanted.entities || []).map((e) => states[e]?.attributes?.original || e);
  const named = (o) => String(lights[o].attributes.friendly_name || o).trim();
  const order = picked.length ? picked.filter((o) => lights[o])
    : Object.keys(lights).filter((o) => !wanted.area || areaOf(lights[o].entity_id) === wanted.area).sort((a, b) => named(a).localeCompare(named(b)));
  const seen = new Set(), out = [];
  for (const o of order) {
    if (seen.has(o)) continue;
    const members = [o, ...(lights[o].attributes.bonded_with || [])].filter((m) => lights[m]);
    members.forEach((m) => seen.add(m));
    const away = (m) => lights[m].state === "unavailable";
    // Any member controls the whole bond: the tile uses one that answers.
    const lead = members.find((m) => !away(m)) || o;
    out.push({ entity: lights[lead].entity_id, members, bonded: !!lights[o].attributes.bonded_with?.length,
      name: members.map((m) => named(m) + (members.length > 1 && away(m) ? " (unavailable)" : "")).join(" + ") });
  }
  return out;
}

class CompanionLightsCard extends HTMLElement {
  static getStubConfig() { return {}; }
  static getConfigForm() {
    return {
      schema: [
        { name: "entities", selector: { entity: { multiple: true, filter: [{ integration: "companion", domain: "light" }] } } },
        { name: "area", selector: { area: {} } },
        { name: "controls", selector: { select: { multiple: true, mode: "list", options: Object.entries(CONTROLS).map(([value, [label]]) => ({ value, label })) } } },
      ],
      computeLabel: (s) => ({ entities: "Lights", area: "Area", controls: "Controls" })[s.name],
      computeHelper: (s) => ({ entities: "Leave empty for every Companion light. A bond shows as one tile if any of its lights is here.",
        area: "Only when no lights are chosen above.", controls: "Leave empty for all of them." })[s.name],
    };
  }

  constructor() {
    super();
    this._tiles = new Map(); // what a tile was made from -> the tile
    this.attachShadow({ mode: "open" });
    this.shadowRoot.append(Object.assign(document.createElement("style"), { textContent: `
      :host { display: block; }
      .tiles { display: grid; gap: var(--row-gap, 8px) var(--column-gap, 8px); grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr)); align-items: start; }` }),
      this._box = Object.assign(document.createElement("div"), { className: "tiles" }));
  }

  setConfig(config) { this._config = config || {}; this._draw(); }
  set hass(hass) {
    this._hass = hass;
    for (const t of this._tiles.values()) t.hass = hass;
    this._draw();
  }
  getCardSize() { return Math.max(1, this._tiles.size * 4); }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  async _draw() {
    if (!this._hass || !this._config) return;
    const hass = this._hass;
    const areaOf = (id) => hass.entities?.[id]?.area_id || hass.devices?.[hass.entities?.[id]?.device_id]?.area_id || null;
    const groups = lightGroups(hass.states, this._config, areaOf);
    const controls = this._config.controls?.length ? this._config.controls : Object.keys(CONTROLS);
    // Only when the tiles change: a state change must not close a menu that is open.
    const key = JSON.stringify([groups, controls, groups.map((g) => Object.values(CONTROLS).map(([, types]) => types(hass.states[g.entity].attributes)))]);
    if (key === this._key) return;
    this._key = key;
    const helpers = await window.loadCardHelpers?.();
    if (!helpers) return;
    if (!customElements.get("hui-tile-card")) {
      helpers.createCardElement({ type: "tile", entity: groups[0]?.entity || "sun.sun" });
      await customElements.whenDefined("hui-tile-card");
    }
    if (key !== this._key) return; // changed again meanwhile
    const has = (type) => type.startsWith("custom:") || customElements.get(`hui-${type}-card-feature`);
    const tiles = new Map();
    for (const g of groups) {
      const a = hass.states[g.entity].attributes;
      const features = Object.keys(CONTROLS).filter((c) => controls.includes(c))
        .map((c) => (CONTROLS[c][1](a) || []).find(has)).filter(Boolean)
        .map((type) => (type === "custom:companion-bond" && g.bonded ? { type, whole_bond: true } : { type }));
      const config = { type: "tile", entity: g.entity, name: g.name, ...(g.bonded ? { icon: "mdi:lightbulb-group" } : {}), features };
      const id = JSON.stringify(config);
      const tile = this._tiles.get(id) || helpers.createCardElement(config);
      tile.hass = this._hass;
      tiles.set(id, tile);
    }
    this._tiles = tiles;
    if (tiles.size) this._box.replaceChildren(...tiles.values());
    else {
      const empty = document.createElement("ha-alert");
      empty.textContent = "No Companion lights here.";
      this._box.replaceChildren(empty);
    }
  }
}

if (!customElements.get("companion-lights")) customElements.define("companion-lights", CompanionLightsCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "companion-lights")) {
  window.customCards.push({ type: "companion-lights", name: "Companion lights", preview: true,
    description: "Your lights, with each bond as one tile. The tiles follow when lights are bonded or leave." });
}
