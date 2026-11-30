# ha-netdaemon-companion

NetDaemon (C#) apps for Home Assistant. The first app is a **smart-charging engine** for the SONOFF/Tapo
plugs. It replaces the "Carga Inteligente" YAML blueprint.

## Layout

| Path | What |
|---|---|
| `repository.yaml` | Makes this repo a Home Assistant add-on repository. |
| `ha_companion/` | The add-on: `config.yaml`, `Dockerfile`, `run.sh`, and the C# solution. |
| `ha_companion/src/Charging.Core` | Pure state machine (`ChargingEngine`). No Home Assistant dependency, fully unit-tested. |
| `ha_companion/src/HaCompanion` | NetDaemon host. `apps/Charging` reads HA, runs the engine, switches plugs, writes status. |
| `ha_companion/src/HaCompanion/apps/Charging/ChargingConfig.yaml` | **All** entity ids and options. No entity id is hard-coded. |
| `ha_companion/tests/Charging.Core.Tests` | xUnit scenarios, one per behaviour and one per bug of the old blueprint. |

## How the engine behaves

Each plug follows its `input_select.modo_enchufe_*`:

- **Manual**: never touched. An unknown or unavailable mode is also treated as Manual.
- **Estacion de Trabajo**: kept on.
- **Carga Inteligente**:
  - **On**: a device that goes on charger while the plug draws power is attributed to that plug. A device
    can be attributed to only one plug.
    - The plug is cut when that device reaches its limit (`input_number.limite_bateria_*`, or 100 % while
      "Salir de casa" is on and the device's `salir_cargar_*_al_100` is on). Status: `Carga Completa: X`.
    - If no attributed device is charging and power stays under `carga_umbral_reposo` for
      `carga_tiempo_reposo`, the plug is cut. Status: `Suspension`.
  - **Off, full**: re-armed **only** when the device drops to `limit − carga_histeresis_reconexion`, or when
    "Salir de casa" asks for 100 %. There is no timer.
  - **Off, idle**: switched on every `probeIntervalMinutes` (60 by default) to find a device that was
    plugged in while the plug was off. If nothing draws power, it is cut again after the idle time.
  - Every "off" respects `carga_cooldown_antirebote`.
  - Manual changes are accepted. If you switch a plug on, a new session starts. If you switch it off, the
    engine waits at least the cool-down, then probes as usual. Use **Manual** mode to keep a plug off.
- Laptops work like phones: `chargingStates` says which state means "on charger". For the Legion that is
  `powerline_status = Online`.
- An unavailable plug gets no commands.

### Old blueprint bugs, and where each is covered

| Bug in the blueprint | Test |
|---|---|
| María's plug stuck off after "Dispositivo Externo"/"Suspension" | `Idle_plug_is_cut_and_then_probed_so_it_never_stays_off` |
| Legion never detected (`Online` ≠ `charging`) | `Laptop_on_powerline_is_detected_like_any_device` |
| Hourly re-arm with the battery still near the limit | `Full_plug_is_not_rearmed_on_a_timer_only_after_hysteresis` |
| Departure mode could not charge some devices to 100 % | `Leaving_home_rearms_a_full_device_and_charges_it_to_100` |

## Install (Home Assistant add-on)

The add-on is built **on top of the official NetDaemon V6 add-on image**. It reuses NetDaemon's runtime,
start-up and logging and adds these apps. Home Assistant builds it on your machine from this repository;
the first install takes a few minutes.

1. Revoke any long-lived token you don't need (Profile → Security). This add-on does not use one:
   Home Assistant hands it a supervisor token automatically.
2. Create the kill switch: Settings → Devices & services → Helpers → Create helper → Toggle, named
   `Carga NetDaemon Activa` (`input_boolean.carga_netdaemon_activa`), label `claude`. Leave it **off**.
3. Settings → Add-ons → Add-on store → ⋮ → Repositories → add
   `https://github.com/Alecs1710/ha-netdaemon-companion` (while this is on a branch, add
   `#claude/charging-engine` at the end).
4. Install **HA Companion** and start it. On the Configuration tab, **Dry run** is on by default. In the Log
   tab you should see `Charging app started: 5 plugs, 4 devices, DRY-RUN`.
5. Turn `Carga NetDaemon Activa` on. The log shows `[DRY-RUN] ... would ...` lines next to what the old
   automations really do. Compare for a few days.
6. Disable the old automations, otherwise both will fight over the plugs:
   `automation.carga_inteligente_{mesa,portatil,tablet,cama,maria}`,
   `automation.carga_apagado_por_limite_de_bateria_80_o_100`, `automation.carga_apagado_en_reposo_1_8w`.
   Keep `automation.carga_reset_modo_salida_al_salir_de_casa`: it only resets the departure flags.
7. Turn **Dry run** off on the Configuration tab and restart the add-on. The log says `Dry run is OFF`.

To stop the engine at any time, turn `Carga NetDaemon Activa` off (plugs are left as they are), or stop
the add-on. Then re-enable the old automations.

### Changing entities or options without a new release

Copy `ha_companion/src/HaCompanion/apps/Charging/ChargingConfig.yaml` to the add-on's own folder, i.e.
the `addon_configs/<id>_ha_companion/` share in Samba, and edit it there. The add-on uses that file
instead of the built-in one on every start. The **Dry run** toggle always overrides `dryRun:` in it.

### Updates

Your app is compiled together with the NetDaemon libraries, so a NetDaemon update means rebuilding
this add-on. You don't get it by updating the official NetDaemon add-on. Dependabot (`.github/dependabot.yml`)
opens a pull request when NetDaemon releases a new version. Merge it, keep the `FROM` tag in
`ha_companion/Dockerfile` equal to the `NetDaemon.*` package versions, and bump `version` in
`ha_companion/config.yaml`. Home Assistant then shows **Update** for the add-on.

## Build and test locally

Requires the .NET 10 SDK.

```bash
dotnet test ha_companion/ha-netdaemon-companion.slnx
dotnet publish ha_companion/src/HaCompanion -c Release -o publish
```

For local runs against HA, put your connection details in
`ha_companion/src/HaCompanion/appsettings.Development.json` (git-ignored), or use environment variables
(`HomeAssistant__Host`, `HomeAssistant__Token`, ...). **Never commit a token.**

## Known limits

- Memory is in-process. After a restart, plugs that are off wait for the cool-down and are then probed.
  A device already at its limit is cut again as soon as it reports charging.
- A device is attributed to a plug by timing: it went on charger while that plug was drawing power. A
  phone that starts charging on another charger at the same moment could be attributed by mistake.
- There is no "Salir: cargar Legion al 100 %" helper yet. Create one and set `leavingFullEntity` for the
  Legion if you want it.
