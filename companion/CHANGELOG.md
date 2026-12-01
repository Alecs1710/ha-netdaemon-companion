# Changelog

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
