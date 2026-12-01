# ha-netdaemon-companion

Home Assistant automations written for **NetDaemon** (C#). They run on the official NetDaemon add-on in
**source mode**: the add-on compiles the `.cs` files in `netdaemon/` itself, with no DLLs, no custom
add-on and no build step on your side.

## Layout

| Path | What | Deployed to HA? |
|---|---|---|
| `companion/` | The Companion add-on: syncs automations from GitHub, web UI | as an add-on |
| `netdaemon/` | All automation code and its YAML settings. The NetDaemon add-on points here. | **Yes** |
| `netdaemon/Charging/` | Smart charging for the plugs (first automation) | yes |
| `dev/Automations.csproj` | Builds `netdaemon/` locally for editors and tests | no |
| `tests/` | Unit tests, plus a check that compiles `netdaemon/` exactly like source mode does | no |

Source mode compiles **every** `.cs` file under its folder, so nothing but automation code goes in
`netdaemon/`. A test enforces that.

## Install (once)

Two add-ons: **NetDaemon** runs your automations, and **Companion** (from this repository) downloads
them from GitHub and keeps them up to date. No terminal needed.

1. **Add both repositories.** Go to Settings → Add-ons → Add-on store → ⋮ → Repositories and add:
   - `https://github.com/net-daemon/homeassistant-addon`
   - `https://github.com/Alecs1710/ha-netdaemon-companion`
2. **Install NetDaemon V6 (.NET 10).** On its Configuration tab:
   - `app_config_folder`: `/config/ha-netdaemon-companion/netdaemon`
   - `app_assembly`: leave **empty**. Empty selects source mode.

   Don't start it yet.
3. **Create two toggles** (Settings → Devices & services → Helpers → Create helper → Toggle):
   - `Carga NetDaemon Activa` → `input_boolean.carga_netdaemon_activa`. This is the engine on/off switch.
     Leave it **off** for now.
   - `Carga NetDaemon Dry Run` → `input_boolean.carga_netdaemon_dry_run`. Turn it **on**.
4. **Install Companion and start it.** Its log shows it downloading the automations into
   `/config/ha-netdaemon-companion`. It warns if NetDaemon's settings from step 2 are wrong.
5. **Start NetDaemon** and open its Log tab. You should see the apps being compiled, then
   `Charging app started: 5 plugs, 4 devices, DRY-RUN`.

## The Companion web UI

Open it with **Open Web UI** on the add-on page, or from **Companion** in the sidebar.

- **Overview**: installed and newest release, NetDaemon's state, **Check for updates now**,
  **Restart NetDaemon**, warnings about wrong settings, conflicts and recent errors.
- **Timeline**: every decision and action with its reason, filterable by automation, part (e.g. a plug)
  and kind, and searchable. Click an action to see the values it was based on.
- **Map**: which automations read or change which entities. Search an entity to see who uses it.
- **NetDaemon log**: errors, warnings and trace lines, without leaving Companion.

## Update

Automatic. Companion checks GitHub every 6 hours, and when there is a new **release** it downloads it and
restarts NetDaemon. To update right away, restart Companion.

Companion's **Version** option chooses what runs at home:
- `latest` (default): the newest release.
- A release such as `0.2.0`: stay on it, or roll back to it.
- A branch such as `main`: try unreleased work.

### Publishing a release

1. Set `version` in `companion/config.yaml` to the new number, e.g. `0.3.0`, and add an entry to
   `companion/CHANGELOG.md`.
2. On GitHub, open **Releases → Draft a new release**. Type the same number as the tag (`0.3.0`;
   `v0.3.0` works too), choose **Create new tag on publish**, target `main`, and **Publish**.

The Release workflow tests it, checks that the tag matches the add-on version, and publishes the GitHub
release. HA then offers the Companion update, and Companion installs the new automations.

Don't edit files in `/config/ha-netdaemon-companion` on the HA box: Companion stops updating if it finds
local edits. Change them on GitHub instead.

## Charging: trying it safely

1. With dry run **on**, turn `Carga NetDaemon Activa` **on**. The log shows `[DRY-RUN] ... would ...`
   lines next to what your old YAML automations really do. Compare for a few days.
2. Disable the old automations, otherwise both will fight over the plugs:
   `automation.carga_inteligente_{mesa,portatil,tablet,cama,maria}`,
   `automation.carga_apagado_por_limite_de_bateria_80_o_100`, `automation.carga_apagado_en_reposo_1_8w`.
   Keep `automation.carga_reset_modo_salida_al_salir_de_casa`.
3. Turn `Carga NetDaemon Dry Run` **off**. It takes effect immediately, with no restart.

To stop it at any time, turn `Carga NetDaemon Activa` off. Plugs are left as they are.

### How the charging automation behaves

Each plug follows its `input_select.modo_enchufe_*`:

- **Manual**: never touched. An unknown or unavailable mode is also treated as Manual.
- **Estacion de Trabajo**: kept on.
- **Carga Inteligente**:
  - **On**: a device that goes on charger while the plug draws power is attributed to that plug.
    - The plug is cut when that device reaches its limit (`input_number.limite_bateria_*`, or 100 % while
      "Salir de casa" is on and the device's `salir_cargar_*_al_100` is on).
    - If no attributed device is charging and power stays under `carga_umbral_reposo` for
      `carga_tiempo_reposo`, the plug is cut.
  - **Off, full**: re-armed only when the device drops to `limit − carga_histeresis_reconexion`, or when
    "Salir de casa" asks for 100 %. There is no timer.
  - **Off, idle**: switched on every 60 minutes to find a device that was plugged in while the plug was off.
  - Every "off" respects `carga_cooldown_antirebote`. Manual on/off by you is accepted.
- Laptops work like phones: for the Legion, `powerline_status = Online` means "on charger".

| Bug in the old blueprint | Test |
|---|---|
| María's plug stuck off after "Dispositivo Externo"/"Suspension" | `Idle_plug_is_cut_and_then_probed_so_it_never_stays_off` |
| Legion never detected (`Online` ≠ `charging`) | `Laptop_on_powerline_is_detected_like_any_device` |
| Hourly re-arm with the battery still near the limit | `Full_plug_is_not_rearmed_on_a_timer_only_after_hysteresis` |
| Departure mode could not charge some devices to 100 % | `Leaving_home_rearms_a_full_device_and_charges_it_to_100` |

Known limits:
- Memory is in-process: after a restart, plugs that are off wait for the cool-down and are then probed.
- A device is attributed to a plug by timing.
- There is no "Salir: cargar Legion al 100 %" helper yet.

## Traces: what happened and why

Every automation reports to the tracing layer in `netdaemon/Companion/Tracing/`:

- **Decisions.** How the automation sees each part it controls, written only when it changes:
  `Charging/maria: Apagado por reposo desde las 12:15; se enciende para comprobar a las 13:15`.
- **Actions.** Every switch it flips, or would flip in dry run, with the reason and the values it saw:
  battery, power, limit, mode.
- **Errors and notes.** Configuration problems, failures, enable and disable.

They go to two places:

- **The NetDaemon log**, as `[trace] ...` lines.
- **`/config/companion/`** (in HA backups):
  - `traces/YYYY-MM-DD.jsonl`: one JSON record per line, kept 14 days.
  - `manifest.json`: every automation with the entities it reads and writes, plus **conflicts**
    (an entity written by more than one automation). Conflicts are also logged as warnings.

A new automation joins by declaring what it touches and reporting runs:

```csharp
var trace = TraceHub.Default.For("MyAutomation", logger)
    .Reads(["sensor.x"])
    .Writes(["switch.y"]);

var run = trace.Run(trigger: "sensor.x");
run.Decision("y", "Waiting for sensor.x to drop below 3");
run.Action("y", "switch.y", "switch.turn_off", "sensor.x below 3 for 5 min", dryRun: false, inputs);
```

These files are what the planned GUI add-on will read: the map, entity timelines and run views.

## Develop

Requires the .NET 10 SDK.

```bash
dotnet test ha-netdaemon-companion.slnx
```

Keep the NetDaemon package versions in `dev/Automations.csproj` equal to your NetDaemon add-on's
version. Dependabot opens a pull request when a new NetDaemon version is out.
