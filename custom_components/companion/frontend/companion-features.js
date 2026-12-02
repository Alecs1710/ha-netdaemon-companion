// Companion's tile card feature: "Bond with…" on any light card (Edit card → Features → Companion bond).
// It shows who the light is bonded with, the bond's mode and a Leave button, or a list to bond it with
// another light (or join that light's bond). It only uses Companion's services, so any user can use it.

const MODES = { mirror: "Mirror", wave: "Wave", random: "Random delay", independent: "Independent" };

class CompanionBondFeature extends HTMLElement {
  static getStubConfig() { return { type: "custom:companion-bond" }; }
  setConfig(config) { this._config = config; }
  set hass(hass) { this._hass = hass; this._draw(); }
  set stateObj(s) { this._stateObj = s; this._draw(); }
  set context(c) { this._context = c; this._draw(); }

  get _entityId() { return this._context?.entity_id || this._stateObj?.entity_id; }

  // Companion lights carry the bond's details: original -> {bonded_with, bond_mode, bond_id}
  _bondInfo() {
    const out = {};
    for (const s of Object.values(this._hass.states)) {
      const a = s.attributes;
      if (s.entity_id.startsWith("light.") && a.original) out[a.original] = { companion: s.entity_id, ...a };
    }
    return out;
  }

  _name(id) { return this._hass.states[id]?.attributes?.friendly_name || id; }

  _draw() {
    if (!this._hass || !this._entityId) return;
    const st = this._hass.states[this._entityId];
    if (!st) return;
    const me = st.attributes.original || this._entityId;
    const info = this._bondInfo();
    const mine = info[me];
    const key = JSON.stringify([me, mine?.bonded_with, mine?.bond_mode, Object.keys(info).length]);
    if (key === this._key) return;
    this._key = key;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const call = (service, data) => this._hass.callService("companion", service, data).catch((e) => alert(e.message));
    const root = document.createElement("div");
    root.className = "row";
    if (mine?.bonded_with?.length) {
      const label = document.createElement("span");
      label.className = "label";
      label.textContent = `Bonded with ${mine.bonded_with.map((x) => this._name(x)).join(", ")}`;
      const mode = document.createElement("select");
      for (const [v, t] of Object.entries(MODES)) mode.append(new Option(t, v, false, v === mine.bond_mode));
      mode.onchange = () => call("bond_settings", { entity_id: [me], mode: mode.value });
      const leave = document.createElement("button");
      leave.textContent = "Leave";
      leave.onclick = () => call("unbond", { entity_id: [me] });
      root.append(label, mode, leave);
    } else {
      const pick = document.createElement("select");
      pick.append(new Option("Bond with…", ""));
      const seen = new Set();
      for (const [orig, a] of Object.entries(info)) {
        if (orig === me || seen.has(orig)) continue;
        if (a.bonded_with?.length) {
          const group = [orig, ...a.bonded_with];
          group.forEach((x) => seen.add(x));
          pick.append(new Option(`Join: ${group.map((x) => this._name(x)).join(" + ")}`, orig));
        }
      }
      for (const orig of Object.keys(info).sort((x, y) => this._name(x).localeCompare(this._name(y)))) {
        if (orig !== me && !seen.has(orig)) pick.append(new Option(this._name(orig), orig));
      }
      pick.onchange = () => { if (pick.value) call("bond", { entity_id: [me, pick.value] }); };
      root.append(pick);
    }
    this.shadowRoot.replaceChildren(Object.assign(document.createElement("style"), { textContent: `
      .row { display: flex; align-items: center; gap: 8px; height: 42px; padding: 0 12px 12px; box-sizing: border-box; }
      .label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; color: var(--secondary-text-color); }
      select, button { height: 36px; border-radius: 18px; border: 1px solid var(--divider-color); padding: 0 12px; font: inherit; font-size: 14px;
        background: var(--card-background-color, var(--ha-card-background)); color: var(--primary-text-color); }
      select { flex: 0 1 auto; min-width: 0; }
      .row > select:only-child { flex: 1; }
      button { cursor: pointer; background: var(--secondary-background-color); } ` }), root);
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
