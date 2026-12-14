# Companion

A Home Assistant integration for building **NetDaemon** automations in Home Assistant itself, with Home
Assistant's own controls, and for seeing exactly what they did and why.

- **Build:** *When* → *And if* → *Then do*, using the same target, action, state, time and duration
  pickers as Home Assistant's automation editor, plus C# where you need it. It follows your theme.
- **Pools:** reusable lists of entities, built from rows of entities, areas, devices, floors, labels and
  other pools (each row optionally only some kinds), minus rows you leave out. They stay up to date, and
  work in triggers, conditions, actions, other pools and C#.
- **Run:** Companion turns everything into NetDaemon C#, and the official NetDaemon add-on runs it.
- **Understand:** every run is traced. You see which trigger fired, what each condition saw, and what was done.

It ships no automations of its own. Yours are YAML files in `/config/companion` that you can export and
import.

## Install

1. **NetDaemon:** Settings → Add-ons → Add-on store → ⋮ → Repositories → add
   `https://github.com/net-daemon/homeassistant-addon`, then install and start **NetDaemon V6 (.NET 10)**.
2. **Companion, through HACS:** HACS → ⋮ → Custom repositories → add
   `https://github.com/Alecs1710/ha-netdaemon-companion` as type **Integration** → download **Companion**
   → restart Home Assistant.
3. **Add the integration:** Settings → Devices & services → Add integration → **Companion**.
   **Companion** appears in the sidebar.
4. Open it. If it says NetDaemon is not using its folder, click **Point NetDaemon here**.

**Upgrading from the Companion add-on (0.3):** your automations stay where they are
(`/config/companion/automations`) and keep working. After the integration runs, uninstall the
Companion add-on and remove this repository from the add-on store's repositories.

## Using it

- **Automations:** create, edit, pause and delete automations. New ones start in **dry run**:
  they show in the Timeline what they would do without doing it. Untick it when you trust them.
  - Triggers: state or attribute change (from/to, "stays for"), number above/below, time of day,
    sunrise/sunset (with offset), Home Assistant event, repeat, NetDaemon start. A device that was
    unavailable and comes back different counts as a change; **Also when it comes back** starts a run
    even if it is the same as before.
  - Conditions: state, number (any of / all of), time window, C# expression.
  - Actions: any Home Assistant action, wait, **wait until** (with a time limit), **repeat** (forever,
    while, until, N times), **if / else**, **stop here**, C# code.
  - **Live:** the list shows what each automation is doing right now, or that it is paused.
  - **Earlier versions:** every save keeps the previous one; load it back from the editor.
  - **Run modes:** what happens when it triggers while still running (ignore, restart, queue, both).
  - **Run now** / **Stop** buttons; **Preview** shows what NetDaemon runs.
- **Kill switches:** each automation has a switch in Home Assistant (`switch.companion_…`), plus
  **All automations**. Off pauses it at once and stops what it is doing (loops too), without a restart.
- **Pools:** pick entities, devices, areas, floors, labels and other pools with Home Assistant's own
  picker. Leave things out with the picker's **Exclude target**, or whole pools with **Leave out pools**.
  **Member of** puts a pool inside other pools. The editor shows what is in the pool right now.
  - Like Home Assistant, a device, area, floor or label leaves out settings, diagnostic and hidden
    entities; add one as an entity to include it anyway.
  - An action on a pool only reaches entities of its own kind: `light.turn_off` on a pool only turns off
    its lights.
  - In C#, use `Pools.Entities("id")` or `run.Pool("id")`.
- **Blueprints and same-type pools:** a blueprint is the layout of a pool (named slots such as switch and
  power). A pool made from a blueprint fills the slots. A pool can **require the same type**: everything in
  it must be like its first element (only lights, or only pools made from one blueprint), and areas or
  devices then add only that kind. An automation can run **for each** pool in such a pool and use its
  slots ("its power", `run.Slot("power")` in C#; `Pools.Slot("desk_plug", "power")` for any other pool).
  - A slot can also be **an entity Companion makes**: a choice, a number, an on/off switch or a text to show.
    Each pool gets its own, on the device of another slot's entity (a plug's mode on the plug itself), so no
    separate helpers are needed. Change them like any entity, or with `run.Set(entity, value)` in C#; a text
    with the action `companion.set_value`.
- **Companion lights:** every light gets a Companion light on the same device: the same light, plus
  Companion's effects and bonds, and **pacing** (at most one command per light every 0.5 s by default;
  newer commands replace waiting ones, so sliders and effects can't flood Zigbee or Wi-Fi). Optionally hide
  the originals.
- **Effects** are files you edit in the panel: frames of colour (hue, or a hue step for loops), white or
  brightness, each a value or a random range, with times, played in order or at random, faded or not, at
  any **speed**. Fireplace, Candle, Breathe and Color loop come as editable examples. Each effect is offered
  only to lights that can play it (worked out from its frames, or as you set); in a bond, the others keep a
  steady light.
- **Bonds:** entities of one kind that change together: all at once, as a wave, at random moments, or
  each running its own copy of an effect. Bonds have no names: bond a light with another (in the panel, with
  `companion.bond`, or with the **Companion bond** feature on any light tile card) and they are bonded;
  bond one with a bonded light and it joins (bonds merge); one left alone is no longer bonded. Leaving puts
  a member back as it was. A change made by hand can be applied to all, kept, undone, or make it leave, or
  Companion asks on your phone. Use `companion.bond`, `companion.unbond` and `companion.bond_settings`.
- **On the dashboard:** the **Companion lights** card shows each bond as one tile and every other light as
  its own, and follows as bonds change.
- **Lights left out:** lights that bonds, effects or both ignore (Lights → Settings).
- **Calibration:** match two lights by eye (colours, pale colours, whites, brightness) and Companion learns
  how to make them look alike. Calibrations chain (A~B and B~C match A and C; the panel suggests calibrating
  them directly). Each bond uses only its members: **ceiling** is as vivid and bright as its best member,
  **floor** as its weakest (so all match), **average** in between, or **none**.
- **Export / Import:** a `.yaml` file per automation or pool. An automation's export includes the pools
  it uses. Import reuses identical pools and renames different ones.
- **Timeline:** every run, grouped: the trigger, each condition (met or not, with the actual values), and
  each action. Filter by automation and search.
- **Map:** which automation reads or changes what, with **conflicts** (two automations changing the same
  entity) highlighted.
- **Pending changes:** saving never touches NetDaemon. **Review and apply…** (in the notice at the
  top) lists the changes and applies them. Most apply within seconds without restarting NetDaemon; only
  new C# (and Companion updates) needs a restart, and the dialog says so first. **Discard them** puts
  everything back as last applied.
- **Status:** versions, pending changes, the last apply, NetDaemon's settings and log, **Review and
  apply…** and **Restart NetDaemon**.

### What lives where (in `/config/companion`)

| Path | What |
|---|---|
| `automations/*.yaml`, `pools/*.yaml` | Your automations and pools: the source. Export and import these. |
| `netdaemon/runtime/` | The C# runtime shipped with Companion, copied here when you apply. |
| `netdaemon/model.json` | Your automations and pools as NetDaemon runs them; reloaded live. Don't edit it. |
| `netdaemon/automations/Code.cs` | Your C# blocks, compiled by NetDaemon. Don't edit it. |
| `shapes/*.yaml` | Your pool blueprints. |
| `effects/*.yaml` | Your light effects (edit them in the panel or here). |

Bonds, calibration and light settings are kept by Home Assistant (`.storage/companion.*`).
| `traces/*.jsonl`, `manifest.json` | What ran and why (kept 14 days), and the map. |

NetDaemon compiles all automations together. If a **C# block** has a mistake, none of them run until it's
fixed. Companion shows the compiler error at the top of the panel.

## Repository layout

| Path | What |
|---|---|
| `custom_components/companion/` | The integration: setup, websocket API (`__init__.py`), files and deploys (`store.py`), NetDaemon via the Supervisor (`supervisor.py`), YAML → model and C# (`generator.py`), kill switches (`switch.py`), lights and bonds (`lights.py` drivers and pacing, `light.py` Companion lights, `bonds.py`, `bond_logic.py`, `effects.py`, `calibration.py`); the dashboard card and the tile feature are in `frontend/companion-features.js` |
| `custom_components/companion/frontend/` | The sidebar panel (`companion-panel.js`), using Home Assistant's own elements |
| `custom_components/companion/runtime/` | C# runtime: `Companion.Runtime` (triggers, conditions, actions, targets, pools) and `Companion.Tracing` |
| `tests/generator/` | Python tests for the generator and store, sample automations and pools |
| `tests/Companion.Tests/` | Runtime, pool and tracing tests, plus a compile of the runtime and generated samples the way NetDaemon does it |
| `dev/Automations.csproj` | Builds the runtime locally against the NetDaemon packages |

## Develop

Requires the .NET 10 SDK, Python 3 with PyYAML, and Node.js.

```bash
python3 -m unittest discover -s tests/generator
node --check custom_components/companion/frontend/companion-panel.js
python3 tests/generator/generate_samples.py /tmp/generated
COMPANION_GENERATED=/tmp/generated dotnet test ha-netdaemon-companion.slnx
```

Keep the NetDaemon package versions in `dev/Automations.csproj` equal to the NetDaemon add-on's version.
Dependabot opens a pull request when a new one is out.

## Releasing

Automatic. When `version` in `custom_components/companion/manifest.json` changes on `main`, the Release
workflow tests that commit and publishes a GitHub release with that version's section of `CHANGELOG.md`.
HACS then offers the update. Pushes that don't change the version are not released.
