# Changelog

## 0.3.0

- **Build automations in Companion.** When (state change, number above/below, "stays for", time of day, interval, start-up), Only if (state, number, time window, C# expression), Then (any Home Assistant service with targets and data, wait, C# code). Entity and service pickers come from your Home Assistant.
- Automations are saved as `.yaml` files in `/config/companion/automations` (in HA backups); export and import them. Companion turns them into NetDaemon code (preview it) and restarts NetDaemon to run them.
- Every run is traced: what triggered it, each condition with the value it saw, each action. The Timeline groups them per run.
- "Point NetDaemon here" sets NetDaemon's app folder for you.
- The C# runtime now ships with the add-on: no GitHub download any more. The old `/config/ha-netdaemon-companion` folder is removed automatically.
- Removed: the built-in charging automation, and the repository/version options.

## 0.2.1

- Fix: Companion stopped right after starting (web UI showed 502) when releases were named without a "v" (0.2.0 instead of v0.2.0), or when there was no release yet. Both spellings are accepted now, and an unexpected error is logged instead of stopping the add-on.

## 0.2.0

- Web UI: open Companion from its add-on page or the sidebar.
  - **Overview**: installed and newest release, NetDaemon status, "Check for updates now", "Restart NetDaemon", conflicts and recent errors.
  - **Timeline**: every decision and action with its reason, filterable and searchable; click an action to see the values it was based on.
  - **Map**: which automations read or change which entities; search an entity to see who uses it.
  - **NetDaemon log**: errors, warnings and trace lines, without leaving Companion.

## 0.1.0

- Companion add-on: installs your NetDaemon automations from GitHub releases and restarts NetDaemon when a new release is out.
- Charging automation, with dry run and an on/off switch controlled from HA.
- Tracing: every decision and action is logged with its reason, in the NetDaemon log and in `/config/companion`.
