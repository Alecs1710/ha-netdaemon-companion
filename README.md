# ha-netdaemon-companion

**Companion** is a Home Assistant add-on for building **NetDaemon** automations in the browser and seeing
exactly what they do and why.

- **Build:** *When* → *Only if* → *Then*, with pickers for your entities and services, plus C# where you
  need it.
- **Run:** Companion turns each automation into NetDaemon C# and the official NetDaemon add-on runs it.
- **Understand:** every run is traced. You see which trigger fired, what each condition saw, and what was done.

It ships no automations of its own. Yours are files in Home Assistant that you can export and import.

## Install

1. **Add two repositories.** Go to Settings → Add-ons → Add-on store → ⋮ → Repositories and add:
   - `https://github.com/net-daemon/homeassistant-addon`
   - `https://github.com/Alecs1710/ha-netdaemon-companion`
2. **Install NetDaemon V6 (.NET 10)** and start it.
3. **Install Companion** and start it. Open it with **Open Web UI** or from the sidebar.
4. If Companion says NetDaemon is not using its folder, click **Point NetDaemon here**. If Home Assistant
   doesn't allow that, set NetDaemon's `app_config_folder` to `/config/companion/netdaemon` and leave
   `app_assembly` empty.

## Using it

- **Automations:** create, edit, enable or disable, and delete automations. New ones start in **dry run**:
  they show in the Timeline what they would do without doing it. Untick it when you trust them.
  - **Preview code** shows the generated NetDaemon C#.
  - **Export** downloads the `.yaml` file; **Import** loads one.
- **Timeline:** every run, grouped: the trigger, each condition (met or not, with the actual value), and
  each action. Filter by automation and search by entity.
- **Map:** which automation reads or changes which entity, with **conflicts** (two automations changing
  the same entity) highlighted.
- **Status:** versions, NetDaemon's settings and log, **Redeploy now** and **Restart NetDaemon**.

### What lives where (in `/config/companion`)

| Path | What |
|---|---|
| `automations/*.yaml` | Your automations: the source. Made in the editor; export and import these. |
| `netdaemon/runtime/` | The C# runtime that ships with Companion, copied here on start. |
| `netdaemon/automations/*.cs` | Generated from the `.yaml` files. Don't edit them. |
| `traces/*.jsonl`, `manifest.json` | What ran and why (kept 14 days), and the map. |

NetDaemon compiles all automations together. If a **C# block** has a mistake, none of them run until it's
fixed. Companion shows the compiler error at the top of the page.

## Repository layout

| Path | What |
|---|---|
| `companion/` | The add-on: `config.yaml`, `Dockerfile`, `run.sh` |
| `companion/app/` | Web UI and server (`server.py`), and the generator from `.yaml` to C# (`generator.py`) |
| `companion/runtime/` | C# runtime: `Companion.Runtime` (triggers, conditions, actions) and `Companion.Tracing` |
| `companion/tests/` | Generator tests and sample automations |
| `tests/Companion.Tests/` | Runtime and tracing tests, plus a compile of the runtime and generated samples the way NetDaemon does it |
| `dev/Automations.csproj` | Builds the runtime locally against the NetDaemon packages |

## Develop

Requires the .NET 10 SDK and Python 3 with PyYAML.

```bash
python3 -m unittest discover -s companion/tests
python3 companion/tests/generate_samples.py /tmp/generated
COMPANION_GENERATED=/tmp/generated dotnet test ha-netdaemon-companion.slnx
```

Keep the NetDaemon package versions in `dev/Automations.csproj` equal to the NetDaemon add-on's version.
Dependabot opens a pull request when a new one is out.

## Releasing

1. Set `version` in `companion/config.yaml`, e.g. `0.4.0`, and add an entry to `companion/CHANGELOG.md`.
2. Push to `main`. Home Assistant offers the update.
3. Optionally, publish a GitHub release with the same number (Releases → Draft a new release, tag
   `0.4.0`). The Release workflow tests it and writes the notes.
