// Companion's tile card feature: "Bond with…" on any light card (Edit card → Features → Companion bond).
// Bonded: who it's bonded with, the bond's mode and a Leave button. Not bonded: a list to bond it with another
// light or join that light's bond. Drawn with Home Assistant's own feature controls (the dropdown and button
// other tile features use); a plain dropdown only if those aren't there. Uses Companion's services only, so
// any user can use it.

const MODES = { mirror: "Mirror", wave: "Wave", random: "Random delay", independent: "Independent" };
const NATIVE = ["ha-control-select-menu", "ha-control-button"];

class CompanionBondFeature extends HTMLElement {
  static getStubConfig() { return { type: "custom:companion-bond" }; }
  setConfig(config) { this._config = config; }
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
    const names = Object.keys(info).map((x) => this._name(x, info)).join("|");
    const key = JSON.stringify([me, mine?.bonded_with, mine?.bond_mode, names, NATIVE.map((t) => !!customElements.get(t))]);
    if (key === this._key) return;
    this._key = key;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const call = (service, data) => this._hass.callService("companion", service, data).catch((e) => alert(e?.error?.message || e?.message || e));
    const row = document.createElement("div");
    row.className = "row";
    if (mine?.bonded_with?.length) {
      row.append(
        this._menu(`Bonded with ${mine.bonded_with.map((x) => this._name(x, info)).join(", ")}`, mine.bond_mode,
          Object.entries(MODES).map(([value, label]) => ({ value, label })), (v) => call("bond_settings", { entity_id: [me], mode: v })),
        this._button("Leave", () => call("unbond", { entity_id: [me] })));
    } else {
      const options = [], seen = new Set();
      for (const [orig, a] of Object.entries(info)) {
        if (orig === me || seen.has(orig) || !a.bonded_with?.length) continue;
        const group = [orig, ...a.bonded_with];
        group.forEach((x) => seen.add(x));
        options.push({ value: orig, label: `Join ${group.map((x) => this._name(x, info)).join(" + ")}` });
      }
      for (const orig of Object.keys(info).sort((x, y) => this._name(x, info).localeCompare(this._name(y, info)))) {
        if (orig !== me && !seen.has(orig)) options.push({ value: orig, label: this._name(orig, info) });
      }
      row.append(this._menu("Bond with…", "", options, async (v) => {
        // Lights → Settings → When bonding: ask here, or let Companion keep the newest's or the group's mode.
        if ((info[me]?.bond_keep || "ask") !== "ask") { call("bond", { entity_id: [me, v], start: me }); return; }
        const keep = await this._ask("Which mode should the bond keep?", [
          [v, `${this._group(info, v)}: ${this._mode(info, v)}`],
          [me, `${this._name(me, info)}: ${this._mode(info, me)}`]]);
        if (keep) call("bond", { entity_id: [me, v], keep });
        else { this._key = null; this._draw(); }
      }));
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
