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
    sunrise/sunset (with offset), Home Assistant event, repeat, NetDaemon start.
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
- **Shapes and collections:** a shape is a blueprint for pools (named slots such as switch and power).
  A pool with a shape fills the slots; a collection holds pools of one shape. An automation can run **for
  each** member and use its slots ("its power", `run.Slot("power")` in C#).
- **Bonds:** live groups of lights, switches, numbers, selects or covers (like with like) that change
  together, members added one by one or from pools (live), all at once, as a wave, at random
  moments, or independently. Lights join and leave on the go (and go back to how they were when they
  leave). Effects such as Fireplace run across the bond. A change made by hand can be applied to all, kept,
  undone, or make the light leave, or Companion asks on your phone. Each bond is a light in Home Assistant;
  use `companion.bond_join` / `bond_leave` / `bond_dissolve` in scripts and dashboards.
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
| `shapes/*.yaml` | Your shapes (pool blueprints). |
| `bonds/*.yaml` | Your bonds' settings (who is in them and their saved states are kept by Home Assistant). |
| `traces/*.jsonl`, `manifest.json` | What ran and why (kept 14 days), and the map. |

NetDaemon compiles all automations together. If a **C# block** has a mistake, none of them run until it's
fixed. Companion shows the compiler error at the top of the panel.

## Repository layout

| Path | What |
|---|---|
| `custom_components/companion/` | The integration: setup, websocket API (`__init__.py`), files and deploys (`store.py`), NetDaemon via the Supervisor (`supervisor.py`), YAML → model and C# (`generator.py`), kill switches (`switch.py`), bonds (`bonds.py`, `bond_logic.py`, `light.py`, `select.py`) |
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
