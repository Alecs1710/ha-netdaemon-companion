# ha-netdaemon-companion

NetDaemon (C#) apps for Home Assistant. The first app is a **smart-charging engine** for the SONOFF/Tapo
plugs. It replaces the "Carga Inteligente" YAML blueprint.

## Layout

| Path | What |
|---|---|
| `src/Charging.Core` | Pure state machine (`ChargingEngine`). No Home Assistant dependency, fully unit-tested. |
| `src/HaCompanion` | NetDaemon host. `apps/Charging` reads HA, runs the engine, switches plugs, writes status. |
| `src/HaCompanion/apps/Charging/ChargingConfig.yaml` | **All** entity ids and options. No entity id is hard-coded. |
| `tests/Charging.Core.Tests` | xUnit scenarios, one per behaviour and one per bug of the old blueprint. |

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

## Build and test

Requires the .NET 10 SDK.

```bash
dotnet test
dotnet publish src/HaCompanion -c Release -o publish
```

## Rollout (safe order)

1. In HA, create `input_boolean.carga_netdaemon_activa` (label it `claude`) and leave it **off**.
2. Deploy with `dryRun: true` (the default). Install the NetDaemon add-on and copy the contents of
   `publish/` to the folder it loads apps from (see the add-on's configuration). The add-on supplies the
   HA connection, so no token goes in this repo.
3. Turn `carga_netdaemon_activa` **on**. In dry-run, the add-on log shows `[DRY-RUN] ... would ...` lines
   next to what the old automations really do. Compare them for a few days.
4. When you are happy, **disable** the old automations, otherwise both will fight over the plugs:
   `automation.carga_inteligente_{mesa,portatil,tablet,cama,maria}`,
   `automation.carga_apagado_por_limite_de_bateria_80_o_100`, `automation.carga_apagado_en_reposo_1_8w`.
   Keep `automation.carga_reset_modo_salida_al_salir_de_casa`: it only resets the departure flags.
5. Set `dryRun: false` and redeploy. To stop the engine at any time, turn `carga_netdaemon_activa`
   off: plugs are left as they are.

## Local development

Put your connection details in `src/HaCompanion/appsettings.Development.json` (git-ignored), or use
environment variables (`HomeAssistant__Host`, `HomeAssistant__Token`, ...). **Never commit a token.**

## Known limits

- Memory is in-process. After a restart, plugs that are off wait for the cool-down and are then probed.
  A device already at its limit is cut again as soon as it reports charging.
- A device is attributed to a plug by timing: it went on charger while that plug was drawing power. A
  phone that starts charging on another charger at the same moment could be attributed by mistake.
- There is no "Salir: cargar Legion al 100 %" helper yet. Create one and set `leavingFullEntity` for the
  Legion if you want it.
