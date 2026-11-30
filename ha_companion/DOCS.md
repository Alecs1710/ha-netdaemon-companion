# HA Companion

NetDaemon (C#) apps for this house, built on the official NetDaemon V6 add-on image.

## Charging engine

Controls the charger plugs from their `input_select.modo_enchufe_*`. See the repository README for full behaviour.

- **Dry run** (default **on**): only logs what it would do. Turn it off only after disabling the old
  "Carga Inteligente" / "Carga: Apagado ..." automations.
- **Kill switch**: the engine acts only while `input_boolean.carga_netdaemon_activa` is on.
- **Custom configuration**: place your own `ChargingConfig.yaml` in this add-on's folder
  (Samba share `addon_configs`). It is used instead of the built-in file on every start.
