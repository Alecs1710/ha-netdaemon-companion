// Companion panel: build NetDaemon automations and pools with Home Assistant's own building blocks
// (hass-tabs-subpage, ha-card, ha-form, ha-selector, ha-expansion-panel, ha-service-control), and see what
// they did and why. Talks to the integration over Home Assistant's websocket.
// The shared parts (building elements, dialogs, moving between pages) come from ha-panel-kit, in ./kit/.
import { el, loadHaElements, toast, fab, KIT_STYLE, defineOnce, createDialogs, createRouter } from "./kit/js/index.js?v=0.1.0";

const MDI = {
  bulb: "M12,2A7,7 0 0,0 5,9C5,11.38 6.19,13.47 8,14.74V17A1,1 0 0,0 9,18H15A1,1 0 0,0 16,17V14.74C17.81,13.47 19,11.38 19,9A7,7 0 0,0 12,2M9,21A1,1 0 0,0 10,22H14A1,1 0 0,0 15,21V20H9V21Z",
  effect: "M7.5,5.6L5,7L6.4,4.5L5,2L7.5,3.4L10,2L8.6,4.5L10,7L7.5,5.6M19.5,15.4L22,14L20.6,16.5L22,19L19.5,17.6L17,19L18.4,16.5L17,14L19.5,15.4M22,2L20.6,4.5L22,7L19.5,5.6L17,7L18.4,4.5L17,2L19.5,3.4L22,2M13.34,12.78L15.78,10.34L13.66,8.22L11.22,10.66L13.34,12.78M14.37,7.29L16.71,9.63C17.1,10 17.1,10.65 16.71,11.04L5.04,22.71C4.65,23.1 4,23.1 3.63,22.71L1.29,20.37C0.9,20 0.9,19.35 1.29,18.96L12.96,7.29C13.35,6.9 14,6.9 14.37,7.29Z",
  calibrate: "M3,17V19H9V17H3M3,5V7H13V5H3M13,21V19H21V17H13V15H11V21H13M7,9V11H3V13H7V15H9V9H7M21,13V11H11V13H21M15,9H17V7H21V5H17V3H15V9Z",
  robot: "M12,2A2,2 0 0,1 14,4C14,4.74 13.6,5.39 13,5.73V7H14A7,7 0 0,1 21,14H22A1,1 0 0,1 23,15V18A1,1 0 0,1 22,19H21V20A2,2 0 0,1 19,22H5A2,2 0 0,1 3,20V19H2A1,1 0 0,1 1,18V15A1,1 0 0,1 2,14H3A7,7 0 0,1 10,7H11V5.73C10.4,5.39 10,4.74 10,4A2,2 0 0,1 12,2M7.5,13A2.5,2.5 0 0,0 5,15.5A2.5,2.5 0 0,0 7.5,18A2.5,2.5 0 0,0 10,15.5A2.5,2.5 0 0,0 7.5,13M16.5,13A2.5,2.5 0 0,0 14,15.5A2.5,2.5 0 0,0 16.5,18A2.5,2.5 0 0,0 19,15.5A2.5,2.5 0 0,0 16.5,13Z",
  pool: "M3,3H11V11H3V3M13,3H21V11H13V3M3,13H11V21H3V13M18,13H16V16H13V18H16V21H18V18H21V16H18V13Z",
  timeline: "M13.5,8H12V13L16.28,15.54L17,14.33L13.5,12.25V8M13,3A9,9 0 0,0 4,12H1L4.96,16.03L9,12H6A7,7 0 0,1 13,5A7,7 0 0,1 20,12A7,7 0 0,1 13,19C11.07,19 9.32,18.21 8.06,16.94L6.64,18.36C8.27,20 10.5,21 13,21A9,9 0 0,0 22,12A9,9 0 0,0 13,3",
  map: "M17,16L13,12V8.82C14.16,8.4 15,7.3 15,6C15,4.34 13.66,3 12,3C10.34,3 9,4.34 9,6C9,7.3 9.84,8.4 11,8.82V12L7,16H3V21H8V17.95L12,13.75L16,17.95V21H21V16H17Z",
  status: "M13,9H11V7H13M13,17H11V11H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z",
  plus: "M19,13H13V19H11V13H5V11H11V5H13V11H19V13Z",
  save: "M15,9H5V5H15M12,19A3,3 0 0,1 9,16A3,3 0 0,1 12,13A3,3 0 0,1 15,16A3,3 0 0,1 12,19M17,3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V7L17,3Z",
  up: "M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z",
  down: "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z",
  delete: "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z",
  copy: "M19,21H8V7H19M19,5H8A2,2 0 0,0 6,7V21A2,2 0 0,0 8,23H19A2,2 0 0,0 21,21V7A2,2 0 0,0 19,5M16,1H4A2,2 0 0,0 2,3V17H4V3H16V1Z",
  code: "M8,3A2,2 0 0,0 6,5V9A2,2 0 0,1 4,11H3V13H4A2,2 0 0,1 6,15V19A2,2 0 0,0 8,21H10V19H8V14A2,2 0 0,0 6,12A2,2 0 0,0 8,10V5H10V3M16,3A2,2 0 0,1 18,5V9A2,2 0 0,0 20,11H21V13H20A2,2 0 0,0 18,15V19A2,2 0 0,1 16,21H14V19H16V14A2,2 0 0,1 18,12A2,2 0 0,1 16,10V5H14V3H16Z",
  export: "M14,2H6A2,2 0 0,0 4,4V20A2,2 0 0,0 6,22H18A2,2 0 0,0 20,20V8L14,2M12,19L8,15H10.5V12H13.5V15H16L12,19M13,9V3.5L18.5,9H13Z",
  upload: "M9,16V10H5L12,3L19,10H15V16H9M5,20V18H19V20H5Z",
  import: "M14,2H6A2,2 0 0,0 4,4V20A2,2 0 0,0 6,22H18A2,2 0 0,0 20,20V8L14,2M12,12L16,16H13.5V19H10.5V16H8L12,12M13,9V3.5L18.5,9H13Z",
  close: "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z",
  trigger: "M11,15H6L13,1V9H18L11,23V15Z",
  condition: "M12,2L1,21H23M12,6L19.53,19H4.47M11,10V14H13V10M11,16V18H13V16",
  action: "M8,5.14V19.14L19,12.14L8,5.14Z",
  entity: "M11,13.5V21.5H3V13.5H11M12,2L17.5,11H6.5L12,2M17.5,13C20,13 22,15 22,17.5C22,20 20,22 17.5,22C15,22 13,20 13,17.5C13,15 15,13 17.5,13Z",
  area: "M20 2H4C2.9 2 2 2.9 2 4V20C2 21.11 2.9 22 4 22H20C21.11 22 22 21.11 22 20V4C22 2.9 21.11 2 20 2M4 6L6 4H10.9L4 10.9V6M4 13.7L13.7 4H18.6L4 18.6V13.7M20 18L18 20H13.1L20 13.1V18M20 10.3L10.3 20H5.4L20 5.4V10.3Z",
  device: "M3 6H21V4H3C1.9 4 1 4.9 1 6V18C1 19.1 1.9 20 3 20H7V18H3V6M13 12H9V13.78C8.39 14.33 8 15.11 8 16C8 16.89 8.39 17.67 9 18.22V20H13V18.22C13.61 17.67 14 16.88 14 16S13.61 14.33 13 13.78V12M11 17.5C10.17 17.5 9.5 16.83 9.5 16S10.17 14.5 11 14.5 12.5 15.17 12.5 16 11.83 17.5 11 17.5M22 8H16C15.5 8 15 8.5 15 9V19C15 19.5 15.5 20 16 20H22C22.5 20 23 19.5 23 19V9C23 8.5 22.5 8 22 8M21 18H17V10H21V18Z",
  floor: "M12,3L2,12H5V20H19V12H22L12,3M10,8H14V18H12V10H10V8Z",
  label: "M17.63,5.84C17.27,5.33 16.67,5 16,5H5A2,2 0 0,0 3,7V17A2,2 0 0,0 5,19H16C16.67,19 17.27,18.66 17.63,18.15L22,12L17.63,5.84Z",
  stop: "M18,18H6V6H18V18Z",
  history: "M13.5,8H12V13L16.28,15.54L17,14.33L13.5,12.25V8M13,3A9,9 0 0,0 4,12H1L4.96,16.03L9,12H6A7,7 0 0,1 13,5A7,7 0 0,1 20,12A7,7 0 0,1 13,19C11.07,19 9.32,18.21 8.06,16.94L6.64,18.36C8.27,20 10.5,21 13,21A9,9 0 0,0 22,12A9,9 0 0,0 13,3",
  bond: "M10.59,13.41C11,13.8 11,14.44 10.59,14.83C10.2,15.22 9.56,15.22 9.17,14.83C7.22,12.88 7.22,9.71 9.17,7.76V7.76L12.71,4.22C14.66,2.27 17.83,2.27 19.78,4.22C21.73,6.17 21.73,9.34 19.78,11.29L18.29,12.78C18.3,11.96 18.17,11.14 17.89,10.36L18.36,9.88C19.54,8.71 19.54,6.81 18.36,5.64C17.19,4.46 15.29,4.46 14.12,5.64L10.59,9.17C9.41,10.34 9.41,12.24 10.59,13.41M13.41,9.17C13.8,8.78 14.44,8.78 14.83,9.17C16.78,11.12 16.78,14.29 14.83,16.24V16.24L11.29,19.78C9.34,21.73 6.17,21.73 4.22,19.78C2.27,17.83 2.27,14.66 4.22,12.71L5.71,11.22C5.7,12.04 5.83,12.86 6.11,13.65L5.64,14.12C4.46,15.29 4.46,17.19 5.64,18.36C6.81,19.54 8.71,19.54 9.88,18.36L13.41,14.83C14.59,13.66 14.59,11.76 13.41,10.59C13,10.2 13,9.56 13.41,9.17Z",
  run: "M8,5.14V19.14L19,12.14L8,5.14Z",
  refresh: "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z",
};
const EDITOR_TABS = { automation: "automations", pool: "pools", shape: "pools", effect: "lights", bond: "lights" };
const TABS = [
  ["automations", "Automations", MDI.robot], ["pools", "Pools", MDI.pool], ["lights", "Lights", MDI.bond], ["timeline", "Timeline", MDI.timeline],
  ["map", "Map", MDI.map], ["status", "Status", MDI.status],
];
const TYPES = {
  triggers: { state: "Entity changes state", number: "Number goes above / below", time: "Time of day", sun: "Sunrise / sunset", interval: "Repeat every", event: "Home Assistant event", startup: "When NetDaemon starts" },
  conditions: { state: "Is in a state", not_state: "Is not in a state", number: "Number is above / below", time: "Time is between", code: "C# expression" },
  actions: { service: "Perform an action", delay: "Wait", wait: "Wait until", repeat: "Repeat (loop)", if: "If / else", stop: "Stop here", code: "C# code" },
};
const SECTIONS = [
  ["triggers", "Triggers", "When any of these happens, the automation runs.", "Add trigger", MDI.trigger],
  ["conditions", "Conditions", "Optional. All of these must be true, or the run stops.", "Add condition", MDI.condition],
  ["actions", "Actions", "Done in order.", "Add action", MDI.action],
];
// What Companion can make for a blueprint's slot, the settings each kind has, and what may stand in for it.
const MADE = [["select", "A choice (select)"], ["number", "A number"], ["switch", "An on/off switch"], ["sensor", "A text to show (sensor)"]];
const MADE_FIELDS = { select: ["options", "default"], number: ["min", "max", "step", "unit", "default"], switch: ["default"], sensor: ["default"] };
const MADE_DOMAINS = { select: ["select", "input_select"], number: ["number", "input_number"], switch: ["switch", "input_boolean"], sensor: ["sensor", "input_text"] };
const TARGET_KEYS = ["entity_id", "device_id", "area_id", "floor_id", "label_id"];
const BOND_MODES = [["mirror", "Mirror: all at once"], ["wave", "Wave: one after another"], ["random", "Random delay: each at its own moment"], ["independent", "Independent: effects run separately on each"]];
const BOND_MANUAL = [["ask", "Ask (phone notification and here)"], ["apply", "Apply it to all"], ["keep", "Keep it until the bond changes"], ["snap", "Undo it (back to the bond)"], ["leave", "That light leaves the bond"]];
const CALIBRATIONS = [["ceiling", "Ceiling: as vivid as the best"], ["average", "Average"], ["floor", "Floor: as the weakest, all match"], ["none", "None: same values to all"]];
const KEEP_RULES = [["ask", "Ask which mode to keep"], ["newest", "The newest one's mode"], ["group", "The group's mode"]];
const EFFECT_LIGHTS = [["auto", "The ones that can play it (worked out from its frames)"], ["color", "Colour lights (RGB)"], ["white", "Lights with white tones"], ["any", "Every light"]];
const CAL_HUES = [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330];
const CAL_WHITES = [2700, 4000, 6000];
const CAL_LEVELS = [64, 128, 255];
const BOND_CHOICES = [["apply", "Apply to all"], ["leave", "Leave the bond"], ["undo", "Undo"], ["keep", "Keep it"]];
const BLANK = { triggers: { type: "state", target: {} }, conditions: { type: "state", target: {}, match: "any", states: [] }, actions: { type: "service", target: {} } };
const REPEATS = [["forever", "Forever, until stopped"], ["while", "While conditions hold"], ["until", "Until conditions hold"], ["count", "A number of times"]];
// Home Assistant's target value, kept with its exclusions ("Exclude target").
const cleanTarget = (x, withExclude = true) => {
  const t = {};
  for (const k of TARGET_KEYS) { const v = x?.[k]; if (v != null && (!Array.isArray(v) || v.length)) t[k] = Array.isArray(v) ? v : [v]; }
  if (withExclude && x?.exclude) { const e = cleanTarget(x.exclude, false); if (Object.keys(e).length) t.exclude = e; }
  return t;
};

const clone = (x) => JSON.parse(JSON.stringify(x ?? null));
const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
const fmtWhen = (iso) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");
const slug = (s) => (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 60);
const asDuration = (s) => (s == null || s === "" ? undefined : typeof s === "object" ? s : { hours: Math.floor(s / 3600), minutes: Math.floor((s % 3600) / 60), seconds: s % 60 });
const durationText = (d) => {
  if (d == null || d === "") return "";
  const s = typeof d === "object" ? (d.days || 0) * 86400 + (d.hours || 0) * 3600 + (d.minutes || 0) * 60 + (d.seconds || 0) : Number(d);
  if (!s) return "";
  const parts = [[Math.floor(s / 3600), "h"], [Math.floor((s % 3600) / 60), "min"], [s % 60, "s"]].filter(([n]) => n);
  return parts.map(([n, u]) => `${n} ${u}`).join(" ");
};
const timeText = (t) => (t ? String(t).slice(0, 5) : "…");

const STYLE = `
:host{display:block;height:100%;--c-surface:var(--ha-card-background,var(--card-background-color,#fff));--c-outline:var(--outline-color,var(--divider-color));--c-radius:var(--ha-card-border-radius,12px);--c-tint:color-mix(in srgb,var(--primary-text-color) 6%,transparent)}
.toolbar-icons{display:flex;align-items:center}
.alert-action{margin-top:8px}
.kv{border-top:1px solid var(--divider-color)}
.kv .row{display:flex;justify-content:space-between;gap:16px;padding:12px 16px;border-bottom:1px solid var(--divider-color)}
.kv .row:last-child{border-bottom:none}
.kv .label{color:var(--primary-text-color)}
hass-tabs-subpage{height:100%}
.content{max-width:1040px;margin:0 auto;padding:16px 16px 96px}
ha-card{display:block;margin-bottom:16px}
.card-content{padding:0 16px 16px}
.card-header{display:flex;align-items:center;gap:8px;padding:12px 16px}
.card-header h2{margin:0;font-size:var(--ha-font-size-xl,20px);font-weight:var(--ha-font-weight-normal,400);flex:1}
.intro{color:var(--secondary-text-color);padding:0 16px 12px;margin:0}
.list{display:flex;flex-direction:column;padding-bottom:8px}
.item{display:flex;align-items:center;gap:16px;padding:10px 12px 10px 16px;min-height:52px;box-sizing:border-box;cursor:pointer;outline:none}
.item:hover,.item:focus-visible{background:var(--c-tint)}
.item-icon{color:var(--secondary-text-color);flex:none}
.item-text{flex:1;min-width:0}
.item-head{font-size:16px;line-height:24px;color:var(--primary-text-color);overflow-wrap:anywhere}
.item-sub{font-size:14px;line-height:20px;color:var(--secondary-text-color);display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.item-end{flex:none;display:flex;align-items:center}
.pool-inside{margin-left:28px;border-left:2px solid var(--c-outline)}
.pool-inside>ha-button{margin:4px 0 8px 8px}
.subnav{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 16px}
.subnav button{border:1px solid var(--c-outline);background:var(--c-surface);color:var(--primary-text-color);border-radius:18px;padding:6px 14px;font:inherit;font-size:14px;font-weight:500;cursor:pointer;display:inline-flex;align-items:center;gap:6px}
.subnav button:hover{background:var(--c-tint)}
.subnav button.on{background:color-mix(in srgb,var(--primary-color) 16%,transparent);color:var(--primary-color);border-color:color-mix(in srgb,var(--primary-color) 45%,transparent)}
button.chip{border:1px solid var(--c-outline);background:transparent;cursor:pointer;font:inherit;font-size:12px;line-height:20px}
button.chip.on{background:color-mix(in srgb,var(--primary-color) 18%,transparent);color:var(--primary-color);border-color:transparent}
.chips{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.cal{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}.cal-side h3{margin:0 0 4px;font-size:14px;font-weight:500;color:var(--secondary-text-color)}
.chip{display:inline-flex;align-items:center;font-size:12px;font-weight:500;line-height:20px;padding:0 8px;border-radius:10px;background:var(--c-tint);color:var(--secondary-text-color);white-space:nowrap}
.chip.ok{background:color-mix(in srgb,var(--success-color,#43a047) 15%,transparent);color:var(--success-color,#43a047)}
.chip.warn{background:color-mix(in srgb,var(--warning-color,#ffa600) 18%,transparent);color:var(--warning-color,#ffa600)}
.chip.bad{background:color-mix(in srgb,var(--error-color,#db4437) 15%,transparent);color:var(--error-color,#db4437)}
.chip.dry{background:color-mix(in srgb,var(--primary-color) 15%,transparent);color:var(--primary-color)}
.chip.entity{font-family:var(--ha-font-family-code,monospace);font-weight:400}
.chip.conf{background:color-mix(in srgb,var(--error-color,#db4437) 15%,transparent);color:var(--error-color,#db4437)}
ha-alert{display:block;margin-bottom:16px}
.section{margin-top:24px}
.section-head{display:flex;align-items:center;gap:8px;margin:0 4px 8px}
.section-head ha-svg-icon{color:var(--secondary-text-color)}
.section-head h3{margin:0;font-size:var(--ha-font-size-l,18px);font-weight:var(--ha-font-weight-medium,500)}
.section-head p{margin:0 0 0 auto;color:var(--secondary-text-color);font-size:14px}
ha-expansion-panel.step{display:block;margin-bottom:8px;--expansion-panel-summary-padding:0 8px 0 16px;--ha-card-border-radius:var(--c-radius);background:var(--c-surface);border-radius:var(--c-radius)}
.step-body{padding:0 16px 16px}
.nested{margin:12px 0 0;padding:4px 0 0 12px;border-left:2px solid var(--c-outline)}
.nested h4{margin:4px 0 8px;font-size:14px;font-weight:var(--ha-font-weight-medium,500);color:var(--secondary-text-color)}
.step-body ha-form,.step-body ha-service-control{display:block}
.step-body ha-service-control{margin:8px -16px 0}
.hint{color:var(--secondary-text-color);font-size:12px;margin:8px 0 0}
.preview{color:var(--secondary-text-color);font-size:14px;margin:8px 0 0}
.add{margin:4px 0 0}
.empty{padding:32px 16px;text-align:center;color:var(--secondary-text-color)}
.day{color:var(--secondary-text-color);font-size:14px;font-weight:500;padding:16px 16px 4px}
.ev{display:grid;grid-template-columns:72px 1fr;gap:12px;padding:10px 16px;border-top:1px solid var(--divider-color)}
.ev.newrun{border-top:2px solid var(--divider-color)}
.ev time{color:var(--secondary-text-color);font-size:13px;font-variant-numeric:tabular-nums;padding-top:1px}
.ev .txt{overflow-wrap:anywhere;margin-top:4px}
.ev .sub{color:var(--secondary-text-color);font-size:13px;overflow-wrap:anywhere}
.members{padding:0 16px 16px}.members .count{margin:0 0 8px;color:var(--secondary-text-color)}
.rows{display:flex;flex-direction:column;gap:12px;margin-bottom:12px}
.row-box{border:1px solid var(--c-outline);border-radius:var(--c-radius);padding:4px 16px 16px}
.row-head{display:flex;align-items:center;gap:8px;margin-right:-8px}
.row-summary{flex:1;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;min-width:0}
.row-title{font-weight:var(--ha-font-weight-medium,500);overflow-wrap:anywhere}
.row-count{color:var(--secondary-text-color);font-size:14px}
.kv .value{color:var(--secondary-text-color);text-align:end;overflow-wrap:anywhere}
.actions{display:flex;gap:8px;flex-wrap:wrap;padding:8px 16px 16px;border-top:1px solid var(--divider-color)}
.log{background:var(--c-tint);border-radius:8px;margin:0 16px 16px;padding:10px 12px;max-height:60vh;overflow:auto;font:12px/1.55 var(--ha-font-family-code,monospace);white-space:pre-wrap;overflow-wrap:anywhere}
.log .e{color:var(--error-color)}.log .w{color:var(--warning-color)}.log .t{color:var(--primary-color)}
pre.code{background:var(--c-tint);color:var(--primary-text-color);border-radius:8px;padding:12px;overflow:auto;max-height:50vh;font:12px/1.5 var(--ha-font-family-code,monospace);margin:8px 0 16px;white-space:pre}
.filters{padding:16px 16px 0}
`;

class CompanionPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._editing = null; // {kind, item, originalId, problems}
    // Dialogs that Back closes, and an address for every page (tabs included), from ha-panel-kit.
    this._dialogs = createDialogs({ root: this.shadowRoot, closeIcon: MDI.close, key: "companion" });
    this._router = createRouter({ route: () => this._route, root: this.shadowRoot, defaultPrefix: "/companion",
      tabs: TABS.map(([t]) => t), dialogs: this._dialogs, key: "companion" });
    this._router.captureTabs();
    // The calibration pair list and its empty picker share one address: Back between them redraws.
    this._onPop = () => {
      if (this._route?.path === "/lights/calibration" && location.pathname === this._route.prefix + this._route.path) this.route = this._route;
    };
    this._pools = [];
    this._live = new Set(); // elements that need .hass updates
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    for (const e of this._live) if (e.isConnected) e.hass = hass; else this._live.delete(e);
    if (first) this._start();
  }
  get hass() { return this._hass; }
  set narrow(n) { const changed = this._narrow !== n; this._narrow = n; if (changed && this._ready) this._render(); }
  set route(r) {
    this._route = r;
    if (!this._ready) return;
    const path = r?.path || "/";
    // The pair list and the empty picker share a URL.
    const picker = path === "/lights/calibration" && !!history.state?.companionPicker;
    if (path === this._path && picker === this._picker) return; // same URL when a dialog closes
    this._dismissModal();
    this._path = path;
    this._picker = picker;
    this._leaveCalibration();
    this._editing = this._pendingItem = null;
    const [tab, kind, key, other] = path.split("/").filter(Boolean);
    this._tab = TABS.some(([t]) => t === tab) ? tab : "automations";
    this._lightsSub = kind === "effect" ? "effects" : ["effects", "settings", "calibration"].includes(kind) ? kind : "lights";
    try {
      if (tab === "lights" && kind === "calibration" && (picker || (key && other))) {
        const a = picker ? history.state.companionPicker.a : decodeURIComponent(key);
        const b = picker ? history.state.companionPicker.b : decodeURIComponent(other);
        this._editing = { kind: "calibrate", originalId: null, problems: [], item: {}, a, b, step: "color", i: 0, pair: { color: [], bright: [], white: [] }, A: null, B: null };
        if (!picker) this._pendingItem = { kind: "calibrate" };
      } else if (key && EDITOR_TABS[kind] === tab) {
        if (key === "new") this._editing = { kind, originalId: null, problems: [], item: this._draft || this._blank(kind) };
        else this._pendingItem = { kind, id: decodeURIComponent(key) };
      }
    } catch (e) {
      if (e instanceof URIError) return this._navigate("/" + this._tab, true);
      throw e;
    }
    this._draft = null;
    this._render();
  }
  set panel(p) { this._panel = p; }

  _navigate(path, replace = false, picker = false) {
    this._router.navigate(path, { replace, state: { companionPicker: picker } });
    // HA may skip its route callback when only history state changed.
    if (path === this._route?.path && !!picker !== this._picker) this.route = this._route;
  }

  _parent() {
    return this._tab === "lights" ? "/lights/" + this._lightsSub : "/" + this._tab;
  }

  _ownsPage() { return this._router.ownsPage(); }
  _close() { this._router.back(this._parent()); }

  _itemPath(kind, id) {
    // Keep an actual id of "new" distinct from an unsaved item.
    return "/" + EDITOR_TABS[kind] + "/" + kind + "/" + (id === "new" ? "%6Eew" : encodeURIComponent(id));
  }
  _open(kind, id) { this._navigate(this._itemPath(kind, id)); }
  _new(kind, draft) {
    this._draft = draft;
    this._navigate("/" + EDITOR_TABS[kind] + "/" + kind + "/new");
  }
  _saved(ed, id) {
    if (this._editing !== ed || ed.originalId === id) return;
    // Keep the live editor (including scroll and expanded steps) on a save.
    this._path = this._itemPath(ed.kind, id);
    this._navigate(this._path, true);
  }

  async _start() {
    this.shadowRoot.append(el("style", { text: KIT_STYLE + STYLE }));
    this._root = el("div", { style: "height:100%" });
    this.shadowRoot.append(this._root);
    try { await loadHaElements(); } catch (e) { console.warn("Companion: could not preload Home Assistant controls", e); }
    await this._loadPools();
    try { this._labels = Object.fromEntries((await this.ws({ type: "config/label_registry/list" })).map((l) => [l.label_id, l])); } catch { this._labels = {}; }
    this._ready = true;
    this.route = this._route;
    this._startTimer();
    try {
      this._unsubBonds = await this._hass.connection.subscribeEvents(() => this._bondsUpdated(), "companion_bonds_updated");
    } catch { /* older Home Assistant: the Bonds tab refreshes when opened */ }
  }
  // Every 20 s refresh the notices at the top (NetDaemon state, pending changes); the page itself is only
  // rebuilt on the Status tab, so nothing you are looking at or editing jumps.
  _startTimer() {
    if (this._timer) return;
    this._timer = setInterval(() => {
      if (this._modalEl) return;
      if (!this._editing && this._tab === "status") this._renderBody(); else this._refreshBanners();
    }, 20000);
  }
  disconnectedCallback() {
    clearInterval(this._timer); this._timer = null;
    window.removeEventListener("popstate", this._onPop);
    this._dialogs.disconnect();
  }
  connectedCallback() {
    this._dialogs.connect();
    window.addEventListener("popstate", this._onPop);
    if (this._ready) this._startTimer();
    if (this._waiting) this._waitForHa();
  }

  // Home Assistant rejects with plain objects, {code, message} or (connection lost) {error: {code, message}}:
  // turned into real errors here, so every message shown has its text.
  async ws(msg) {
    try { return await this._hass.callWS(msg); } catch (e) {
      const x = e?.error || e;
      throw Object.assign(new Error(x?.message || (typeof x === "string" ? x : `Home Assistant did not answer (${x?.code ?? "no reason given"}).`)), { code: x?.code });
    }
  }
  // Home Assistant is restarting: the connection is gone (3), or Companion is not loaded yet (unknown_command).
  _haRestarting(e) {
    return this._hass.connected === false || e?.code === 3 || e?.code === "unknown_command" || !["RUNNING", undefined].includes(this._hass.config?.state);
  }
  async _readPools() {
    const [pools, shapes] = await Promise.all(["pool", "shape"].map((kind) => this.ws({ type: "companion/list", kind })));
    this._pools = pools;
    this._shapes = shapes;
  }
  // Keeps the pools it already has when Home Assistant does not answer.
  async _loadPools() { try { await this._readPools(); } catch { /* the page shows why, and tries again */ } }
  // Draws the page again as soon as Companion answers.
  _waitForHa() {
    clearTimeout(this._retry);
    this._waiting = true;
    this._retry = setTimeout(async () => {
      if (!this.isConnected) return; // connectedCallback continues
      try { await this._readPools(); } catch { if (this._waiting) this._waitForHa(); return; }
      if (this._waiting) this._renderBody();
    }, 2000);
  }
  _shape(id) { return (this._shapes || []).find((x) => x.id === id); }
  // The blueprint of the pools a "same type" pool holds (its first pool's blueprint).
  _membersShape(p) {
    if (!p?.same_type) return null;
    for (const r of p.include || []) {
      if (r.target?.entity_id?.length) return null;
      const first = r.target?.pool_id?.[0];
      if (first) return this._pools.find((x) => x.id === first)?.shape || null;
    }
    return null;
  }
  // Pools an automation can run For each: a pool made from a blueprint (runs for itself) or a pool of such pools.
  _forEachOptions() {
    return this._pools.filter((p) => !p.broken && this._shape(p.shape || this._membersShape(p)))
      .map((p) => ({ value: p.id, label: p.shape ? `${p.name} (a ${this._shape(p.shape).name})` : `Each in ${p.name} (${this._shape(this._membersShape(p)).name} pools)` }));
  }
  _slotsFor(poolId) {
    const p = this._pools.find((x) => x.id === poolId);
    const sh = p && this._shape(p.shape || this._membersShape(p));
    return sh ? sh.slots : [];
  }
  _live_(e) { this._live.add(e); return e; }
  _toast(message) { toast(this, message); }

  // ---------------------------------------------------------------- page frame (HA's own tabbed page)
  _render() {
    const ed = this._editing;
    const prefix = this._route?.prefix || "/companion";
    const page = this._live_(el("hass-tabs-subpage", {
      ".hass": this._hass, ".narrow": !!this._narrow, ".route": this._route || { prefix, path: "/" + this._tab },
      ".tabs": TABS.map(([path, name, iconPath]) => ({ path: `${prefix}/${path}`, name, iconPath })),
      ".mainPage": !ed, ".backCallback": ed ? () => this._close() : undefined,
    }));
    this._toolbarEl = el("div", { slot: "toolbar-icon", class: "toolbar-icons" }, this._toolbarIcons());
    page.append(this._toolbarEl);
    this._body = el("div", { class: "content" });
    page.append(this._body);
    const fab = this._fab();
    if (fab) page.append(fab);
    this._root.replaceChildren(page);
    this._renderBody();
  }

  _toolbarIcons() {
    const icon = (path, label, onclick) => el("ha-icon-button", { ".path": path, ".label": label, title: label, onclick });
    const ed = this._editing;
    const hist = ed?.originalId && ["automation", "pool", "shape"].includes(ed.kind) ? [icon(MDI.history, "Earlier versions", () => this._historyDialog(ed.kind, ed.originalId))] : [];
    if (ed?.kind === "automation") return [
      ...(ed.originalId ? [icon(MDI.run, "Run now (conditions still apply)", () => this._command("run", ed.originalId)), icon(MDI.stop, "Stop what it is doing now", () => this._command("stop", ed.originalId))] : []),
      icon(MDI.code, "Preview", () => this._preview("automation", ed.item)), ...hist,
      ...(ed.originalId ? [icon(MDI.export, "Export", () => this._export("automation", ed.originalId)), icon(MDI.copy, "Duplicate", () => this._duplicate()), icon(MDI.delete, "Delete", () => this._delete("automation", ed.originalId, ed.item.name))] : [])];
    if (ed?.kind === "shape") return ed.originalId ? [...hist, icon(MDI.export, "Export", () => this._export("shape", ed.originalId)), icon(MDI.delete, "Delete", () => this._delete("shape", ed.originalId, ed.item.name))] : [];
    if (ed?.kind === "bond" && ed.originalId) return [icon(MDI.delete, "Unbond all", () => this._delete("bond", ed.originalId, "this bond"))];
    if (ed?.kind === "effect") return ed.originalId ? [icon(MDI.delete, "Delete", () => this._delete("effect", ed.originalId, ed.item.name))] : [];
    if (ed?.kind === "pool") return ed.originalId ? [...hist, icon(MDI.export, "Export", () => this._export("pool", ed.originalId)), icon(MDI.delete, "Delete", () => this._delete("pool", ed.originalId, ed.item.name))] : [];
    if (this._tab === "automations" || this._tab === "pools") return [icon(MDI.import, "Import", () => this._importDialog())];
    if (this._tab === "timeline" || this._tab === "status") return [icon(MDI.refresh, "Refresh", () => this._renderBody())];
    return [];
  }

  _fab() {
    if (this._editing && ["bond", "calibrate"].includes(this._editing.kind)) return null;  // these change right away
    if (this._editing) return fab("Save", MDI.save, () => this._save().catch((e) => this._toast(this._haRestarting(e) ? "Not saved: Home Assistant is restarting. Your changes are still here; save again in a moment." : `Not saved: ${e.message}`)));
    if (this._tab === "automations") return fab("New automation", MDI.plus, () => this._newAutomation());
    if (this._tab === "pools") return fab("New pool", MDI.plus, () => this._newPool());
    if (this._tab === "lights") {
      const sub = this._lightsSub || "lights";
      if (sub === "effects") return fab("New effect", MDI.plus, () => this._newEffect());
      if (sub === "calibration") return fab("Calibrate", MDI.plus, () => this._openCalibration());
      if (sub === "settings") return null;
      return fab("Bond", MDI.plus, () => this._newBondDialog());
    }
    return null;
  }

  async _renderBody() {
    const body = this._body;
    clearTimeout(this._retry);
    this._waiting = false;
    this._bannerBox = el("div");
    const view = this._view = el("div");
    body.replaceChildren(this._bannerBox, view);
    this._refreshBanners();
    try {
      if (this._pendingItem) return await this._loadItem(view);
      if (this._editing?.kind === "automation") this._automationEditor(view);
      else if (this._editing?.kind === "pool") this._poolEditor(view);
      else if (this._editing?.kind === "bond") await this._bondEditor(view);
      else if (this._editing?.kind === "shape") this._shapeEditor(view);
      else if (this._editing?.kind === "effect") this._effectEditor(view);
      else if (this._editing?.kind === "calibrate") this._calibrationEditor(view);
      else if (this._tab === "automations") await this._automationList(view);
      else if (this._tab === "pools") await this._poolList(view);
      else if (this._tab === "lights") await this._lightsPage(view);
      else if (this._tab === "timeline") await this._timeline(view);
      else if (this._tab === "map") await this._map(view);
      else if (this._tab === "status") await this._status(view);
    } catch (e) {
      if (this._view !== view) return; // a newer draw has replaced this one
      if (this._pendingItem && e.code === "not_found") return this._navigate("/" + this._tab, true);
      if (this._haRestarting(e)) {
        view.replaceChildren(this._alert("info", "Home Assistant is restarting. This page comes back by itself."));
        this._waitForHa();
      } else view.replaceChildren(this._alert("error", `Something went wrong: ${e.message || e}`));
    }
  }

  _alert(type, text, action) {
    // The button goes under the text: in the alert's narrow action slot a longer label wraps badly.
    return el("ha-alert", { "alert-type": type }, text, action ? el("div", { class: "alert-action" }, el("ha-button", { size: "small", onclick: action[1] }, action[0])) : null);
  }

  async _refreshBanners() {
    const box = this._bannerBox;
    if (!box) return;
    let nd, log, pend;
    try {
      [nd, log, pend] = await Promise.all([this.ws({ type: "companion/netdaemon" }), this.ws({ type: "companion/netdaemon/log" }), this.ws({ type: "companion/pending" })]);
    } catch { return; }
    this._pending = pend.pending || [];
    const out = [];
    const restarting = this._restartingUntil && Date.now() < this._restartingUntil;
    if (restarting) out.push(this._alert("info", "NetDaemon is restarting with your changes. Your automations are back in a few seconds; any problem shows up here."));
    if (nd.available === false) out.push(this._alert("info", nd.message));
    else if (!nd.found) out.push(this._alert("warning", "NetDaemon is not installed. Add the repository https://github.com/net-daemon/homeassistant-addon in the add-on store and install “NetDaemon V6 (.NET 10)”."));
    else if (!nd.configured) out.push(this._alert("warning", `NetDaemon looks in ${nd.folder || "?"}${nd.assembly ? " and uses " + nd.assembly : ""}, so it does not run your automations.`, ["Point NetDaemon here", () => this._ndAction("configure")]));
    else if (nd.state !== "started" && !restarting) out.push(this._alert("warning", "NetDaemon is stopped, so your automations are not running.", ["Start", () => this._ndAction("start")]));
    if (this._pending.length) {
      const n = this._pending.length;
      out.push(this._alert("info", `${n} saved change${n === 1 ? " is" : "s are"} not running yet: ${this._pending.slice(0, 3).map((c) => `${c.what} (${c.change})`).join(", ")}${n > 3 ? ` and ${n - 3} more` : ""}.`,
        ["Review and apply…", () => this._applyDialog()]));
    }
    if (this._tab !== "lights" && this._editing?.kind !== "bond") {
      try { out.push(...this._questionAlerts((await this.ws({ type: "companion/lights" })).bonds)); } catch { /* no bonds */ }
    }
    if (log?.compile_error && !restarting) out.push(el("ha-alert", { "alert-type": "error", title: "NetDaemon could not compile your automations, so none of them run" }, "Usually a C# block has a mistake:", el("pre", { class: "code", text: log.compile_error })));
    box.replaceChildren(...out);
  }
  async _ndAction(action, confirmed = false) {
    if (!confirmed && action !== "start") {
      const text = action === "configure"
        ? "NetDaemon's app folder is set to Companion's folder, your saved automations (including pending changes) are written there, and NetDaemon restarts. Apps NetDaemon ran from its old folder stop."
        : "All your Companion automations stop for a few seconds, and timers that were running start over.";
      this._modal(action === "configure" ? "Point NetDaemon here?" : "Restart NetDaemon?", el("p", { text }),
        el("div", { class: "buttons" }, el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Cancel"),
          el("ha-button", { onclick: () => { this._closeModal(); this._ndAction(action, true); } }, action === "configure" ? "Point and restart" : "Restart")));
      return;
    }
    const r = await this.ws({ type: "companion/netdaemon/action", action });
    this._toast(r.message);
    if (r.ok && action !== "start") this._watchRestart(); else setTimeout(() => this._refreshBanners(), 4000);
    if (this._tab === "status" && !this._editing) setTimeout(() => this._renderBody(), 4000);
  }
  // While NetDaemon restarts, check the notices every few seconds (compile errors show up as soon as they happen).
  _watchRestart() {
    this._restartingUntil = Date.now() + 20000;
    clearInterval(this._restartWatch);
    let ticks = 0;
    this._refreshBanners();
    this._restartWatch = setInterval(() => { this._refreshBanners(); if (++ticks >= 12) clearInterval(this._restartWatch); }, 4000);
  }

  // Shows what is pending and asks before restarting NetDaemon.
  async _applyDialog() {
    const { pending } = await this.ws({ type: "companion/pending" });
    const restart = pending.some((c) => c.restart);
    if (!pending.length) { this._toast("Nothing to apply: NetDaemon already runs your saved automations."); this._refreshBanners(); return; }
    const go = el("ha-button", { onclick: async () => {
      go.disabled = true;
      const r = await this.ws({ type: "companion/apply" });
      this._closeModal();
      if (r.error) { this._toast(`Could not apply: ${r.error}`); return; }
      this._toast(r.restart ? r.restart.message : r.needs_restart ? "Applied. NetDaemon compiles the changes when it starts." : "Applied. NetDaemon picks them up within a few seconds.");
      if (r.restart?.ok) this._watchRestart(); else this._refreshBanners();
      if (this._tab === "status" && !this._editing) this._renderBody();
    } }, restart ? "Apply and restart NetDaemon" : "Apply");
    this._modal("Apply changes?",
      el("p", { text: "These saved changes are not running yet:" }),
      el("div", { class: "kv" }, pending.map((c) => el("div", { class: "row" }, el("span", { class: "label", text: c.what }), el("span", { class: "value", text: c.change })))),
      el("p", { class: "hint", text: restart
        ? `${pending.some((c) => c.what === "Companion update") ? "Companion was updated" : "Some of this is new C#"}, so NetDaemon restarts to compile it: all your Companion automations stop for a few seconds, and timers that were running (like “stays on for 10 minutes”) start over. Other changes later apply without a restart.`
        : "No restart needed: NetDaemon picks these up within a few seconds. Only the automations that changed start over." }),
      el("div", { class: "buttons" },
        el("ha-button", { appearance: "plain", variant: "danger", onclick: async () => {
          const r = await this.ws({ type: "companion/discard" });
          this._closeModal();
          await this._loadPools();
          this._toast(r.changed.length ? `Discarded: ${r.changed.length} file(s) are back as last applied (the discarded versions are in their history).` : "Nothing to discard.");
          if (this._editing && this._editing.originalId) this._reloadItem(); else this._renderBody();
        } }, "Discard them"),
        el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Not now"), go));
  }

  // ---------------------------------------------------------------- forms
  _form(schema, data, onChange, opts = {}) {
    const f = this._live_(el("ha-form", {
      ".hass": this._hass, ".data": data, ".schema": schema,
      ".computeLabel": (s) => s.label ?? s.name, ".computeHelper": (s) => s.helper,
    }));
    f.addEventListener("value-changed", (ev) => { ev.stopPropagation(); f.data = ev.detail.value; onChange(ev.detail.value); });
    return f;
  }
  // A clickable list row in the style of Home Assistant's lists (drawn here: HA renames its list elements).
  _item({ icon, head, sub, end, onclick }) {
    return el("div", { class: "item", role: "button", tabindex: 0, onclick, onkeydown: (e) => { if (e.key === "Enter" && e.target === e.currentTarget) onclick(); } },
      el("ha-svg-icon", { class: "item-icon", ".path": icon }),
      el("div", { class: "item-text" }, el("div", { class: "item-head", text: head }), el("div", { class: "item-sub" }, sub)),
      end ? el("div", { class: "item-end", onclick: (e) => e.stopPropagation() }, end) : null);
  }
  _name(id) {
    const w = id?.startsWith("light.") ? Object.values(this._hass.states).find((s) => s.attributes?.original === id) : null;
    return String((w || this._hass.states[id])?.attributes?.friendly_name || id).trim();
  }
  _poolOptions(exclude) { return this._pools.filter((p) => !p.broken && p.id !== exclude).map((p) => ({ value: p.id, label: p.name })); }

  // Human description of a target, e.g. "Living room (area), Porch light, pool Downstairs".
  _targetText(t) {
    if (!t) return "…";
    const h = this._hass;
    const parts = [
      ...(t.entity_id || []).map((id) => this._name(id)),
      ...(t.area_id || []).map((id) => `${h.areas?.[id]?.name || id} (area)`),
      ...(t.device_id || []).map((id) => `${h.devices?.[id]?.name_by_user || h.devices?.[id]?.name || id} (device)`),
      ...(t.floor_id || []).map((id) => `${h.floors?.[id]?.name || id} (floor)`),
      ...(t.label_id || []).map((id) => `${this._labels?.[id]?.name || id} (label)`),
      ...(t.pool_id || []).map((id) => `${this._pools.find((p) => p.id === id)?.name || id} (pool)`),
      ...(t.slot_id || []).map((id) => `its ${id}`),
    ];
    return parts.length ? (parts.length > 3 ? `${parts.slice(0, 3).join(", ")} +${parts.length - 3}` : parts.join(", ")) : "…";
  }

  // Live preview of what a target covers, from Home Assistant's registries (mirrors the runtime).
  // path: the pools being resolved around it, so a pool that contains itself stops there.
  _resolve(target, path = new Set()) {
    const h = this._hass, out = new Set(target.entity_id || []);
    const areaOf = (e) => e.area_id || h.devices?.[e.device_id]?.area_id;
    for (const [id, e] of Object.entries(h.entities || {})) {
      // Like Home Assistant: an area, device, floor or label leaves out settings, diagnostic and hidden entities.
      if (e.entity_category || e.hidden) continue;
      const area = areaOf(e);
      const labels = [...(e.labels || []), ...(h.devices?.[e.device_id]?.labels || [])];
      if ((area && target.area_id?.includes(area)) || (e.device_id && target.device_id?.includes(e.device_id)) ||
          (area && target.floor_id?.includes(h.areas?.[area]?.floor_id)) || labels.some((l) => target.label_id?.includes(l))) out.add(id);
    }
    for (const pid of target.pool_id || []) {
      const pool = this._pools.find((p) => p.id === pid);
      if (!pool || pool.broken || path.has(pid)) continue;
      path.add(pid);
      this._resolvePool(pool, path).forEach((x) => out.add(x));
      path.delete(pid);
    }
    return [...out].sort();
  }
  _resolveRow(row, path = new Set()) {
    return this._resolve(row.target || {}, path).filter((x) => !row.only?.length || row.only.includes(x.split(".")[0]));
  }
  // A pool is what its "include" rows cover minus what its "exclude" rows cover.
  _resolvePool(pool, path = new Set()) {
    const known = this._pools.find((x) => x.id === pool.id);
    // The entities Companion makes for it count too, unless the pool names its own.
    const slots = Object.values({ ...(known?.shape === pool.shape ? known?.linked : null), ...pool.slots }).filter(Boolean);
    const slotRow = slots.length ? [{ target: { entity_id: slots.filter((v) => !v.startsWith("pool:")), pool_id: slots.filter((v) => v.startsWith("pool:")).map((v) => v.slice(5)) } }] : [];
    const rows = (key) => new Set([...(key === "include" ? slotRow : []), ...(pool[key] || [])].flatMap((r) => this._resolveRow(r, path)));
    const left = rows("exclude");
    return [...rows("include")].filter((x) => !left.has(x)).sort();
  }
  _previewText(t) {
    const ids = this._resolve(t || {});
    return ids.length ? `Right now: ${ids.slice(0, 6).map((id) => this._name(id)).join(", ")}${ids.length > 6 ? ` and ${ids.length - 6} more` : ""}` : "Covers nothing yet.";
  }

  // Step <-> form data: the form has Home Assistant's target (without pools) and a separate pools list.
  static _toForm(step) {
    const d = clone(step);
    const t = d.target || {};
    d.pools = t.pool_id || [];
    d.slots = t.slot_id || [];
    d.target = cleanTarget(t);
    for (const k of ["for", "every", "seconds", "timeout"]) if (d[k] != null && typeof d[k] !== "object") d[k] = asDuration(d[k]);
    if (d.type === "sun" && d.offset != null) d.offset = d.offset / 60; // stored in seconds, shown in minutes
    return d;
  }
  static _fromForm(d) {
    const s = clone(d);
    const t = cleanTarget(s.target);
    if (s.pools?.length) t.pool_id = s.pools;
    if (s.slots?.length) t.slot_id = s.slots;
    delete s.pools;
    delete s.slots;
    s.target = t;
    return s;
  }

  _stepSchema(key, step) {
    const fields = this._stepFields(key, step);
    // Every trigger can have a name, so one automation with several triggers knows which one started it.
    return key === "triggers" ? [...fields, { name: "id", label: "Name (optional)", helper: "C# sees it as run.Trigger, e.g. if (run.Trigger == \"idle\"). The Timeline shows it too.", selector: { text: {} } }] : fields;
  }
  _stepFields(key, step) {
    const type = { name: "type", label: "Type", required: true, selector: { select: { mode: "dropdown", options: Object.entries(TYPES[key]).map(([value, label]) => ({ value, label })) } } };
    const t = step.type;
    const slotList = this._slotsFor(this._editing?.item?.for_each);
    const target = [
      ...(slotList.length ? [{ name: "slots", label: "Its slots (for each member)", selector: { select: { multiple: true, mode: "dropdown", options: slotList.map((x) => ({ value: x.name, label: x.label || x.name })) } } }] : []),
      { name: "target", label: "Entities, areas, devices or labels", selector: { target: {} } },
      ...(this._pools.length ? [{ name: "pools", label: "Pools", selector: { select: { multiple: true, mode: "dropdown", options: this._poolOptions() } } }] : [])];
    const single = step.target?.entity_id?.length === 1 && !TARGET_KEYS.slice(1).some((k) => step.target[k]?.length) && !step.target.pool_id?.length ? step.target.entity_id[0] : null;
    const stateSel = single ? { state: { entity_id: single } } : { text: {} };
    const states = single ? (() => { const st = this._hass.states[single]; const opts = new Set([st?.state, ...(st?.attributes?.options || []), "on", "off"].filter(Boolean)); return [...opts].map((v) => ({ value: v, label: v })); })() : [];
    const range = { type: "grid", name: "", schema: [{ name: "above", label: "Above", selector: { number: { mode: "box", step: "any" } } }, { name: "below", label: "Below", selector: { number: { mode: "box", step: "any" } } }] };
    const match = { name: "match", label: "Must match", required: true, selector: { select: { mode: "dropdown", options: [{ value: "any", label: "Any of them" }, { value: "all", label: "All of them" }] } } };
    const code = (label, helper) => [{ name: "label", label: "Description", selector: { text: {} } }, { name: "code", label, helper, selector: { text: { multiline: true } } }];
    if (key === "triggers") {
      if (t === "state") return [type, ...target, { name: "attribute", label: "Attribute (optional)", helper: "Watch an attribute instead of the state, e.g. source or brightness.", selector: { text: {} } }, { type: "grid", name: "", schema: [{ name: "from", label: "From (optional)", selector: step.attribute ? { text: {} } : stateSel }, { name: "to", label: "To (optional)", selector: step.attribute ? { text: {} } : stateSel }] }, { name: "for", label: "And stays like that for (optional)", selector: { duration: {} } }, { name: "on_return", label: "Also when it comes back", helper: "Also starts when it comes back from “unavailable” the same as it left, e.g. a laptop that was on battery, was off for hours and is still on battery.", selector: { boolean: {} } }];
      if (t === "sun") return [type, { name: "event", label: "At", required: true, selector: { select: { mode: "dropdown", options: [{ value: "sunrise", label: "Sunrise" }, { value: "sunset", label: "Sunset" }] } } }, { name: "offset", label: "Offset in minutes (optional)", helper: "Negative is before: -30 is half an hour before.", selector: { number: { mode: "box", step: 1 } } }];
      if (t === "event") return [type, { name: "event_type", label: "Event type", required: true, helper: "E.g. zha_event, mobile_app_notification_action, or your own.", selector: { text: {} } }, { name: "data", label: "Only when its data has (optional)", selector: { object: {} } }];
      if (t === "number") return [type, ...target, range, { name: "for", label: "For at least (optional)", selector: { duration: {} } }];
      if (t === "time") return [type, { name: "at", label: "At", selector: { time: {} } }];
      if (t === "interval") return [type, { name: "every", label: "Every", selector: { duration: {} } }];
      return [type];
    }
    if (key === "conditions") {
      if (t === "state" || t === "not_state") return [type, ...target, match, { name: "states", label: t === "state" ? "State is one of" : "State is none of", selector: { select: { multiple: true, custom_value: true, mode: "dropdown", options: states } } }];
      if (t === "number") return [type, ...target, match, range];
      if (t === "time") return [type, { type: "grid", name: "", schema: [{ name: "after", label: "After", selector: { time: {} } }, { name: "before", label: "Before", selector: { time: {} } }] }];
      if (t === "code") return [type, ...code("C# expression, true or false", "Example: DateTime.Now.DayOfWeek is DayOfWeek.Saturday or DayOfWeek.Sunday")];
      return [type];
    }
    if (t === "delay") return [type, { name: "seconds", label: "Wait for", selector: { duration: {} } }];
    if (t === "wait") return [type, { name: "timeout", label: "At most (optional)", selector: { duration: {} } }, { name: "continue_on_timeout", label: "Go on with the next steps if it times out", helper: "Otherwise the run stops when the time is up.", selector: { boolean: {} } }];
    if (t === "stop") return [type, { name: "reason", label: "Why (shown in the Timeline)", selector: { text: {} } }];
    if (t === "repeat") return [type, { name: "repeat", label: "Repeat", required: true, selector: { select: { mode: "dropdown", options: REPEATS.map(([value, label]) => ({ value, label })) } } },
      ...(step.repeat === "count" ? [{ name: "count", label: "Times", required: true, selector: { number: { mode: "box", min: 1, step: 1 } } }] : [])];
    if (t === "code") return [type, ...code("C# statements", "Available: run (State, Number, Pool, Service, Trace), Ha (NetDaemon) and Pools.Entities(\"id\").")];
    return [type];
  }

  _stepSummary(key, s) {
    const text = this._stepText(key, s);
    return key === "triggers" && s.id ? `${s.id}: ${text}` : text;
  }
  _stepText(key, s) {
    const t = s.type, tt = this._targetText(s.target);
    const range = [s.above != null && s.above !== "" ? `above ${s.above}` : "", s.below != null && s.below !== "" ? `below ${s.below}` : ""].filter(Boolean).join(" and ");
    const forText = durationText(s.for) ? ` for ${durationText(s.for)}` : "";
    const all = s.match === "all" ? "all of" : "any of";
    if (key === "triggers") return {
      state: `When ${tt}${s.attribute ? `'s ${s.attribute}` : ""} changes${s.from ? ` from ${s.from}` : ""}${s.to ? ` to ${s.to}` : ""}${forText}${s.on_return ? ", or comes back" : ""}`,
      number: `When ${tt} goes ${range || "…"}${forText}`,
      time: `At ${timeText(s.at)}`, interval: `Every ${durationText(s.every) || "…"}`, startup: "When NetDaemon starts",
      sun: `At ${s.event || "sunset"}${s.offset ? ` (${Math.abs(s.offset) / 60} min ${s.offset < 0 ? "before" : "after"})` : ""}`,
      event: `When the event ${s.event_type || "…"} happens`,
    }[t] || "Trigger";
    if (key === "conditions") return {
      state: `If ${all} ${tt} is ${(s.states || []).join(" or ") || "…"}`, not_state: `If ${all} ${tt} is not ${(s.states || []).join(" or ") || "…"}`,
      number: `If ${all} ${tt} is ${range || "…"}`, time: `If the time is between ${timeText(s.after)} and ${timeText(s.before)}`, code: s.label || "C# expression",
    }[t] || "Condition";
    if (t === "service") {
      const [domain, name] = (s.service || "").split(".");
      const human = (x) => (x || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
      const title = !s.service ? "Choose an action" : `${human(domain)}: ${this._hass.services?.[domain]?.[name]?.name || human(name)}`;
      return `${title}${TARGET_KEYS.some((k) => s.target?.[k]?.length) || s.target?.pool_id?.length || s.target?.slot_id?.length ? ` on ${tt}` : ""}`;
    }
    if (t === "delay") return `Wait ${durationText(s.seconds) || "…"}`;
    const n = (x) => `${(x || []).length} step${(x || []).length === 1 ? "" : "s"}`;
    if (t === "wait") return `Wait until ${(s.conditions || []).map((c) => this._stepSummary("conditions", c).replace(/^If /, "")).join(" and ") || "…"}${durationText(s.timeout) ? ` (at most ${durationText(s.timeout)})` : ""}`;
    if (t === "stop") return `Stop here${s.reason ? `: ${s.reason}` : ""}`;
    if (t === "repeat") return { forever: "Repeat forever", while: "Repeat while…", until: "Repeat until…", count: `Repeat ${s.count || "…"} times` }[s.repeat || "forever"] + ` (${n(s.actions)})`;
    if (t === "if") return `If ${(s.conditions || []).length ? (s.conditions || []).map((c) => this._stepSummary("conditions", c).replace(/^If /, "")).join(" and ") : "…"}: ${n(s.actions)}, else ${n(s.else)}`;
    return s.label || "C# code";
  }

  // ---------------------------------------------------------------- automations
  async _automationList(view) {
    const list = await this.ws({ type: "companion/list", kind: "automation" });
    const liveBoxes = {};
    const items = list.map((a) => {
      const on = a.switch && this._hass.states[a.switch] ? this._hass.states[a.switch].state === "on" : !!a.enabled;
      const sw = el("ha-switch", { ".checked": on && !a.broken, ".disabled": !!a.broken, title: a.enabled ? "Enabled" : "Disabled", onclick: (e) => e.stopPropagation() });
      sw.addEventListener("change", (e) => this._setEnabled(a, e.target.checked));
      const chips = [];
      if (a.broken) chips.push(el("span", { class: "chip bad", text: "cannot read file" }));
      if (a.dry_run) chips.push(el("span", { class: "chip dry", text: "dry run" }));
      if (a.problems?.length) chips.push(el("span", { class: "chip bad", text: `${a.problems.length} problem${a.problems.length > 1 ? "s" : ""}` }));
      liveBoxes[a.id] = el("span", { class: "chips" });
      return this._item({ icon: MDI.robot, head: a.name, end: sw, onclick: () => this._open("automation", a.id),
        sub: [chips, liveBoxes[a.id], a.broken ? null : `${a.triggers} trigger${a.triggers === 1 ? "" : "s"} · ${a.conditions} condition${a.conditions === 1 ? "" : "s"} · ${a.actions} action${a.actions === 1 ? "" : "s"}`] });
    });
    view.replaceChildren(el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: "Automations" })),
      (this._watchLive(liveBoxes), items.length) ? el("div", { class: "list" }, items) : el("div", { class: "empty", text: "No automations yet. Create one with “New automation”, or import a file." })));
  }
  // What each automation is doing right now (from NetDaemon's status file), refreshed every few seconds.
  _watchLive(boxes) {
    clearInterval(this._liveTimer);
    const draw = async () => {
      if (!Object.values(boxes).some((b) => b.isConnected)) { clearInterval(this._liveTimer); return; }
      let live; try { live = await this.ws({ type: "companion/live" }); } catch { return; }
      const by = {};
      for (const x of live.automations || []) {
        const id = x.id.split("__")[0], member = x.id.includes("__") ? x.name.split(" · ").pop() + ": " : "";
        (by[id] = by[id] || { paused: false, activity: [] }).paused ||= x.paused;
        by[id].activity.push(...(x.activity || []).map((t) => member + t));
      }
      for (const [id, box] of Object.entries(boxes)) {
        const s = by[id];
        box.replaceChildren(...(!s ? [] : s.paused ? [el("span", { class: "chip warn", text: "paused" })]
          : s.activity.slice(0, 3).map((t) => el("span", { class: "chip ok", text: t }))));
      }
    };
    draw();
    this._liveTimer = setInterval(draw, 4000);
  }

  async _setEnabled(a, enabled) {
    const id = a.id;
    if (a.switch) {
      // The kill switch: takes effect right away, no pending change and no restart.
      await this._hass.callService("switch", enabled ? "turn_on" : "turn_off", { entity_id: a.switch });
      this._toast(`${a.name} ${enabled ? "runs again" : "is paused, and stopped if it was doing something"}.`);
      return;
    }
    const r = await this.ws({ type: "companion/get", kind: "automation", item_id: id });
    const save = await this.ws({ type: "companion/save", kind: "automation", item: { ...r.item, enabled }, original_id: id });
    this._toast(save.ok ? `${r.item.name} will be ${enabled ? "on" : "off"} once you apply the pending changes.` : (save.problems || []).join(" "));
    this._renderBody();
  }
  _blank(kind) {
    if (kind === "automation") return { name: "", id: "", enabled: true, dry_run: true, triggers: [{ type: "state", target: {} }], conditions: [], actions: [{ type: "service", target: {} }] };
    if (kind === "shape") return { name: "", id: "", slots: [{ name: "", label: "", required: true }] };
    if (kind === "effect") return { name: "", id: "", speed: 1, order: "random", smooth: true, frames: [{ hue: [0, 40], saturation: 100, brightness: [40, 100], time: [0.5, 1.5] }] };
    if (kind === "pool") return { name: "", id: "", include: [], exclude: [], member_of: [] };
    return {};
  }
  _newAutomation() { this._new("automation"); }
  _newPool() { this._new("pool"); }
  _newShape() { this._new("shape"); }
  _newEffect() { this._new("effect"); }
  _newPoolFrom(shape, parent) {
    this._new("pool", { ...this._blank("pool"), member_of: parent ? [parent] : [], ...(shape ? { shape: shape.id, slots: {} } : {}) });
  }
  _duplicate() {
    const { kind, item } = this._editing;
    this._new(kind, { ...clone(item), name: item.name + " (copy)", id: item.id + "_copy" });
  }
  _reloadItem() {
    this._pendingItem = { kind: this._editing.kind, id: this._editing.originalId };
    this._renderBody();
  }
  async _loadItem(view) {
    const { kind, id } = this._pendingItem;
    let item, problems;
    if (kind === "calibrate") {
      const ed = this._editing;
      const r = await this.ws({ type: "companion/calibration/pair", a: ed.a, b: ed.b });
      if (view !== this._view) return;
      ed.pair = r.pair || ed.pair;
    } else {
      if (kind === "bond" || kind === "effect") {
        const info = await this.ws({ type: "companion/lights" });
        const found = (kind === "bond" ? info.bonds : info.effects).find((x) => x.id === id);
        if (found) item = kind === "effect" ? clone(found) : { name: found.name };
      } else {
        const r = await this.ws({ type: "companion/get", kind, item_id: id });
        item = r.item; problems = r.problems;
      }
      if (view !== this._view) return; // Back while the request was in flight
      if (!item) return this._navigate("/" + this._tab, true);
      this._editing = { kind, originalId: id, problems: problems || [], item };
    }
    this._pendingItem = null;
    this._render();
  }

  _automationEditor(view) {
    const ed = this._editing, a = ed.item;
    const details = this._form([
      { name: "name", label: "Name", required: true, selector: { text: {} } },
      { name: "id", label: "Id", helper: "File name; letters, digits and _.", selector: { text: {} } },
      { name: "mode", label: "When it triggers while still running", required: true, selector: { select: { mode: "dropdown", options: [
        { value: "single", label: "Ignore the new trigger" }, { value: "restart", label: "Stop the running one and start again" },
        { value: "queued", label: "Run after the running one ends" }, { value: "parallel", label: "Run both at the same time" }] } } },
      { name: "dry_run", label: "Dry run", helper: "Only show in the Timeline what it would do; nothing is changed.", selector: { boolean: {} } },
      { name: "for_each", label: "For each (optional)", helper: this._forEachOptions().length ? "Run this automation once for each pool in a pool of same-type pools (or for one pool made from a blueprint), and use its slots in targets and run.Slot(\"name\") in C#. A new member is covered on the next apply." : "Needs a pool made from a blueprint, or a same-type pool of them (see Pools).", selector: { select: { mode: "dropdown", options: [{ value: "", label: "No: a normal automation" }, ...this._forEachOptions()] } } },
    ], { name: a.name, id: a.id, mode: a.mode || "single", dry_run: !!a.dry_run, for_each: a.for_each || "" }, (v) => {
      if (!ed.originalId && v.name !== a.name && (!a.id || a.id === slug(a.name))) v = { ...v, id: slug(v.name) };
      const redraw = (v.for_each || "") !== (a.for_each || "");
      Object.assign(a, v);
      if (!a.for_each) delete a.for_each;
      details.data = { name: a.name, id: a.id, mode: a.mode, dry_run: a.dry_run, for_each: a.for_each || "" };
      if (redraw) this._renderBody();
    });
    view.replaceChildren(
      ...ed.problems.map((p) => this._alert("error", p)),
      el("ha-card", {}, el("div", { class: "card-header" }, ed.titleEl = el("h2", { text: ed.originalId ? a.name || "Automation" : "New automation" })), el("div", { class: "card-content" }, details)),
      ...SECTIONS.map(([key, title, help, add, icon]) => this._section(key, title, help, add, icon)));
  }

  _section(key, title, help, addLabel, icon) {
    const a = this._editing.item;
    a[key] = a[key] || [];
    return el("div", { class: "section" },
      el("div", { class: "section-head" }, el("ha-svg-icon", { ".path": icon }), el("h3", { text: title }), el("p", { text: help })),
      this._stepList(key, a[key], addLabel));
  }

  // A list of steps with an add button; used for the sections and inside Repeat and If.
  _stepList(key, list, addLabel) {
    const box = el("div");
    const draw = (openIndex) => box.replaceChildren(...list.map((step, i) => this._stepPanel(key, list, step, i, draw, i === openIndex)));
    draw(list.length === 1 ? 0 : -1);
    return el("div", {}, box,
      el("ha-button", { class: "add", appearance: "filled", variant: "neutral", size: "small", onclick: () => { list.push(clone(BLANK[key])); draw(list.length - 1); } },
        el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), addLabel));
  }

  _stepPanel(key, list, step, i, redraw, expanded) {
    const panel = el("ha-expansion-panel", { class: "step", outlined: true, ".expanded": expanded, ".leftChevron": true, ".header": this._stepSummary(key, step), ".secondary": TYPES[key][step.type] });
    const stop = (fn) => (e) => { e.stopPropagation(); fn(); };
    const move = (d) => { const j = i + d; if (j < 0 || j >= list.length) return; [list[i], list[j]] = [list[j], list[i]]; redraw(j); };
    panel.append(
      el("ha-icon-button", { slot: "icons", ".path": MDI.up, ".label": "Move up", title: "Move up", ".disabled": i === 0, onclick: stop(() => move(-1)) }),
      el("ha-icon-button", { slot: "icons", ".path": MDI.down, ".label": "Move down", title: "Move down", ".disabled": i === list.length - 1, onclick: stop(() => move(1)) }),
      el("ha-icon-button", { slot: "icons", ".path": MDI.delete, ".label": "Remove", title: "Remove", onclick: stop(() => { list.splice(i, 1); redraw(-1); }) }));
    const body = el("div", { class: "step-body" });
    const fill = () => {
      const refreshHeader = () => { panel.header = this._stepSummary(key, list[i]); };
      const form = this._form(this._stepSchema(key, step), CompanionPanel._toForm(step), (v) => {
        if (v.type !== step.type) {
          list[i] = v.type === "repeat" ? { type: "repeat", repeat: "forever", conditions: [], actions: [{ type: "delay", seconds: 1 }] }
            : v.type === "wait" ? { type: "wait", conditions: [clone(BLANK.conditions)] }
            : v.type === "if" ? { type: "if", conditions: [clone(BLANK.conditions)], actions: [], else: [] }
            : { type: v.type, target: {}, ...(key === "conditions" ? { match: "any", states: [] } : {}) };
          redraw(i); return;
        }
        const nested = step.type === "repeat" || step.type === "if" || step.type === "wait" ? { conditions: step.conditions, actions: step.actions, else: step.else } : null;
        const s = CompanionPanel._fromForm(v);
        const singleBefore = this._stepSchema(key, step).length;
        Object.keys(step).forEach((k) => delete step[k]);
        Object.assign(step, s);
        if (nested) { Object.assign(step, nested); delete step.target; delete step.pools; if (step.type === "if") delete step.repeat; }
        if (preview) preview.textContent = this._previewText(step.target);
        refreshHeader();
        if (key === "triggers" && step.type === "sun" && step.offset != null) step.offset = Number(step.offset) * 60;
        if (this._stepSchema(key, step).length !== singleBefore || (key === "triggers" && step.type === "state")) form.schema = this._stepSchema(key, step);
        if (step.type === "repeat") drawNested();
      });
      const preview = ["state", "not_state", "number"].includes(step.type) ? el("p", { class: "preview", text: this._previewText(step.target) }) : null;
      const extra = [];
      if (key === "triggers" && step.type === "state") extra.push(el("p", { class: "hint", text: "With several entities, any of them starts a run. Becoming “unavailable” or “unknown” does not start a run, unless you choose them in From or To. When the entity comes back different from how it left, that counts as a change." }));
      if (step.type === "code") extra.push(el("p", { class: "hint", text: "Only C# needs NetDaemon to restart (and compile) when you apply it; everything else applies within seconds. NetDaemon compiles all C# together: a mistake stops all automations until it is fixed, and Companion shows the error at the top. In long loops, use “await run.Wait(...)” or check “run.Alive”, so Stop and the kill switch can end them." }));
      const nestedBox = el("div");
      const drawNested = () => {
        if (step.type === "repeat") {
          step.actions = step.actions || []; step.conditions = step.conditions || [];
          nestedBox.replaceChildren(...[
            step.repeat === "while" || step.repeat === "until" ? el("div", { class: "nested" }, el("h4", { text: step.repeat === "while" ? "While all of these hold" : "Until all of these hold" }), this._stepList("conditions", step.conditions, "Add condition")) : null,
            el("div", { class: "nested" }, el("h4", { text: "Steps to repeat" }), this._stepList("actions", step.actions, "Add step")),
            el("p", { class: "hint", text: "A loop needs a Wait inside. Each round takes at least 0.1 s, and only the first rounds are shown in full in the Timeline. Turn off the automation's switch, or press Stop, to end it." }),
          ].filter(Boolean));
        } else if (step.type === "wait") {
          step.conditions = step.conditions || [];
          nestedBox.replaceChildren(el("div", { class: "nested" }, el("h4", { text: "Until all of these hold" }), this._stepList("conditions", step.conditions, "Add condition")),
            el("p", { class: "hint", text: "Checked every time something changes in Home Assistant. Without a time limit it waits until the conditions hold, or until the run is stopped." }));
        } else if (step.type === "if") {
          step.conditions = step.conditions || []; step.actions = step.actions || []; step.else = step.else || [];
          nestedBox.replaceChildren(
            el("div", { class: "nested" }, el("h4", { text: "If all of these hold" }), this._stepList("conditions", step.conditions, "Add condition")),
            el("div", { class: "nested" }, el("h4", { text: "Then" }), this._stepList("actions", step.actions, "Add step")),
            el("div", { class: "nested" }, el("h4", { text: "Else" }), this._stepList("actions", step.else, "Add step")));
        }
      };
      drawNested();
      body.replaceChildren(...[form, preview, ...extra, nestedBox, ...(key === "actions" && step.type === "service" ? this._serviceFields(step, refreshHeader) : [])].filter(Boolean));
    };
    fill();
    panel.append(body);
    return panel;
  }

  // Home Assistant's own action picker (with its target and data fields), plus pools as extra targets.
  _serviceFields(s, onChange) {
    s.target = s.target || {};
    const haTarget = cleanTarget(s.target);
    const out = [];
    const sc = this._live_(el("ha-service-control", { ".hass": this._hass, ".value": { action: s.service || "", target: haTarget, data: s.data || {} }, ".narrow": !!this._narrow, ".showAdvanced": true }));
    sc.addEventListener("value-changed", (ev) => {
      ev.stopPropagation();
      const v = ev.detail.value || {};
      sc.value = v;
      s.service = v.action || v.service || "";
      const pools = s.target.pool_id, slotIds = s.target.slot_id;
      s.target = cleanTarget(v.target);
      if (pools?.length) s.target.pool_id = pools;
      if (slotIds?.length) s.target.slot_id = slotIds;
      s.data = v.data && Object.keys(v.data).length ? v.data : undefined;
      onChange();
    });
    out.push(sc);
    const slotList = this._slotsFor(this._editing?.item?.for_each);
    if (slotList.length) {
      out.push(this._form([{ name: "slots", label: "On its slots (for each member)", selector: { select: { multiple: true, mode: "dropdown", options: slotList.map((x) => ({ value: x.name, label: x.label || x.name })) } } }],
        { slots: s.target.slot_id || [] }, (v) => { if (v.slots?.length) s.target.slot_id = v.slots; else delete s.target.slot_id; onChange(); }));
    }
    if (this._pools.length) {
      out.push(this._form([{ name: "pools", label: "Also on these pools", helper: "Only the entities of the action's own kind are used: light.turn_off on a pool only turns off its lights.", selector: { select: { multiple: true, mode: "dropdown", options: this._poolOptions() } } }],
        { pools: s.target.pool_id || [] }, (v) => { if (v.pools?.length) s.target.pool_id = v.pools; else delete s.target.pool_id; onChange(); }));
    }
    return out;
  }

  async _save() {
    const ed = this._editing;
    if (ed.kind === "effect") {
      const r = await this.ws({ type: "companion/effects/save", effect: ed.item, original_id: ed.originalId });
      if (!r.ok) { ed.problems = r.problems; this._renderBody(); return; }
      const wasNew = !ed.originalId;
      this._saved(ed, r.effect.id);
      ed.originalId = r.effect.id; ed.item = r.effect; ed.problems = [];
      if (wasNew) { this._toolbarEl?.replaceChildren(...this._toolbarIcons()); this._renderBody(); }
      if (ed.titleEl) ed.titleEl.textContent = r.effect.name;
      this._toast(`Saved “${r.effect.name}”. Effects work right away: nothing to apply.`);
      return;
    }
    const r = await this.ws({ type: "companion/save", kind: ed.kind, item: ed.item, original_id: ed.originalId });
    if (!r.ok) { ed.problems = r.problems || ["Could not save."]; this._renderBody(); this._body.scrollIntoView({ behavior: "smooth" }); return; }
    if (ed.kind === "pool" || ed.kind === "shape") await this._loadPools();
    // Stay in the editor, as it is (open steps, scroll position); it is now the saved item.
    const wasNew = !ed.originalId;
    this._saved(ed, r.item.id);
    ed.originalId = r.item.id;
    ed.item.id = r.item.id;
    if (ed.problems.length) { ed.problems = []; this._renderBody(); }
    if (wasNew) this._toolbarEl?.replaceChildren(...this._toolbarIcons());
    if (ed.titleEl) ed.titleEl.textContent = r.item.name;
    const n = r.pending?.length || 0;
    this._toast(`Saved “${r.item.name}”.${n ? " Apply the pending changes to run it." : " NetDaemon already runs it like this."}`);
    this._refreshBanners();
  }
  _leaveCalibration() { if (this._editing?.kind === "calibrate") this.ws({ type: "companion/calibration/done" }).catch(() => {}); }

  async _historyDialog(kind, id) {
    const versions = await this.ws({ type: "companion/versions", kind, item_id: id });
    this._modal("Earlier versions", versions.length
      ? el("div", { class: "kv" }, versions.map((v) => el("div", { class: "row" },
        el("span", { class: "label", text: `${fmtWhen(v.time)} · ${v.name}` }),
        el("ha-button", { size: "small", appearance: "plain", onclick: async () => {
          const r = await this.ws({ type: "companion/version", kind, item_id: id, version: v.version });
          this._closeModal();
          this._editing = { ...this._editing, item: r.item, problems: [], members: undefined };
          this._renderBody();
          this._toast(`Loaded the version from ${fmtWhen(v.time)}. Save to keep it.`);
        } }, "Load"))))
      : el("p", { text: "No earlier versions yet: one is kept every time you save a change (the last 30)." }));
  }
  async _command(command, id) {
    await this.ws({ type: "companion/command", command, automation: id });
    this._toast(command === "stop" ? "Stopped whatever it was doing. It still reacts to its triggers; turn off its switch to pause it." : "Started a run. See it in the Timeline.");
  }

  _delete(kind, id, name) {
    this._modal(kind === "bond" ? "Unbond all?" : `Delete ${kind}?`, el("p", { text: kind === "bond" ? "Every member leaves and goes back to how it was before it joined." : kind === "effect" ? `“${name}” will be deleted. Lights playing it stop.` : `“${name}” will be deleted. Export it first if you may want it back.` }),
      el("div", { class: "buttons" },
        el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Cancel"),
        el("ha-button", { variant: "danger", onclick: async () => {
          let r;
          if (kind === "bond") r = await this.ws({ type: "companion/bonds/leave", entity_ids: (await this.ws({ type: "companion/lights" })).bonds.find((x) => x.id === id)?.members || [] });
          else if (kind === "effect") r = await this.ws({ type: "companion/effects/delete", effect_id: id });
          else r = await this.ws({ type: "companion/delete", kind, item_id: id });
          if (!r.ok) { this._closeModal(); this._toast((r.problems || []).join(" ")); return; }
          if (kind === "pool" || kind === "shape") await this._loadPools();
          this._toast(kind === "bond" ? "Unbonded." : `Deleted “${name}”.${r.pending?.length ? " Apply the pending changes to stop it in NetDaemon." : ""}`);
          this._closeModal(() => this._navigate(this._parent(), true));
        } }, "Delete")));
  }

  async _preview(kind, item) {
    const r = await this.ws({ type: "companion/preview", kind, item });
    this._modal("Preview", ...(r.problems || []).map((p) => this._alert("error", p)),
      el("h3", { text: "File (.yaml)" }), el("pre", { class: "code", text: r.yaml }),
      r.model ? el("h3", { text: "What NetDaemon runs (model.json)" }) : null, r.model ? el("pre", { class: "code", text: r.model }) : null,
      r.csharp ? el("h3", { text: "C# compiled by NetDaemon (Code.cs)" }) : null, r.csharp ? el("pre", { class: "code", text: r.csharp }) : null);
  }

  async _export(kind, id) {
    const r = await this.ws({ type: "companion/export", kind, item_id: id });
    const url = URL.createObjectURL(new Blob([r.yaml], { type: "text/yaml" }));
    this._modal("Export",
      el("p", { text: kind === "automation" ? "The file includes the pools this automation uses, so it imports on any Companion." : "Import it on any Companion." }),
      el("pre", { class: "code", text: r.yaml }),
      el("div", { class: "buttons" }, el("a", { href: url, download: r.filename, style: "text-decoration:none" }, el("ha-button", {}, `Download ${r.filename}`))));
  }

  _importDialog() {
    const msg = el("div"), filename = el("span", { class: "hint" });
    const form = this._form([{ name: "text", label: "Or paste exported automations or pools here", selector: { text: { multiline: true } } }],
      { text: "" }, () => msg.replaceChildren());
    const file = el("input", { type: "file", accept: ".yaml,.yml,text/yaml", style: "display:none", onchange: async () => {
      const chosen = file.files[0];
      if (!chosen) return;
      form.data = { text: await chosen.text() };
      filename.textContent = chosen.name;
      msg.replaceChildren();
    } });
    this._modal("Import", el("p", { text: "Choose a .yaml file or paste its text. Automations and pools are both accepted." }), file,
      el("ha-button", { appearance: "plain", onclick: () => file.click() }, el("ha-svg-icon", { slot: "start", ".path": MDI.upload }), "Choose file…"),
      filename, form, msg,
      el("div", { class: "buttons" },
        el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Close"),
        el("ha-button", { onclick: async () => {
          const text = form.data.text;
          if (!text?.trim()) return msg.replaceChildren(this._alert("error", "Choose a file or paste its text."));
          const r = await this.ws({ type: "companion/import", text });
          msg.replaceChildren(...(r.imported?.length ? [this._alert("success", "Imported: " + r.imported.join(", "))] : []), ...(r.problems || []).map((p) => this._alert("error", p)));
          if (r.imported?.length) { await this._loadPools(); this._renderBody(); }
        } }, "Import")));
  }

  // Dialogs (ha-panel-kit): Back, Escape, the close button and a click outside close them.
  _modal(title, ...content) { this._dialogs.open(title, ...content); }
  get _modalEl() { return this._dialogs.current; }
  _ownsDialog() { return this._dialogs.owns(); }
  _dismissModal() { this._dialogs.dismiss(); }
  _closeModal(after) {
    this._dialogs.close(after);
  }

  // ---------------------------------------------------------------- pools
  // A pool is stored as rows ({target, only}). The editor shows one "Contains" and one "Leave out" target
  // (Home Assistant's picker plus a pools picker); rows with an "only" filter from older versions are kept.
  static _merge(rows) {
    const t = {};
    for (const r of rows || []) if (!r.only?.length) for (const [k, v] of Object.entries(r.target || {})) t[k] = [...new Set([...(t[k] || []), ...v])];
    return t;
  }
  static _withMerged(rows, target) {
    const kept = (rows || []).filter((r) => r.only?.length);
    return Object.values(target).some((v) => v?.length) ? [{ target }, ...kept] : kept;
  }

  async _poolList(view) {
    await this._readPools();
    const items = this._poolTree();
    const shapeItems = (this._shapes || []).map((x) => this._item({ icon: MDI.pool, head: x.name, onclick: () => this._open("shape", x.id),
      end: x.broken ? null : el("ha-button", { appearance: "plain", size: "small", onclick: (e) => { e.stopPropagation(); this._newPoolFrom(x); } }, "New pool"),
      sub: x.broken || `${x.slots.length} slot${x.slots.length === 1 ? "" : "s"}: ${x.slots.map((sl) => sl.label || sl.name).join(", ")}${x.problems?.length ? ` · ${x.problems.length} problem(s)` : ""}` }));
    view.replaceChildren(el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: "Pools" })),
      el("p", { class: "intro", text: "Reusable, live-updating entity lists for triggers, conditions, actions, and C#. Open the arrow to see the pools inside a pool." }),
      items.length ? el("div", { class: "list" }, items) : el("div", { class: "empty", text: "No pools yet. Create one with “New pool”." })),
      el("ha-card", {},
        el("div", { class: "card-header" }, el("h2", { text: "Blueprints" }),
          el("ha-button", { appearance: "plain", onclick: () => this._newShape() }, el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), "New blueprint")),
        el("p", { class: "intro", text: "Named-slot templates for pools (e.g. switch + power sensor) that automations can run for each." }),
        shapeItems.length ? el("div", { class: "list" }, shapeItems) : el("div", { class: "empty", text: "No blueprints yet." })));
  }
  // Pools nested the way they contain each other: only pools that are in no other pool are at the top, and
  // the rest open under the pool (or pools) they belong to.
  _poolTree() {
    const byId = new Map(this._pools.map((p) => [p.id, p]));
    const inside = (p) => (p.broken ? [] : [...new Set((p.include || []).flatMap((r) => r.target?.pool_id || []))].map((id) => byId.get(id)).filter((x) => x && x !== p));
    const open = (this._openPools = this._openPools || new Set());
    const row = (p, path) => {
      const kids = inside(p).filter((k) => !path.has(k.id));
      const shape = this._shape(p.shape || this._membersShape(p));
      const n = p.broken ? 0 : this._resolvePool(p, new Set([p.id])).length;
      const what = kids.length ? `${kids.length} ${shape && !p.shape ? `× ${shape.name}` : `pool${kids.length === 1 ? "" : "s"}`} · ` : shape ? `${shape.name} · ` : "";
      const end = kids.length ? el("ha-icon-button", { ".path": MDI.down, ".label": "Show what is inside", title: "Show what is inside" }) : null;
      const item = this._item({ icon: MDI.pool, head: p.name, end, onclick: () => this._open("pool", p.id),
        sub: p.broken || `${what}${n} entit${n === 1 ? "y" : "ies"}${(p.exclude || []).length ? " · with exceptions" : ""}` });
      if (!kids.length) return item;
      const box = el("div", { class: "pool-inside" });
      const draw = () => {
        const on = open.has(p.id);
        end.path = on ? MDI.up : MDI.down;
        end.setAttribute("aria-expanded", String(on));
        box.replaceChildren(...(on ? [...kids.map((k) => row(k, new Set([...path, k.id]))),
          el("ha-button", { appearance: "plain", size: "small", onclick: () => this._newPoolFrom(p.shape ? null : shape, p.id) }, el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), `New ${shape && !p.shape ? shape.name : "pool"} in ${p.name}`)] : []));
      };
      end.addEventListener("click", () => { if (!open.delete(p.id)) open.add(p.id); draw(); });
      draw();
      return el("div", {}, item, box);
    };
    const nested = new Set(this._pools.flatMap((p) => inside(p).map((k) => k.id)));
    return this._pools.filter((p) => !nested.has(p.id)).map((p) => row(p, new Set([p.id])));
  }
  _shapeEditor(view) {
    const ed = this._editing, sh = ed.item;
    const domains = [...new Set(Object.keys(this._hass.states).map((id) => id.split(".")[0]))].sort().map((d) => ({ value: d, label: d }));
    const classes = [...new Set(Object.values(this._hass.states).map((x) => x.attributes?.device_class).filter(Boolean))].sort().map((d) => ({ value: d, label: d }));
    const shapes = (this._shapes || []).filter((x) => x.id !== ed.originalId).map((x) => ({ value: x.id, label: x.name }));
    const details = this._form([
      { name: "name", label: "Name", required: true, selector: { text: {} } },
      { name: "id", label: "Id", selector: { text: {} } },
    ], { name: sh.name, id: sh.id }, (v) => {
      if (!ed.originalId && v.name !== sh.name && (!sh.id || sh.id === slug(sh.name))) v = { ...v, id: slug(v.name) };
      sh.name = v.name; sh.id = v.id; details.data = v;
    });
    const box = el("div", { class: "rows" });
    // An entity Companion makes: its kind, the slot whose device it goes on, and its settings.
    const madeFields = (slot) => [
      { name: "make", label: "What Companion makes", required: true, selector: { select: { mode: "dropdown", options: MADE.map(([value, label]) => ({ value, label })) } } },
      { name: "on", label: "On the device of", selector: { select: { mode: "dropdown", options: sh.slots.filter((x) => x.name && !x.make && !x.shape).map((x) => ({ value: x.name, label: x.label || x.name })) } } },
      ...(slot.make === "select" ? [
        { name: "options", label: "Options", helper: "Type each one and press Enter.", required: true, selector: { select: { multiple: true, custom_value: true, mode: "dropdown", options: (slot.options || []).map((x) => ({ value: x, label: x })) } } },
        { name: "default", label: "Start value (optional)", selector: { select: { mode: "dropdown", options: (slot.options || []).map((x) => ({ value: x, label: x })) } } }] : []),
      ...(slot.make === "number" ? [
        { type: "grid", name: "", schema: [["min", "Lowest"], ["max", "Highest"], ["step", "Step"], ["default", "Start value (optional)"]].map(([name, label]) => ({ name, label, selector: { number: { mode: "box", step: "any" } } })) },
        { name: "unit", label: "Unit (optional)", selector: { text: {} } }] : []),
      ...(slot.make === "switch" ? [{ name: "default", label: "Starts on", selector: { boolean: {} } }] : []),
      ...(slot.make === "sensor" ? [{ name: "default", label: "Start text (optional)", helper: "Automations change it with the action companion.set_value.", selector: { text: {} } }] : []),
      { name: "icon", label: "Icon (optional)", selector: { icon: {} } },
    ];
    const kindOf = (slot) => (slot.make ? "made" : slot.shape ? "pool" : "entity");
    const dataOf = (slot) => ({ ...slot, kind: kindOf(slot), required: slot.required !== false });
    const schemaOf = (slot, kind = kindOf(slot)) => [
      { type: "grid", name: "", schema: [
        { name: "name", label: "Name (used in automations and C#)", required: true, selector: { text: {} } },
        { name: "label", label: "Label", selector: { text: {} } }] },
      { name: "kind", label: "Holds", required: true, selector: { select: { mode: "dropdown", options: [{ value: "entity", label: "One entity" }, { value: "made", label: "An entity Companion makes" }, ...(shapes.length ? [{ value: "pool", label: "A pool made from another blueprint" }] : [])] } } },
      ...(kind === "made" ? madeFields(slot) : kind === "pool" ? [{ name: "shape", label: "Blueprint", required: true, selector: { select: { mode: "dropdown", options: shapes } } }] : [
        { name: "domain", label: "Of kind (optional)", selector: { select: { multiple: true, custom_value: true, mode: "dropdown", options: domains } } },
        { name: "device_class", label: "Device class (optional)", helper: "E.g. power, energy, battery, motion.", selector: { select: { multiple: true, custom_value: true, mode: "dropdown", options: classes } } }]),
      ...(kind === "made" ? [] : [{ name: "required", label: "Required", selector: { boolean: {} } }]),
    ];
    let forms = [];
    const draw = () => { forms = []; box.replaceChildren(...sh.slots.map((first, i) => {
      const kind = kindOf(first);
      const f = forms[i] = this._form(schemaOf(first), dataOf(first), (v) => {
        const slot = sh.slots[i];
        let redraw = v.kind !== kind;
        const next = { name: slug(v.name || "").slice(0, 60) || v.name, label: v.label, required: v.required };
        if (v.kind === "made") {
          Object.assign(next, { make: v.make || "switch", required: false });
          for (const k of ["on", "icon", ...(MADE_FIELDS[next.make] || [])]) if (v[k] != null && v[k] !== "") next[k] = v[k];
          if (next.make === "number" && slot.make !== "number") Object.assign(next, { min: 0, max: 100, step: 1 });
          next.on ??= sh.slots.find((x) => x.name && !x.make && !x.shape)?.name;
          if (next.make !== slot.make) { delete next.default; redraw = true; }
          // The start value is chosen from the options.
          if (next.make === "select" && String(next.options || "") !== String(slot.options || "")) { if (!next.options?.includes(next.default)) delete next.default; redraw = true; }
        } else if (v.kind === "pool") next.shape = v.shape || shapes[0]?.value; else { if (v.domain?.length) next.domain = v.domain; if (v.device_class?.length) next.device_class = v.device_class; }
        sh.slots[i] = next;
        if (redraw) { draw(); return; }
        f.data = { ...next, kind: v.kind };
        if (kind !== "entity") return;
        // Slots made on this one's device follow its name.
        sh.slots.forEach((x, j) => {
          if (!x.make) return;
          if ((x.on || "") === (slot.name || "")) x.on = next.name;
          forms[j].schema = schemaOf(x); forms[j].data = dataOf(x);
        });
      });
      return el("div", { class: "row-box" }, el("div", { class: "row-head" }, el("span", { class: "row-title", text: first.label || first.name || `Slot ${i + 1}` }),
        el("ha-icon-button", { ".path": MDI.delete, ".label": "Remove slot", title: "Remove slot", onclick: () => { sh.slots.splice(i, 1); draw(); } })), f);
    })); };
    draw();
    view.replaceChildren(
      ...ed.problems.map((x) => this._alert("error", x)),
      el("ha-card", {}, el("div", { class: "card-header" }, ed.titleEl = el("h2", { text: ed.originalId ? sh.name || "Blueprint" : "New blueprint" })), el("div", { class: "card-content" }, details)),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Slots" })),
        el("p", { class: "intro", text: "What a pool made from this blueprint holds. Automations that run for each member use these names: “its power”, or run.Slot(\"power\") in C#." }),
        el("div", { class: "card-content" }, box,
          el("ha-button", { class: "add", appearance: "filled", variant: "neutral", size: "small", onclick: () => { sh.slots.push({ name: "", label: "", required: true }); draw(); } }, el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), "Add slot"))));
  }
  _poolEditor(view) {
    const ed = this._editing, p = ed.item;
    p.member_of = p.member_of || [];
    const self = () => new Set([p.id, ed.originalId].filter(Boolean));
    const others = () => this._poolOptions().filter((o) => !self().has(o.value));
    const result = el("div", { class: "members" });
    const drawResult = () => {
      const ids = this._resolvePool(p, self());
      result.replaceChildren(
        el("p", { class: "count", text: `${ids.length} entit${ids.length === 1 ? "y" : "ies"}` }),
        el("div", { class: "chips" }, ids.length ? ids.map((id) => el("span", { class: "chip entity", title: id, text: this._name(id) })) : el("span", { class: "chip", text: "Nothing in it yet" })));
    };
    const madeBy = (shape, sl) => {
      const on = shape.slots.find((x) => x.name === sl.on);
      const id = (this._pools.find((x) => x.id === ed.originalId && x.shape === shape.id)?.linked || {})[sl.name];
      return `Leave it empty: Companion makes it${on ? ` on the device of ${on.label || on.name}` : ""}${id ? ` (now ${id})` : ""}.`;
    };
    const details = this._form([
      { name: "name", label: "Name", required: true, selector: { text: {} } },
      { name: "id", label: "Id", helper: "Use it in C# as Pools.Entities(\"id\").", selector: { text: {} } },
      { name: "member_of", label: "Member of", helper: others().length ? "Put this pool inside other pools." : "No other pools yet.", selector: { select: { multiple: true, mode: "dropdown", options: others() } } },
    ], { name: p.name, id: p.id, member_of: p.member_of }, (v) => {
      if (!ed.originalId && v.name !== p.name && (!p.id || p.id === slug(p.name))) v = { ...v, id: slug(v.name) };
      p.name = v.name; p.id = v.id; p.member_of = v.member_of || [];
      details.data = v;
    });
    // Home Assistant's target picker has its own "Exclude target" (value.exclude); it edits the pool's
    // exceptions. Pools to leave out have their own picker.
    const split = (rows) => { const t = CompanionPanel._merge(rows); const pools = t.pool_id || []; delete t.pool_id; return [t, pools]; };
    const clean = (x) => { const t = {}; for (const k of TARGET_KEYS) { const v = x?.[k]; if (v != null && (!Array.isArray(v) || v.length)) t[k] = Array.isArray(v) ? v : [v]; } return t; };
    const [inc, incPools] = split(p.include);
    const [exc, excPools] = split(p.exclude);
    const state = { target: { ...inc, ...(Object.keys(exc).length ? { exclude: exc } : {}) }, pools: incPools, leave_out_pools: excPools };
    const update = () => {
      p.include = CompanionPanel._withMerged(p.include, { ...clean(state.target), ...(state.pools.length ? { pool_id: state.pools } : {}) });
      p.exclude = CompanionPanel._withMerged(p.exclude, { ...clean(state.target.exclude), ...(state.leave_out_pools.length ? { pool_id: state.leave_out_pools } : {}) });
      drawResult();
    };
    const kept = [...p.include, ...p.exclude].filter((r) => r.only?.length);
    const contains = this._form([
      { name: "target", label: "Entities, devices, areas, floors and labels", selector: { target: {} } },
      { name: "pools", label: "Pools", helper: others().length ? undefined : "No other pools yet.", selector: { select: { multiple: true, mode: "dropdown", options: others() } } },
    ], { target: state.target, pools: state.pools }, (v) => { state.target = v.target || {}; state.pools = v.pools || []; contains.data = v; update(); });
    const leaveOut = this._form([
      { name: "leave_out_pools", label: "Leave out these pools", helper: "Their entities are taken out, even if something above includes them.", selector: { select: { multiple: true, mode: "dropdown", options: others() } } },
    ], { leave_out_pools: state.leave_out_pools }, (v) => { state.leave_out_pools = v.leave_out_pools || []; leaveOut.data = v; update(); });
    const containsCard = el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Contains" })),
      el("p", { class: "intro", text: "Everything you pick is in the pool. To leave something out (like one plug of an area), use “Exclude target” or open an item. Areas, devices, floors and labels leave out settings and diagnostic entities, like in Home Assistant; pick those as entities to include them." }),
      el("div", { class: "card-content" }, contains,
        excPools.length || !others().length ? null : el("ha-button", { appearance: "plain", size: "small", onclick: (e) => { e.currentTarget.replaceWith(leaveOut); } }, el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), "Leave out pools"),
        excPools.length ? leaveOut : null,
        kept.length ? el("p", { class: "hint", text: `Also kept from an earlier version: ${kept.map((r) => `${this._targetText(r.target)} (only ${r.only.join(", ")})`).join("; ")}.` }) : null));
    // Blueprint (fills its slots) and "require same type" (every element is like the first one).
    const shapeOpts = (this._shapes || []).filter((x) => !x.broken).map((x) => ({ value: x.id, label: x.name }));
    const kindForm = this._form([
      ...(shapeOpts.length ? [{ name: "shape", label: "Made from blueprint", selector: { select: { mode: "dropdown", options: [{ value: "", label: "None" }, ...shapeOpts] } } }] : []),
      { name: "same_type", label: "Require same type", helper: "Every entity or pool in it must be like the first one: lights only, or only pools made from one blueprint. Areas and devices then add only that kind of entity.", selector: { boolean: {} } },
    ], { shape: p.shape || "", same_type: !!p.same_type }, (v) => {
      const redraw = (v.shape || "") !== (p.shape || "");
      if (v.shape) { p.shape = v.shape; p.slots = p.slots || {}; } else { delete p.shape; delete p.slots; }
      if (v.same_type) p.same_type = true; else delete p.same_type;
      if (redraw) this._renderBody(); else { kindForm.data = v; drawResult(); }
    });
    let slotCard = null;
    const shape = p.shape && this._shape(p.shape);
    if (shape) {
      p.slots = p.slots || {};
      const schema = shape.slots.map((sl) => sl.shape
        ? { name: sl.name, label: `${sl.label || sl.name} (a ${this._shape(sl.shape)?.name || sl.shape})`, required: sl.required !== false, selector: { select: { mode: "dropdown", options: this._pools.filter((x) => x.shape === sl.shape && !self().has(x.id)).map((x) => ({ value: `pool:${x.id}`, label: x.name })) } } }
        : sl.make ? { name: sl.name, label: `${sl.label || sl.name} (made by Companion)`, helper: madeBy(shape, sl), selector: { entity: { domain: MADE_DOMAINS[sl.make] } } }
        : { name: sl.name, label: sl.label || sl.name, required: sl.required !== false, selector: { entity: { ...(sl.domain ? { domain: sl.domain } : {}), ...(sl.device_class ? { device_class: sl.device_class } : {}) } } });
      const slotForm = this._form(schema, { ...p.slots }, (v) => { p.slots = Object.fromEntries(Object.entries(v).filter(([, x]) => x)); slotForm.data = v; drawResult(); });
      // Fill entity slots from one device: the first matching entity of each slot.
      const fill = this._form([{ name: "device", label: "Fill from a device (optional)", selector: { device: {} } }], {}, (v) => {
        if (!v.device) return;
        const ents = Object.values(this._hass.entities || {}).filter((e) => e.device_id === v.device && !e.entity_category && !e.hidden).map((e) => e.entity_id);
        for (const sl of shape.slots) {
          if (sl.shape || sl.make) continue;
          const hit = ents.find((id) => (!sl.domain || sl.domain.includes(id.split(".")[0])) && (!sl.device_class || sl.device_class.includes(this._hass.states[id]?.attributes?.device_class)));
          if (hit) p.slots[sl.name] = hit;
        }
        this._renderBody();
      });
      slotCard = el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: `Slots of the blueprint ${shape.name}` })),
        el("p", { class: "intro", text: "Pick an entity for each slot. They can come from different devices (a plug's switch and another meter's power)." }),
        el("div", { class: "card-content" }, fill, slotForm));
    }
    drawResult();
    view.replaceChildren(
      ...ed.problems.map((x) => this._alert("error", x)),
      el("ha-card", {}, el("div", { class: "card-header" }, ed.titleEl = el("h2", { text: ed.originalId ? p.name || "Pool" : "New pool" })), el("div", { class: "card-content" }, details, kindForm)),
      ...(slotCard ? [slotCard] : []),
      containsCard,
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "In this pool right now" })), result));
  }

  // ---------------------------------------------------------------- lights: bonds, effects, calibration
  _bondsUpdated() {
    clearTimeout(this._bondTimer);
    this._bondTimer = setTimeout(() => {
      if (this._modalEl) return;
      if (!this._editing && this._tab === "lights") this._renderBody();
      else if (this._editing?.kind === "bond") this._drawBondLive?.();
      else if (!this._editing || this._editing.kind !== "calibrate") this._refreshBanners();
    }, 300);
  }

  _questionAlerts(bonds) {
    return bonds.flatMap((b) => (b.questions || []).map((q) => el("ha-alert", { "alert-type": "warning", title: `${q.name} was changed by hand` },
      `It is bonded with ${b.members.filter((m) => m !== q.entity).map((m) => this._name(m)).join(", ")}. What should happen?`,
      el("div", { class: "alert-action chips" }, BOND_CHOICES.map(([choice, label]) => el("ha-button", { size: "small", appearance: choice === "apply" ? "filled" : "plain",
        onclick: async () => { await this.ws({ type: "companion/bonds/answer", token: q.token, choice }); this._toast(`${q.name}: ${label.toLowerCase()}.`); } }, label))))));
  }

  _bondLookText(b) {
    if (!b.look?.on) return "off";
    const fx = b.effect || b.look.effect;
    const pct = b.look.brightness != null ? ` ${Math.round(b.look.brightness / 2.55)}%` : "";
    return `on${pct}${fx ? ` · ${fx}` : ""}`;
  }
  _companionOf(info, entityId) { return info.lights.find((l) => l.entity_id === entityId)?.companion || entityId; }

  async _lightsPage(view) {
    const info = await this.ws({ type: "companion/lights" });
    this._lightsInfo = info;
    const sub = this._lightsSub || "lights";
    const subTabs = [
      ["lights", `Lights & Bonds${info.bonds.length ? ` (${info.bonds.length})` : ""}`],
      ["effects", `Effects (${info.effects.length})`],
      ["calibration", `Calibration (${info.pairs.length})`],
      ["settings", "Settings"],
    ];
    const nav = el("div", { class: "subnav" }, ...subTabs.map(([id, label]) =>
      el("button", { class: sub === id ? "on" : "", onclick: () => this._navigate("/lights/" + id) }, label)));
    const card = (title, intro, items, empty, button) => el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: title }), button || null),
      intro ? el("p", { class: "intro", text: intro }) : null,
      items.length ? el("div", { class: "list" }, items) : el("div", { class: "empty", text: empty }));
    const btn = (label, onclick) => el("ha-button", { appearance: "plain", onclick }, el("ha-svg-icon", { slot: "start", ".path": MDI.plus }), label);

    const cards = [];
    if (sub === "lights") {
      const bonds = info.bonds.map((b) => this._item({ icon: MDI.bond, head: b.name, onclick: () => this._open("bond", b.id),
        sub: `${b.members.length} ${b.kind === "light" ? "lights" : `${b.kind} entities`} · ${BOND_MODES.find(([m]) => m === b.settings.mode)?.[1].split(":")[0]}${b.kind === "light" ? ` · calibration ${b.settings.calibration}` : ""} · ${this._bondLookText(b)}` }));
      const lights = (info.lights || []).map((l) => {
        const cid = l.companion || l.entity_id;
        const st = this._hass.states[cid] || this._hass.states[l.entity_id];
        const bonded = st?.attributes?.bonded_with?.length;
        const leftOut = [["no_bonds", "bonds"], ["no_effects", "effects"]].filter(([k]) => info.settings[k]?.includes(l.entity_id)).map(([, x]) => x);
        const mode = this._modeText(l.entity_id);
        const stateText = st?.state === "unavailable" ? "unavailable" : mode;
        const spd = bonded ? (st?.attributes?.effect_speed ?? 1) : (l.speed ?? 1);
        const dir = bonded ? (st?.attributes?.effect_direction || "forward") : (l.direction || "forward");
        const fxMeta = [spd !== 1 ? `${spd}×` : "", dir !== "forward" ? dir : ""].filter(Boolean).join(" · ");
        return this._item({
          icon: MDI.bulb,
          head: this._name(l.entity_id),
          sub: `${stateText}${fxMeta ? ` · ${fxMeta}` : ""}${bonded ? ` · bonded (${st.attributes.bond_mode || "mirror"})` : ""}${leftOut.length ? ` · left out of ${leftOut.join(" and ")}` : ""}`,
          onclick: () => this._moreInfo(cid),
          end: [
            bonded ? el("span", { class: "chip dry", text: "Bonded" }) : null,
            el("ha-icon-button", {
              ".path": MDI.calibrate,
              ".label": "Effect speed & direction",
              title: "Effect speed & direction",
              onclick: (e) => {
                e.stopPropagation();
                if (bonded && st?.attributes?.bond_id) this._open("bond", st.attributes.bond_id);
                else this._lightEffectSettingsModal(l);
              },
            }),
          ],
        });
      });
      cards.push(
        card("Bonds", "Entities that change together in sync, wave, or random order.", bonds, "Nothing is bonded yet.", btn("Bond", () => this._newBondDialog())),
        card("Companion lights", "Click any light to control its brightness, colour, or mode.", lights, "No lights found yet."));
    } else if (sub === "effects") {
      const effects = info.effects.map((e) => this._item({ icon: MDI.effect, head: e.name, onclick: () => this._open("effect", e.id),
        sub: `${e.frames.length} frame${e.frames.length === 1 ? "" : "s"} · ${e.order === "sequence" ? "in order" : "at random"} · speed ${e.speed}×${e.smooth ? " · smooth" : ""}${info.plays ? ` · ${this._playsText(info, e.id)}` : ""}` }));
      cards.push(card("Effects", "Editable light effects. Each is offered to the lights that can play it; in a bond, the others keep a steady light.", effects, "No effects.", btn("New effect", () => this._newEffect())));
    } else if (sub === "calibration") {
      const pairs = info.pairs.map((p) => this._item({ icon: MDI.calibrate, head: `${this._name(p.a)} ↔ ${this._name(p.b)}`, onclick: () => this._openCalibration(p.a, p.b),
        sub: [p.color && `${p.color} colour point${p.color === 1 ? "" : "s"}`, p.white && `${p.white} white`, p.bright && `${p.bright} brightness`].filter(Boolean).join(" · ") || "no points" }));
      cards.push(card("Calibration", "Match two bulbs by eye so bonds render colours and brightness alike.", pairs, "No lights calibrated yet.", btn("Calibrate two lights", () => this._openCalibration())));
    } else if (sub === "settings") {
      const saveSettings = async (v) => {
        const merged = { ...this._lightsInfo.settings, ...v };
        this._lightsInfo.settings = merged;
        await this.ws({ type: "companion/lights/settings", settings: merged });
      };
      // Each form saves only its own settings: what it knows of the others may be old.
      const mine = (...keys) => Object.fromEntries(keys.map((k) => [k, info.settings[k]]));
      const lightSettings = this._form([
        { name: "pace", label: "Pace (seconds)", helper: "At most one command per light this often; newer commands replace waiting ones.", selector: { number: { mode: "slider", min: 0.1, max: 3, step: 0.1 } } },
        { name: "hide_originals", label: "Hide the original lights", helper: "Hide originals so dashboards and voice use Companion lights.", selector: { boolean: {} } },
        { name: "original_suffix", label: "Original light suffix", helper: "Added to original lights so you can tell them apart (for example “(base)”). Leave empty for none.", selector: { text: {} } },
      ], mine("pace", "hide_originals", "original_suffix"), async (v) => { lightSettings.data = v; await saveSettings(v); });
      const bondSettings = this._form([
        { name: "bond_keep", label: "When bonding, the bond keeps", required: true, helper: "Joining a bond: “the newest” is the light joining, “the group” is the bond.", selector: { select: { mode: "dropdown", options: KEEP_RULES.map(([value, label]) => ({ value, label })) } } },
        { name: "bond_mode", label: "New bonds: how they follow", required: true, selector: { select: { mode: "dropdown", options: BOND_MODES.map(([value, label]) => ({ value, label })) } } },
        { name: "bond_calibration", label: "New bonds: calibration", required: true, selector: { select: { mode: "dropdown", options: CALIBRATIONS.map(([value, label]) => ({ value, label })) } } },
        { name: "bond_manual", label: "New bonds: when one is changed by hand", required: true, selector: { select: { mode: "dropdown", options: BOND_MANUAL.map(([value, label]) => ({ value, label })) } } },
      ], mine("bond_keep", "bond_mode", "bond_calibration", "bond_manual"), async (v) => { bondSettings.data = v; await saveSettings(v); });
      // Shown and picked as Companion lights (the originals are usually hidden), kept as the originals.
      const shown = (list) => (list || []).map((e) => this._companionOf(info, e));
      const real = (list) => (list || []).map((e) => info.lights.find((l) => l.companion === e)?.entity_id || e);
      const pickLights = { entity: { multiple: true, include_entities: info.lights.map((l) => l.companion || l.entity_id) } };
      const leftOut = this._form([
        { name: "no_bonds", label: "Ignored by bonds", helper: "They can't be bonded. One that is in a bond now leaves it.", selector: pickLights },
        { name: "no_effects", label: "Ignored by effects", helper: "They play no Companion effects. In a bond they keep a steady light while the others play.", selector: pickLights },
      ], { no_bonds: shown(info.settings.no_bonds), no_effects: shown(info.settings.no_effects) }, async (v) => {
        leftOut.data = v;
        await saveSettings({ no_bonds: real(v.no_bonds), no_effects: real(v.no_effects) });
      });
      cards.push(
        el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Lights left out" })), el("div", { class: "card-content" }, leftOut)),
        el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Lights & Identity" })), el("div", { class: "card-content" }, lightSettings)),
        el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Bonding Defaults" })), el("div", { class: "card-content" }, bondSettings)));
      if (info.archive?.length) cards.push(this._removedLights(info));
    }
    view.replaceChildren(...this._questionAlerts(info.bonds), nav, ...cards);
  }

  _removedLights(info) {
    const rows = info.archive.map((a) => {
      const details = [a.entity_id, `Removed ${new Date(a.removed).toLocaleString()}`];
      if (a.bonded.length) details.push(`Bonded with ${a.bonded.join(", ")}`);
      if (a.calibrated.length) details.push(`Calibrated with ${a.calibrated.join(", ")}`);
      if (a.left_out.length) details.push(`Left out of ${a.left_out.map((k) => k === "no_bonds" ? "bonds" : "effects").join(" and ")}`);
      if (a.speed !== 1 || a.direction !== "forward") details.push(`Effects at ${a.speed}×, ${a.direction}`);
      if (a.modes) details.push(`Saved colours for ${a.modes} ${a.modes === 1 ? "mode" : "modes"}`);
      const open = () => this._archiveDialog(a, info.lights);
      return this._item({ icon: MDI.bulb, head: a.name, sub: details.join(" · "), onclick: open,
        end: el("div", { class: "buttons" },
          el("ha-button", { appearance: "plain", onclick: open }, "Import into…"),
          el("ha-button", { appearance: "plain", variant: "danger", onclick: () => this._archiveDialog(a, null) }, "Delete")) });
    });
    return el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Removed lights" })), el("div", { class: "list" }, rows));
  }

  _archiveDialog(a, lights) {
    let target = a.match;
    const options = lights?.map(({ entity_id }) => ({ value: entity_id, label: `${this._name(entity_id)} (${entity_id})` }));
    const form = lights?.length ? this._form([
      { name: "entity_id", label: "Light", required: true, selector: { select: { mode: "dropdown", options } } },
    ], { entity_id: target }, (v) => { target = v.entity_id; form.data = v; }) : null;
    this._modal(lights ? `Import “${a.name}” into…` : "Delete removed light?",
      el("p", { text: !lights ? `Delete “${a.name}” and its saved settings and calibration?` : !form ? "Set up a light first." :
        "This replaces the light’s settings and matching calibration pairs. It keeps its current bond or rejoins the old one if possible." }),
      form, el("div", { class: "buttons" },
        el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Cancel"),
        !lights || form ? el("ha-button", { variant: lights ? "brand" : "danger", onclick: async () => {
          if (lights && !target) { this._toast("Choose a light."); return; }
          const r = await this.ws(lights ? { type: "companion/archive/import", key: a.key, entity_id: target }
            : { type: "companion/archive/delete", key: a.key });
          this._closeModal();
          if (!r.ok) this._toast((r.problems || []).join(" "));
          this._renderBody();
        } }, lights ? "Import" : "Delete") : null));
  }

  // Which lights an effect is offered to: "all lights", "no light", or their names.
  _playsText(info, effectId) {
    const on = info.plays?.[effectId] || [];
    if (!on.length) return "no light can play it";
    return on.length >= info.lights.length ? "all lights" : on.map((e) => this._name(e)).join(", ");
  }

  _lightEffectSettingsModal(l) {
    let data = { speed: l.speed ?? 1.0, direction: l.direction || "forward" };
    const form = this._form([
      { name: "speed", label: "Effect speed", selector: { number: { mode: "slider", min: 0.1, max: 5, step: 0.1 } } },
      { name: "direction", label: "Effect direction", required: true, selector: { select: { mode: "dropdown", options: [
        { value: "forward", label: "Forward" },
        { value: "reverse", label: "Reverse" },
      ] } } },
    ], data, (v) => { data = v; form.data = v; });
    this._modal(this._name(l.entity_id), form, el("div", { class: "buttons" },
      el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Cancel"),
      el("ha-button", { onclick: async () => {
        await this.ws({ type: "companion/lights/effect_settings", entity_id: l.entity_id, speed: data.speed, direction: data.direction });
        this._closeModal();
        this._renderBody();
      } }, "Save")));
  }

  // What a light (or its bond) is doing, from its Companion light: its effect, "on, no effect" or "off".
  _modeText(entityId) {
    const w = Object.values(this._hass.states).find((s) => s.attributes.original === entityId);
    const s = w || this._hass.states[entityId];
    if (!s || s.state !== "on") return "off";
    return s.attributes.effect && s.attributes.effect !== "None" ? s.attributes.effect : "on, no effect";
  }
  _keepRule() { return this._lightsInfo?.settings?.bond_keep || "ask"; }

  // Lights bonds ignore (Settings), as originals and as Companion lights.
  _leftOutOfBonds(info) { return (info?.settings?.no_bonds || []).flatMap((e) => [e, this._companionOf(info, e)]); }

  _newBondDialog(view) {
    let picked = [], keep = "";
    const ask = this._keepRule() === "ask";
    const keepForm = () => this._form([{ name: "keep", label: "The bond keeps the mode of", selector: { select: { mode: "dropdown", options: picked.map((e) => ({ value: e, label: `${this._name(e)}: ${this._modeText(e)}` })) } } }],
      { keep: keep || picked[0] || "" }, (v) => { keep = v.keep; });
    const keepBox = el("div");
    const form = this._form([{ name: "entities", label: "Bond these", helper: `Two or more of one kind (lights with lights). Ones already bonded bring their bond along.${ask ? "" : ` The bond keeps ${this._keepRule() === "newest" ? "the last one's" : "the first one's"} mode (Settings).`}`, selector: { entity: { multiple: true, exclude_entities: this._leftOutOfBonds(this._lightsInfo), domain: ["light", "switch", "input_boolean", "fan", "siren", "humidifier", "number", "input_number", "select", "input_select", "cover"] } } }],
      { entities: [] }, (v) => { picked = v.entities || []; if (!picked.includes(keep)) keep = picked[0] || ""; if (ask) keepBox.replaceChildren(...(picked.length > 1 ? [keepForm()] : [])); });
    const buttons = el("div", { class: "buttons" },
      el("ha-button", { appearance: "plain", onclick: () => view ? this._close() : this._closeModal() }, "Cancel"),
      el("ha-button", { onclick: async () => {
        const rule = this._keepRule();
        const chosen = ask ? keep || picked[0] : picked.length > 1 ? (rule === "newest" ? picked[picked.length - 1] : picked[0]) : null;
        const r = await this.ws({ type: "companion/bonds/create", entity_ids: picked, keep: chosen });
        if (!r.ok) { this._toast(r.problems.join(" ")); return; }
        this._navigate(this._itemPath("bond", r.bond.id), !!view);
      } }, "Bond"));
    if (view) view.replaceChildren(el("ha-card", { header: "Bond" }, form, keepBox, buttons));
    else this._modal("Bond", form, keepBox, buttons);
  }

  async _bondEditor(view) {
    const ed = this._editing;
    const info = this._lightsInfo = await this.ws({ type: "companion/lights" });
    if (view !== this._view) return;
    if (!ed.originalId) return this._newBondDialog(view);
    const b = info.bonds.find((x) => x.id === ed.originalId);
    if (!b) return this._navigate("/lights", true);
    const s = { ...b.settings };
    const save = async (change) => { try { await this.ws({ type: "companion/bonds/settings", bond_id: b.id, settings: change }); } catch (e) { this._toast(e.message); } };
    const notifyOptions = Object.keys(this._hass.services?.notify || {}).filter((n) => n !== "send_message" && n !== "persistent_notification").sort().map((n) => ({ value: `notify.${n}`, label: n.replace(/^mobile_app_/, "Phone: ").replace(/_/g, " ") }));
    const follow = this._form([
      { name: "mode", label: "How they follow a change", required: true, selector: { select: { mode: "dropdown", options: BOND_MODES.map(([value, label]) => ({ value, label })) } } },
      { name: "delay", label: "Delay (seconds)", helper: "Wave: between one member and the next. Random: the longest a member waits.", selector: { number: { mode: "box", min: 0, max: 30, step: 0.1 } } },
      ...(b.kind === "light" ? [
        { name: "calibration", label: "Calibration", required: true, helper: "The bond's colours and brightness, from its members only. Ceiling: as vivid and bright as the best member can be (weaker ones do their most). Floor: as the weakest (better ones are held back, so all match). Average: in between. None: the same values to all.", selector: { select: { mode: "dropdown", options: CALIBRATIONS.map(([value, label]) => ({ value, label })) } } },
        { name: "effect_speed", label: "Effect speed", selector: { number: { mode: "slider", min: 0.1, max: 5, step: 0.1 } } },
        { name: "effect_direction", label: "Effect direction", required: true, selector: { select: { mode: "dropdown", options: [
          { value: "forward", label: "Forward" },
          { value: "reverse", label: "Reverse" },
          { value: "alternate", label: "Alternate (opposite per light in independent mode)" },
        ] } } },
        { name: "effect_spread", label: "Misalign / spread in independent mode", helper: "Stagger each light along the colour wheel or frames instead of mirroring.", selector: { boolean: {} } },
      ] : []),
    ], { mode: s.mode, delay: s.delay, calibration: s.calibration, effect_speed: s.effect_speed ?? 1.0, effect_direction: s.effect_direction || "forward", effect_spread: s.effect_spread !== false }, (v) => {
      follow.data = v;
      save({
        mode: v.mode,
        delay: v.delay,
        ...(v.calibration ? { calibration: v.calibration } : {}),
        ...(b.kind === "light" ? { effect_speed: v.effect_speed, effect_direction: v.effect_direction, effect_spread: v.effect_spread } : {}),
      });
    });
    const manual = this._form([
      { name: "manual", label: "When one of them is changed by hand", required: true, selector: { select: { mode: "dropdown", options: BOND_MANUAL.map(([value, label]) => ({ value, label })) } } },
      ...(s.manual === "ask" ? [
        { name: "notify", label: "Ask on these phones", helper: notifyOptions.length ? "The notification has buttons: Apply to all, Leave the bond, Undo." : "No notify actions found; Companion asks here only.", selector: { select: { multiple: true, mode: "dropdown", options: notifyOptions } } },
        { type: "grid", name: "", schema: [
          { name: "timeout", label: "Answer within (seconds)", selector: { number: { mode: "box", min: 10, max: 3600 } } },
          { name: "default", label: "Otherwise", required: true, selector: { select: { mode: "dropdown", options: BOND_CHOICES.map(([value, label]) => ({ value, label })) } } }] }] : []),
    ], { manual: s.manual, notify: s.notify, timeout: s.timeout, default: s.default }, async (v) => {
      manual.data = v;
      await save({ manual: v.manual, notify: v.notify || [], timeout: v.timeout, default: v.default });
      if (v.manual !== s.manual) this._renderBody();
    });
    const add = this._form([{ name: "add", label: "Add to the bond", selector: { entity: { domain: [b.kind], exclude_entities: [...b.members, ...this._leftOutOfBonds(info)] } } }], {}, async (v) => {
      if (!v.add) return;
      const join = async (keep) => {
        const r = await this.ws({ type: "companion/bonds/create", entity_ids: [b.members[0], v.add], keep });
        if (!r.ok) this._toast(r.problems.join(" ")); else this._renderBody();
      };
      const rule = this._keepRule();
      if (rule !== "ask") { join(rule === "newest" ? v.add : b.members[0]); return; }
      this._modal("Which mode should the bond keep?",
        el("div", { class: "list" },
          this._item({ icon: MDI.bond, head: `The bond's: ${this._modeText(b.members[0])}`, sub: b.name, onclick: () => { this._closeModal(); join(b.members[0]); } }),
          this._item({ icon: MDI.bulb, head: `${this._name(v.add)}'s: ${this._modeText(v.add)}`, sub: "the light joining", onclick: () => { this._closeModal(); join(v.add); } })),
        el("div", { class: "buttons" }, el("ha-button", { appearance: "plain", onclick: () => { this._closeModal(); this._renderBody(); } }, "Cancel")));
    });
    const members = b.members.map((m) => this._item({ icon: MDI.bulb, head: this._name(m), onclick: () => this._moreInfo(this._companionOf(info, m)),
      sub: b.kind !== "light" || b.settings.calibration === "none" ? m : b.calibrated[m] ? "calibrated" : "not calibrated with the others",
      end: el("ha-button", { appearance: "plain", size: "small", onclick: async () => { await this.ws({ type: "companion/bonds/leave", entity_ids: [m] }); this._renderBody(); } }, "Leave") }));
    const hints = (b.suggest || []).map(([x, y]) => el("ha-alert", { "alert-type": "info" }, `${this._name(x)} and ${this._name(y)} are only matched through other lights. Calibrate them directly for more precision.`,
      el("ha-button", { slot: "action", size: "small", appearance: "plain", onclick: () => this._openCalibration(x, y) }, "Calibrate")));
    const live = el("div");
    this._drawBondLive = async () => {
      const now = (await this.ws({ type: "companion/lights" })).bonds.find((x) => x.id === b.id);
      if (view !== this._view) return;
      if (!now) return this._navigate("/lights", true);
      // Any member controls the bond, but Home Assistant sends nothing to one that is unavailable.
      const first = this._companionOf(info, now.members.find((m) => !["unavailable", undefined].includes(this._hass.states[m]?.state)) || now.members[0]);
      const effects = now.kind === "light" ? ["None", ...info.effects.filter((e) => !info.plays || info.plays[e.id]?.some((x) => now.members.includes(x))).map((e) => e.name)] : [];
      const current = now.effect || "None";
      live.replaceChildren(...this._questionAlerts([now]), el("ha-card", {},
        el("div", { class: "card-header" }, el("h2", { text: "Right now" })),
        el("p", { class: "intro", text: `${now.members.length} members · ${this._bondLookText(now)}${now.steady?.length ? ` · steady: ${now.steady.map((m) => this._name(m)).join(", ")}` : ""}` }),
        el("div", { class: "card-content" },
          effects.length ? el("div", { class: "chips" }, effects.map((fx) => el("button", { class: `chip${fx === current ? " on" : ""}`, onclick: () => this._hass.callService("light", "turn_on", { entity_id: first, effect: fx }) }, fx))) : null,
          el("div", { class: "actions", style: "padding:12px 0 0;border:none" },
            el("ha-button", { onclick: () => this._hass.callService("homeassistant", now.look?.on ? "turn_off" : "turn_on", { entity_id: first }) }, now.look?.on ? "Turn off" : "Turn on"),
            el("ha-button", { appearance: "plain", onclick: () => this._moreInfo(first) }, "Brightness and colour…")))));
    };
    await this._drawBondLive();
    ed.titleEl && (ed.titleEl.textContent = b.name);
    view.replaceChildren(live, ...hints,
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Members" })),
        el("p", { class: "intro", text: "Changing any of them (or its Companion light) changes the bond. One that leaves goes back to how it was; with one member left the bond is gone." }),
        el("div", { class: "list" }, members), el("div", { class: "card-content" }, add)),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Following" })), el("div", { class: "card-content" }, follow)),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Changes by hand" })),
        el("p", { class: "intro", text: "Companion tells its own changes apart from changes made with a switch, an app, voice or another automation." }),
        el("div", { class: "card-content" }, manual)));
  }
  _moreInfo(entityId) { this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true })); }

  // ---- effects
  _effectEditor(view) {
    const ed = this._editing, e = ed.item;
    const details = this._form([
      { name: "name", label: "Name", required: true, selector: { text: {} } },
      { name: "id", label: "Id", selector: { text: {} } },
      { type: "grid", name: "", schema: [
        { name: "speed", label: "Speed", helper: "2 = twice as fast, 0.5 = half.", selector: { number: { mode: "box", min: 0.1, max: 10, step: 0.1 } } },
        { name: "order", label: "Frames play", required: true, selector: { select: { mode: "dropdown", options: [{ value: "random", label: "At random" }, { value: "sequence", label: "In order" }] } } }] },
      { name: "smooth", label: "Fade between frames", selector: { boolean: {} } },
      { name: "lights", label: "Lights that get it", required: true, helper: "In a bond, lights that don't get it keep a steady light.", selector: { select: { mode: "dropdown", options: EFFECT_LIGHTS.map(([value, label]) => ({ value, label })) } } },
    ], { name: e.name, id: e.id, speed: e.speed, order: e.order, smooth: e.smooth, lights: e.lights || "auto" }, (v) => {
      if (!ed.originalId && v.name !== e.name && (!e.id || e.id === slug(e.name))) v = { ...v, id: slug(v.name) };
      Object.assign(e, v); details.data = v;
    });
    const frames = this._form([{ name: "frames", label: "Frames", selector: { object: {} } }], { frames: e.frames }, (v) => { e.frames = Array.isArray(v.frames) ? v.frames : []; });
    let tryOn = this._tryLight || "";
    const tryForm = this._form([{ name: "light", label: "Light (or a bonded one: its whole bond)", selector: { entity: { domain: ["light"] } } }], { light: tryOn }, (v) => { tryOn = this._tryLight = v.light || ""; });
    const run = async (id) => { if (!tryOn) { this._toast("Pick a light first."); return; } const r = await this.ws({ type: "companion/effects/try", entity_id: tryOn, effect_id: id }); if (r?.ok === false) this._toast(r.problems.join(" ")); };
    view.replaceChildren(
      ...ed.problems.map((x) => this._alert("error", x)),
      el("ha-card", {}, el("div", { class: "card-header" }, ed.titleEl = el("h2", { text: ed.originalId ? e.name || "Effect" : "New effect" })), el("div", { class: "card-content" }, details)),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Frames" })),
        el("p", { class: "intro", text: "Each frame: hue (0–360) or hue_step (added to the last hue, for loops), saturation (0–100), or kelvin for white; brightness in % of the light's brightness; time in seconds. Each can be a number or [min, max] for a random value. Leave out hue and kelvin to keep the light's own colour. Lights get at most one command per pace (Settings), so very short frames are stretched." }),
        el("div", { class: "card-content" }, frames)),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Try it" })),
        el("p", { class: "intro", text: "Save first: this plays the saved version." }),
        el("div", { class: "card-content" }, tryForm,
          el("div", { class: "actions", style: "padding:12px 0 0;border:none" },
            el("ha-button", { onclick: () => ed.originalId ? run(ed.originalId) : this._toast("Save the effect first.") }, "Play"),
            el("ha-button", { appearance: "plain", onclick: () => run(null) }, "Stop")))));
  }

  // ---- calibration
  _openCalibration(a, b) {
    const pair = a && b && a !== b ? "/" + encodeURIComponent(a) + "/" + encodeURIComponent(b) : "";
    this._navigate("/lights/calibration" + pair, false, pair ? false : { a: a || "", b: b || "" });
  }

  // A saved point belongs to the slot (and step) it was saved in. Points saved before 3.0.1 have no slot:
  // they go to the nearest one, and to "pale" when both lights were below 95 % saturation.
  _calPoints(step) {
    const p = this._editing.pair, near = (list, v) => list.reduce((best, x) => (step === "color" || step === "curve" ? Math.min(Math.abs(x - v), 360 - Math.abs(x - v)) < Math.min(Math.abs(best - v), 360 - Math.abs(best - v)) : Math.abs(x - v) < Math.abs(best - v)) ? x : best, list[0]);
    if (step === "color" || step === "curve") {
      const kind = step === "color" ? "full" : "pale";
      return (p.color || []).map((c, i) => ({ c, i, slot: c.slot ?? near(CAL_HUES, c.a[0]), kind: c.kind || (Math.max(c.a[1], c.b[1]) >= 95 ? "full" : "pale") })).filter((x) => x.kind === kind);
    }
    const key = step === "white" ? "white" : "bright", slots = step === "white" ? CAL_WHITES : CAL_LEVELS;
    return (p[key] || []).map((c, i) => ({ c, i, slot: c.slot ?? near(slots, c.a) }));
  }

  _calibrationTargets() {
    const ed = this._editing;
    const slots = ed.step === "white" ? CAL_WHITES : ed.step === "bright" ? CAL_LEVELS : CAL_HUES;
    const slot = slots[((ed.i % slots.length) + slots.length) % slots.length];
    const hits = this._calPoints(ed.step).filter((x) => x.slot === slot);
    const hit = hits[hits.length - 1]?.c;
    const base = { slot, saved: hits.length, count: slots.length };
    if (ed.step === "color" || ed.step === "curve") {
      const s = ed.step === "color" ? 100 : 50;
      return { ...base, label: `Hue ${slot}°`, A: { hs: [slot, hit ? hit.a[1] : s] }, B: { hs: hit ? [...hit.b] : [slot, s] } };
    }
    if (ed.step === "white") return { ...base, label: `${slot} K`, A: { k: slot }, B: { k: hit ? hit.b : slot } };
    return { ...base, label: `${Math.round(slot / 2.55)} %`, A: { bri: hit ? hit.a : slot }, B: { bri: hit ? hit.b : slot } };
  }

  _calibrationEditor(view) {
    const ed = this._editing;
    const pick = this._form([{ type: "grid", name: "", schema: [
      { name: "a", label: "Light A", selector: { entity: { domain: ["light"] } } },
      { name: "b", label: "Light B", selector: { entity: { domain: ["light"] } } }] }],
    { a: ed.a, b: ed.b }, (v) => {
      if (v.a === ed.a && v.b === ed.b) return;
      if ((v.a && v.b && v.a !== v.b) || !this._picker) return this._openCalibration(v.a, v.b);
      ed.a = v.a || ""; ed.b = v.b || ""; pick.data = v;
    });
    const head = el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Calibrate two lights" })),
      el("p", { class: "intro", text: "Pick two lights you can see at once. While here, their bonds and effects leave them alone." }), el("div", { class: "card-content" }, pick));
    if (!ed.a || !ed.b || ed.a === ed.b) { view.replaceChildren(head); return; }
    const t = this._calibrationTargets();
    ed.A = ed.A || t.A; ed.B = ed.B || t.B;
    const look = (x) => x.hs ? { hs_color: x.hs, brightness: 200 } : x.k ? { color_temp_kelvin: x.k, brightness: 200 } : { brightness: x.bri, color_temp_kelvin: 4000 };
    const show = (which) => this.ws({ type: "companion/calibration/show", entity_id: which === "A" ? ed.a : ed.b, look: look(ed[which]) });
    const sliders = (which) => {
      const x = ed[which];
      const locked = which === "A";  // A stays on the slot; only its saturation or brightness can go down
      const schema = x.hs ? [
        ...(locked ? [] : [{ name: "h", label: "Hue", selector: { number: { mode: "slider", min: 0, max: 359, step: 1 } } }]),
        { name: "s", label: "Saturation", selector: { number: { mode: "slider", min: 1, max: 100, step: 1 } } }]
        : x.k ? (locked ? [] : [{ name: "k", label: "White (kelvin)", selector: { number: { mode: "slider", min: 1800, max: 6800, step: 50 } } }])
        : [{ name: "bri", label: "Brightness", selector: { number: { mode: "slider", min: 1, max: 255, step: 1 } } }];
      const data = x.hs ? { h: x.hs[0], s: x.hs[1] } : x.k ? { k: x.k } : { bri: x.bri };
      const f = this._form(schema, data, (v) => { f.data = v; ed[which] = x.hs ? { hs: [locked ? x.hs[0] : v.h, v.s] } : x.k ? { k: locked ? x.k : v.k } : { bri: v.bri }; show(which); });
      const note = locked ? el("p", { class: "hint", text: x.hs ? `Hue fixed at ${x.hs[0]}°. Lower its saturation only if A is the more vivid one.` : x.k ? `Fixed at ${x.k} K.` : "Lower it only if A is the brighter one." }) : null;
      return el("div", { class: "cal-side" }, el("h3", { text: `${which}: ${this._name(which === "A" ? ed.a : ed.b)}` }), note, schema.length ? f : null);
    };
    const steps = [["color", "Colours"], ["curve", "Pale colours"], ["white", "Whites"], ["bright", "Brightness"]];
    const store = async () => {
      const p = ed.pair;
      await this.ws({ type: "companion/calibration/save", pair: { a: ed.a, b: ed.b, color: p.color || [], bright: p.bright || [], white: p.white || [] } });
    };
    const save = async () => {
      const p = ed.pair, mine = new Set(this._calPoints(ed.step).filter((x) => x.slot === t.slot).map((x) => x.i));
      if (ed.step === "color" || ed.step === "curve") {
        p.color = (p.color || []).filter((_, i) => !mine.has(i));
        p.color.push({ a: [...ed.A.hs], b: [...ed.B.hs], slot: t.slot, kind: ed.step === "color" ? "full" : "pale" });
      } else {
        const key = ed.step === "white" ? "white" : "bright";
        p[key] = (p[key] || []).filter((_, i) => !mine.has(i));
        p[key].push(ed.step === "white" ? { a: ed.A.k, b: ed.B.k, slot: t.slot } : { a: ed.A.bri, b: ed.B.bri, slot: t.slot });
      }
      await store();
      this._toast(`Saved ${t.label}.`);
      ed.i += 1; ed.A = ed.B = null; this._renderBody();
    };
    const remove = async (step, i) => {
      const key = step === "white" ? "white" : step === "bright" ? "bright" : "color";
      ed.pair[key] = (ed.pair[key] || []).filter((_, j) => j !== i);
      await store(); ed.A = ed.B = null; this._renderBody();
    };
    const fmt = (step, x) => step === "white" ? `${x.slot} K: A ${x.c.a} K = B ${x.c.b} K` : step === "bright" ? `${Math.round(x.slot / 2.55)} %: A ${x.c.a} = B ${x.c.b}`
      : `${x.slot}°: A ${x.c.a[0]}° ${x.c.a[1]} % = B ${x.c.b[0]}° ${x.c.b[1]} %`;
    const points = this._calPoints(ed.step).sort((x, y) => x.slot - y.slot);
    const dupes = new Set(points.map((x) => x.slot).filter((v, i, all) => all.indexOf(v) !== i));
    const list = el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: `Saved points (${new Set(points.map((x) => x.slot)).size} of ${t.count})` })),
      dupes.size ? el("p", { class: "intro", text: "Some slots have more than one point (saved before 3.0.1, when A's hue could move). Saving that slot again keeps only the new one; or delete the wrong one here." }) : null,
      points.length ? el("div", { class: "list" }, points.map((x) => this._item({ icon: MDI.calibrate, head: fmt(ed.step, x), sub: dupes.has(x.slot) ? "same slot as another point" : "", onclick: () => go(ed.step, (ed.step === "white" ? CAL_WHITES : ed.step === "bright" ? CAL_LEVELS : CAL_HUES).indexOf(x.slot)),
        end: el("ha-icon-button", { ".path": MDI.delete, ".label": "Delete", title: "Delete", onclick: () => remove(ed.step, x.i) }) }))) : el("div", { class: "empty", text: "None in this step yet." }));
    const go = (step, i) => { ed.step = step; ed.i = i; ed.A = ed.B = null; this._renderBody(); };
    const help = {
      color: "Both show this colour at full saturation. Turn B's hue until the colours match. Then lower the saturation of the more vivid one (B, or A if A is stronger) until both look equally strong. One direction is enough: Companion uses it both ways.",
      curve: "Both at half saturation (do a few hues). Move B's saturation until it looks as pale as A. Bulbs that only get colourful near the top need this.",
      white: "Move B's white until it matches A's tone.",
      bright: "Move B's brightness until it looks as bright as A.",
    }[ed.step];
    const card = el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: `${steps.find(([s]) => s === ed.step)[1]}: ${t.label}${t.saved ? " (saved)" : ""}` })),
      el("div", { class: "chips", style: "padding:0 16px 8px" }, steps.map(([s, label]) => el("button", { class: `chip${s === ed.step ? " on" : ""}`, onclick: () => go(s, 0) }, label))),
      el("p", { class: "intro", text: help }),
      el("div", { class: "card-content cal" }, sliders("A"), sliders("B")),
      el("div", { class: "actions" },
        el("ha-button", { appearance: "plain", onclick: () => go(ed.step, (ed.i + t.count - 1) % t.count) }, "Previous"),
        el("ha-button", { appearance: "plain", onclick: () => go(ed.step, ed.i + 1) }, "Skip"),
        el("ha-button", { onclick: save }, "They match: save")));
    show("A"); show("B");
    view.replaceChildren(head, card, list);
  }

  // ---------------------------------------------------------------- timeline
  async _timeline(view) {
    const autos = await this.ws({ type: "companion/list", kind: "automation" });
    this._tl = this._tl || { automation: "", kind: "", days: "2", q: "" };
    if (this._timelineFilter) { this._tl.automation = this._timelineFilter; this._timelineFilter = null; }
    const f = this._tl;
    const list = el("div");
    let typing;
    const load = async () => {
      const recs = await this.ws({ type: "companion/traces", automation: f.automation || "", kind: f.kind || "", days: Number(f.days) || 2, q: f.q || "", limit: 600 });
      list.replaceChildren();
      if (!recs.length) { list.append(el("div", { class: "empty", text: "Nothing recorded for this filter yet. Runs appear here when an automation is triggered." })); return; }
      let day = "", lastRun = "";
      for (const r of recs) {
        const d = new Date(r.time).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
        if (d !== day) { day = d; list.append(el("div", { class: "day", text: d })); lastRun = ""; }
        const runKey = r.automation + "#" + r.run;
        const chips = el("div", { class: "chips" }, el("span", { class: "chip", text: r.automation }));
        if (r.kind === "trigger") chips.append(el("span", { class: "chip", text: "trigger" }));
        if (r.kind === "condition") chips.append(el("span", { class: "chip " + (r.passed ? "ok" : "warn"), text: r.passed ? "condition met" : "condition not met" }));
        if (r.kind === "action") chips.append(el("span", { class: "chip " + (r.dryRun ? "dry" : "ok"), text: r.dryRun ? "dry run" : "action" }));
        if (r.kind === "error") chips.append(el("span", { class: "chip bad", text: "error" }));
        const text = r.kind === "action" ? `${r.service} → ${r.entity}` : r.text;
        list.append(el("div", { class: "ev" + (lastRun && runKey !== lastRun ? " newrun" : "") }, el("time", { text: fmtTime(r.time) }),
          el("div", {}, chips, el("div", { class: "txt", text }), r.kind === "action" && r.text && r.text !== "no data" ? el("div", { class: "sub", text: r.text }) : null)));
        lastRun = runKey;
      }
    };
    const names = [...new Set(autos.map((a) => a.name))];
    const filters = this._form([
      { type: "grid", name: "", schema: [
        { name: "automation", label: "Automation", selector: { select: { mode: "dropdown", options: [{ value: "", label: "All automations" }, ...names.map((n) => ({ value: n, label: n }))] } } },
        { name: "kind", label: "Show", selector: { select: { mode: "dropdown", options: [["", "Everything"], ["trigger", "Triggers"], ["condition", "Conditions"], ["action", "Actions"], ["error", "Errors"]].map(([value, label]) => ({ value, label })) } } },
        { name: "days", label: "Period", selector: { select: { mode: "dropdown", options: [["1", "Today"], ["2", "2 days"], ["7", "7 days"], ["14", "14 days"]].map(([value, label]) => ({ value, label })) } } },
      ] },
      { name: "q", label: "Search text or entity", selector: { text: {} } },
    ], { ...f }, (v) => { const typed = v.q !== f.q; Object.assign(f, v); clearTimeout(typing); typing = setTimeout(load, typed ? 300 : 0); });
    view.replaceChildren(el("ha-card", {},
      el("div", { class: "card-header" }, el("h2", { text: "Timeline" }), el("ha-button", { appearance: "plain", variant: "danger", onclick: () => this._modal("Clear history?", el("p", { text: "All recorded runs are deleted. Automations are not affected." }),
        el("div", { class: "buttons" }, el("ha-button", { appearance: "plain", onclick: () => this._closeModal() }, "Cancel"),
          el("ha-button", { variant: "danger", onclick: async () => { await this.ws({ type: "companion/traces/clear" }); this._closeModal(); load(); } }, "Clear history"))) }, "Clear history")),
      el("div", { class: "filters" }, filters), list));
    await load();
  }

  // ---------------------------------------------------------------- map
  async _map(view) {
    const m = await this.ws({ type: "companion/manifest" });
    const conflicted = new Set((m.conflicts || []).map((c) => c.entity));
    const label = (ref) => {
      if (!ref.includes(":")) return this._name(ref);
      const [kind, id] = ref.split(":");
      return this._targetText({ [{ area: "area_id", device: "device_id", floor: "floor_id", label: "label_id", pool: "pool_id" }[kind]]: [id] });
    };
    const chip = (ref) => el("span", { class: "chip entity" + (conflicted.has(ref) ? " conf" : ""), title: ref, text: label(ref) });
    const box = el("div");
    let filter = "";
    const draw = () => {
      const q = filter.toLowerCase();
      const autos = (m.automations || []).filter((a) => !q || a.reads.concat(a.writes).some((r) => r.toLowerCase().includes(q) || label(r).toLowerCase().includes(q)));
      box.replaceChildren(
        ...(m.conflicts || []).map((c) => this._alert("error", `Conflict: ${label(c.entity)} is changed by ${c.automations.join(" and ")}.`)),
        ...(autos.length ? autos.map((a) => el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: a.name })),
          el("p", { class: "intro", text: `Changes (${a.writes.length})` }), el("div", { class: "members" }, a.writes.map(chip)),
          el("p", { class: "intro", text: `Reads (${a.reads.length})` }), el("div", { class: "members" }, a.reads.map(chip))))
          : [el("ha-card", {}, el("div", { class: "empty", text: q ? `No automation uses “${filter}”.` : "Nothing yet. Automations appear here once NetDaemon runs them." }))]));
    };
    view.replaceChildren(el("ha-card", {}, el("div", { class: "filters", style: "padding-bottom:16px" },
      this._form([{ name: "q", label: "Which automations use… (entity, area, pool)", selector: { text: {} } }], { q: "" }, (v) => { filter = v.q || ""; draw(); }))), box);
    draw();
  }

  // ---------------------------------------------------------------- status
  async _status(view) {
    const [st, nd] = await Promise.all([this.ws({ type: "companion/status" }), this.ws({ type: "companion/netdaemon" })]);
    const rows = (pairs) => el("div", { class: "kv" }, pairs.map(([k, v]) => el("div", { class: "row" }, el("span", { class: "label", text: k }), el("span", { class: "value", text: v ?? "—" }))));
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
    const btn = (label, onclick, disabled) => el("ha-button", { appearance: "plain", ".disabled": !!disabled, onclick }, label);
    view.replaceChildren(
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "Companion" })),
        rows([["Version", st.version], ["Automations", String(st.automations)], ["Pools", String(st.pools)], ["NetDaemon folder", st.netdaemon_folder],
          ["Pending changes", st.pending?.length ? String(st.pending.length) : "none"],
          ["Last applied", dep.time ? `${fmtWhen(dep.time)} · ${dep.reason}` : "—"], ["Changed files", dep.error ? "failed: " + dep.error : dep.changed ? String(dep.changed.length) : "—"]]),
        problems.length ? el("div", { class: "card-content" }, problems.map(([id, errs]) => this._alert("warning", `${id}: ${errs.join(" ")}`))) : null,
        el("div", { class: "actions" }, btn("Review and apply…", () => this._applyDialog(), !st.pending?.length))),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "NetDaemon" })),
        nd.found ? rows([["Add-on", nd.slug], ["State", nd.state], ["Version", nd.version], ["App folder", nd.folder + (nd.configured ? " ✓" : ` (should be ${nd.expected_folder})`)], ["App assembly", nd.assembly || "empty (source mode) ✓"]])
          : el("p", { class: "intro", text: nd.message || "The NetDaemon V6 add-on is not installed." }),
        el("div", { class: "actions" }, btn("Point NetDaemon here", () => this._ndAction("configure"), !nd.found || nd.configured), btn("Restart NetDaemon", () => this._ndAction("restart"), !nd.found))),
      el("ha-card", {}, el("div", { class: "card-header" }, el("h2", { text: "NetDaemon log" })),
        el("div", { class: "filters", style: "padding-bottom:8px" }, this._form([{ name: "important", label: "Only errors, warnings and traces", selector: { boolean: {} } }], { important: true }, (v) => { important = v.important; loadLog(); })),
        logBox));
    loadLog();
  }
}

// If Companion was updated while this page was open, the page loads again (once): see defineOnce.
defineOnce("companion-panel", CompanionPanel, "companion-reloaded");
