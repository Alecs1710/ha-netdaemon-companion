# Changelog

## 3.5.1

- **An effect on a light of its own no longer stops by itself.** When a bulb stalled for a few seconds and then sent a burst of late reports, Companion took them for a change by hand: the effect stopped and was forgotten, so it did not come back the next time the light was turned on. Now only a person's change (app, dashboard, voice, an automation acting for a user) ends it, as in bonds since 3.2.4. Turning the light off still pauses the effect until it is turned on again.

## 3.5.0

- **Removed lights are archived, not forgotten.** When a light is removed from Home Assistant, Companion keeps what it knew: its bond, calibration, effect speed and direction, its colours per effect and whether it was left out of bonds or effects. It no longer shows anywhere else.
- **Lights → Settings → Removed lights** lists them, with what each had. **Import into…** gives a light (suggested: the one with the same entity id, or the only light on the same device) its settings and calibration back and puts it back into its bond when it can; **Delete** forgets it.
- A new light that happens to get an old entity id inherits nothing until you import.
- Calibration that earlier versions left behind under a removed light's entity id is archived the first time this version starts.

## 3.4.2

- **Lights that no longer exist are no longer shown** in Lights, Calibration and Settings. A light or other entity removed from Home Assistant also leaves its bond. Its calibration stays saved, and is used again if a light with the same entity id comes back.
- **Fixed: changing a light's entity id broke its bond and its calibration**, which kept pointing at the old id. Both now follow the new one, and so do bonds of other entities.

## 3.4.1

- **Fixed: removing a light could make Companion create lights without end** (`light.x_companion_companion_companion…`) until Home Assistant stopped it. While a light was being removed, Companion took its own light for a new one. It no longer does, and the extra lights are removed when Home Assistant starts.

## 3.4.0

- **New dashboard card: Companion lights.** Every bond is one tile, with the names of its lights, and every other light has its own. The tiles follow by themselves when lights are bonded or leave. A bond's tile changes how the bond follows, adds or takes out lights, and ends it. If one of its lights is unavailable, the tile uses another. Pick lights or an area, and which controls to show, in the card's editor. The **Companion bond** tile feature still works as before.
- **Lights left out:** choose lights that bonds ignore, and lights that effects ignore (Lights → Settings). A light left out of bonds can't be bonded, and leaves the bond it is in. A light left out of effects plays none of Companion's effects; in a bond it keeps a steady light while the others play.
- **Effects only for lights that can play them.** A bulb with only white tones is no longer offered Fireplace or Color loop. Companion works it out from the effect's frames; "Lights that get it" in the effect's page (`lights:` in its file: `auto`, `color`, `white` or `any`) changes it. A bond offers what any of its lights can play, and the others stay steady.
- Saving an effect that a bond is playing shows the change right away.
- A light that is unavailable still shows which bond it is in (tiles said "Bond with…" for it).
- Fixed: "Turn on", the effects and "Brightness and colour…" on a bond's page did nothing if the bond's first light was unavailable.

## 3.3.0

- **The page is built on ha-panel-kit 0.1.0**, shared with the ESP32 RF integration: building elements, dialogs that Back closes, an address for every page (tabs included) and the reload after an update now come from the kit (`frontend/kit/`, `panel_kit.py`). Nothing changes in how the page looks or works; the tests check the kit copy is an unchanged release.

## 3.2.4

- **Fixed: a bond's effect turned to "None" by itself.** Bulbs that report late (some say nothing during a fade, then report much later) were taken for a change by hand, and applying it copied the bulb's own effect, which is always none. Now, while an effect plays:
  - only a person's change (dashboard, app, voice) counts; anything else is put right by the next frame, so the effect goes on;
  - a person's change keeps the effect playing with the new brightness (and the new colour, for effects that play around the light's colour, like Breathe). Only a bulb switching to one of its own effects takes over.

## 3.2.3

- **Fixed: Back skipped the tabs.** Switching between Automations, Pools, Lights, Timeline, Map and Status now adds a page to the browser's history, so Back and Forward go through them (Home Assistant's tab bar replaced the page instead).

## 3.2.2

- The browser's Back and Forward buttons move between the Companion page's pages and close dialogs.
- The Import dialog uses Home Assistant's own text field and button.

## 3.2.1

- **Fixed: the Companion page did not open after an update until you refreshed it** ("the name "companion-panel" has already been used" in the log). A page that was open during the update now loads again by itself.

## 3.2.0

- **Nothing is missed while a device is unavailable.** State triggers used to ignore every change to or from "unavailable" / "unknown", so a door that opened, or a laptop that was unplugged, while its sensor was away started nothing. Now what it shows when it comes back is compared with what it showed before: different is a change (with From and To as usual), the same is not.
- **New option on state triggers: "Also when it comes back".** Starts a run when the entity comes back, even if it is the same as before. In YAML: `on_return: true`.
- **"And stays like that for" survives a short dropout.** If the entity was unavailable in the middle of the wait and comes back the same, the wait starts again instead of being dropped for good.
- Becoming unavailable still starts nothing by itself, unless you choose it in From or To. What changed while NetDaemon itself was restarting cannot be compared; "Also when it comes back" does cover an entity that comes back after that.
- The first apply after this update restarts NetDaemon (new runtime).

## 3.1.0

- **No more separate helpers for pools:** a blueprint slot can now be **an entity Companion makes**: a choice (select), a number, an on/off switch or a text to show. Every pool made from the blueprint gets its own, **on the device the pool is about** (a plug's mode is on the plug, a phone's charge limit on the phone), the way Companion lights sit on their lamp. They follow the device, keep their value after a restart, and go away with the pool. A pool can still use an entity of its own for such a slot.
- **C#:** `Pools.Slot("desk_plug", "power")` reads a slot of any pool, and `run.Set(entity, value)` changes a select, number, switch, text, their helpers, or a text Companion made. Outside C#, the new action `companion.set_value` changes such a text.
- **Effects wait for a light that stops answering** instead of sending it more and more commands. They go on when it answers again.
- The first apply after this update restarts NetDaemon (new runtime). Pools made from a blueprint are listed as changed: their slots are now part of what NetDaemon reads.

## 3.0.19

- **Fixed: "Something went wrong: [object Object]" when Home Assistant restarts.** The panel now says Home Assistant is restarting and comes back by itself, without a page refresh. Other errors show their real text.
- The Pools page no longer says there are no pools while Home Assistant restarts, and **Save** tells you when it could not save; what you were editing stays open.

## 3.0.18

- **Fixed: "New automation" did nothing, and no automation could be opened.** The editor's toolbar used a button list before it existed, so the page failed to draw. New tests open every editor, so a page that cannot be drawn no longer gets released.
- **Pools nested in the list:** a pool inside another pool is now shown under it (open the arrow), instead of every pool in one flat list. **New ... in ...** at the end of an open pool makes one that is already in it, from the same blueprint.

## 3.0.17

- **Named triggers:** every trigger can have a name. C# sees which one started the run as `run.Trigger` (e.g. `if (run.Trigger == "idle")`), and the Timeline shows it. One automation can now hold a whole function with several triggers, instead of one automation per trigger.

## 3.0.16

- **Colours in sync on dashboards while an effect plays:** Companion lights show the colour Companion sent last (what the bulb is fading to). Many bulbs, Matter ones especially, report nothing while they fade, so their tiles stayed on an old colour; bonded lights now all show the bond's colour.
- **Faster start-up:** running effects no longer hold up Home Assistant's start-up.
- Device clean-up uses the newer device registry field (the old one stops working in Home Assistant 2027.10).

## 3.0.15

- **Removed the built-in updater** added in 3.0.11 and 3.0.14: the Check for update, Update & Restart HA and Restart HA buttons, the update banner and the GitHub release check. Update Companion from HACS and restart from Home Assistant's own Settings, as before.

## 3.0.14

- **Real update check in Status:** **Check for update** now refreshes HACS's Companion repository directly (`repo.update_repository(force=True)`) and checks GitHub's latest release so it works even when `homeassistant.update_entity` is a no-op.

## 3.0.13

- **Remove lingering empty Companion service entries:** unlinks/removes any empty device still attached to Companion (including Matter/other-integration devices that were left empty on Companion's config entry), and labels the Companion service device as `Automations & Kill Switches`.

## 3.0.12

- **Parent device renames update Companion lights:** renaming a device in Home Assistant now immediately updates its Companion light's name (and the original's `(base)` name) too.

## 3.0.11

- **One-click Update & Restart in Companion:** **Status** now has **Check for update**, **Update & Restart HA**, and **Restart HA** buttons (plus a top banner whenever a new HACS release is ready), so you don't need to jump between HACS, Updates, and Developer Tools.

## 3.0.10

- **Smoother effects, much less traffic:**
  - **Delta-only commands:** Companion only sends attributes that actually changed from the previous frame (e.g. `Breathe` only sends `brightness`, `Color loop` only sends `hs_color`) and skips no-op frames completely.
  - **Drift-free timing & seamless transitions:** effect loops track exact frame deadlines and slightly overlap hardware transitions so bulbs never pause between frames.
  - **Tuned built-in effects:** longer hardware-interpolated `Color loop` (`45°` over `4.5 s`), smoother `Candle` and `Fireplace` flicker intervals, and `3.0 s` `Breathe` cycles for significantly fewer Zigbee/Wi-Fi commands.

## 3.0.9

- **Independent mode actually spreads & alternates:** in `independent` bond mode, `Color loop` and sequence effects stagger across lights by default instead of mirroring identically, and bonds support **Forward**, **Reverse**, or **Alternate** (opposite per light) direction.
- **Per-light speed & direction (inherited when bonded):** configure effect **speed** and **direction** per light (in **Lights & Bonds** or with `companion.effect_settings`); when a light is bonded and kept, the bond inherits its speed and direction and applies them to all members.

## 3.0.8

- **Clean up empty Companion devices:** removes leftover `Companion` service/device entries with no entities from earlier versions.

## 3.0.7

- **Clean up orphaned Companion lights:** removes stale `light.*_companion` entities whose original light no longer exists (preventing duplicate `*_companion_2` entities).
- **Never copy `(base)` onto Companion lights:** `clean_name` now always strips the configured original suffix even if the rename cache was out of sync.

## 3.0.6

- **Integrated Lights UI:** organized **Lights** into **Lights & Bonds** (with a live list of your Companion lights you can click to control), **Effects**, **Calibration**, and grouped **Settings** (**Lights & Identity** and **Bonding Defaults**), with concise descriptions across **Lights** and **Pools**.
- **Clean light names everywhere:** the panel and the **Companion bond** tile feature now show each light's clean Companion name instead of its `(base)` original name.
- **Timezone-safe runtime test:** fixed `Time_trigger_fires_daily_and_interval_repeats` so `.NET` tests pass in any local timezone.

## 3.0.5

- **Cycle modes from Home Assistant:** added the `companion.cycle_mode` action to step forward or backward through a light's modes (`None`, Companion effects, and optionally native bulb effects, or a custom `modes` list) from automations, switches, or dashboard tap actions.

## 3.0.4

- **Companion lights stay available:** binds existing Companion lights when slow integrations load after startup or when an original light's entity ID is renamed.
- **Same name and icon as the original:** Companion lights now mirror their original light's name and icon (and update when the original changes), unless you override them in Home Assistant.
- **Original light suffix:** original lights get `(base)` appended (configurable or clearable in **Lights → Settings**), alongside the **Hide the original lights** toggle.

## 3.0.3

- **Each mode keeps its colour:** every light and bond remembers the colour each effect had last (Breathe in red stays red; Color loop goes on from the hue it reached), and "None" goes back to the colour from before the effects. A colour picked during Breathe or Color loop keeps the effect in that colour; during Fireplace or Candle (colours of their own) the colour wins.
- **Changing modes fades** (at least 1 s), including back to "None".
- **Off and on keep the effect:** turning a light (or a bond) off and on again brings back the effect it was playing, whether you use the Companion light, the original light, a switch or the app.
- **One off turns the bond off, one on turns it on**, right away and even while an effect plays. Effect frames still waiting are dropped, so nothing turns a light back on after it was turned off.
- **Which mode a bond keeps:** bonding asks which of the two modes to keep (on the tile and in the panel), or follows the setting: the newest one's or the group's. `companion.bond` takes `keep` (or `start`, to let the setting decide).
- **Lights → Settings:** when bonding (ask, newest, group), and what new bonds start with (mode, calibration, changes by hand).
- **Brightness during effects:** a Companion light shows the brightness the effect peaks at (what you set), not the bulb's flicker.
- A light that leaves a bond no longer shows "Bonded with…" on its tile.

## 3.0.2

- **Companion lights are named after their light** ("Desk lamp (Companion)") and sit on the bulb's own device. They were all called "Companion Companion" on a "Companion" device.
- **The Companion bond tile feature uses Home Assistant's own controls:** the same dropdown and button as other tile features.

## 3.0.1

- **Calibration counts every saved point:** points belong to the slot and step they were saved in. Before, moving A's hue (or lowering both lights below 95 %) saved the point under another hue or under "Pale colours", so the screen showed fewer points than saved, and saving again added duplicates.
- A's hue (and white) is now fixed to the slot; only its saturation or brightness can go down, for when A is the stronger light. One direction is enough: a pair works both ways.
- **Saved points** list per step, with duplicates marked and a delete button.

## 3.0.0

- **Companion lights:** every light gets a Companion light on the same device, with Companion's effects and bonds. Optionally hide the originals (Lights → Settings).
- **No more flooding:** every command Companion sends goes through the light's own queue: at most one per light every 0.5 s (adjustable), and only the newest waiting one is sent. 20 quick slider moves become 2 commands.
- **Effects are editable files:** frames of colour, white or brightness with times, in order or at random, faded or not, with a speed. Fireplace no longer flashes pale (it stays at full saturation), Candle uses warm whites, and Color loop fades hue by hue.
- **Bonds rebuilt:** no names, nothing refers to them. Bond lights with each other and they are bonded; bonding with a bonded light joins (bonds merge); one left alone is no longer bonded. One kind per bond. The **Companion bond** tile card feature puts Bond with… / Leave / mode on every light card. Services: `companion.bond`, `companion.unbond`, `companion.bond_settings` (replacing `bond_join`, `bond_leave`, `bond_dissolve`). Your 2.x bonds are kept (their old light and mode select are removed). Bonds no longer follow pools live: `companion.bond` takes the entities at that moment.
- **Calibration:** match two lights by eye and bonds make them look alike, through chains of calibrated lights too. Per bond: ceiling (as vivid as its best member), floor (as its weakest), average or none.
- **Pools:** "Require same type" (everything like the first element; areas and devices add only that kind) replaces collections, and shapes are now called blueprints, with **New pool** on each. Existing collections are converted.
- Changes by hand that bounce between members (4 in 15 s) are no longer applied for a minute, and a device reporting back in its own rounding is no longer taken for a change by hand.

## 2.4.0

- **Bonds take pools:** everything of a bondable kind in the chosen pools is a member, live. A light added to an area (or a device to a label) that the pool covers joins on its own; one that drops out goes back to how it was. Taking a pool member out by hand keeps it out until you add it again.
- **Bonds sync similar inputs, not only lights:** like with like. Switches, input_booleans, fans and similar on/off; numbers and input_numbers their value; selects and input_selects their option; covers their position. Lights still also sync brightness, colour and effects.

## 2.3.0

- **New triggers:** sunrise / sunset (with an offset before or after), any Home Assistant event (optionally only with certain data), and a state trigger on an **attribute** (like a TV's source).
- **New actions:** **Wait until** (conditions, checked on every change, with an optional time limit: stop or go on when it runs out) and **Stop here** (with a reason for the Timeline).
- **Live view:** the automation list shows what each automation is doing right now (waiting until when, which repeat round, "stays on for" timers about to fire) or that it is paused, refreshed every few seconds.
- **History:** every save keeps the previous version (the last 30 per automation, pool or shape). **Earlier versions** in the editor loads one back; save to keep it.
- **Discard pending changes:** in the apply dialog, puts everything back as it was last applied (the discarded versions stay in the history).

## 2.2.0

- **Shapes:** blueprints for pools. A shape has named slots, like "switch: a switch" and "power: a power sensor" (optionally of some device classes), or a slot that holds a pool of another shape.
- **Pools with a shape** fill its slots, from one device or several (a plug's switch with another meter's power). **Fill from a device** picks matching entities for you.
- **Collections:** pools that hold only pools of one shape.
- **For each:** an automation can run once for each member of a collection (or for one shaped pool) and use the member's slots in triggers, conditions and actions ("its power"), and `run.Slot("power")` / `run.SlotNumber("power")` in C#. A new member is covered on the next apply, without a restart; each member is traced as "Automation · Member".
- Export includes the shapes a pool or automation needs; import brings them in first, and pools in the right order.

## 2.1.0

- **Bonds:** live groups of lights (or switches) that change together. Change any member, or the bond's own light (`light.companion_bond_…`), and the others follow.
  - **Following:** mirror (all at once), wave (one after another), random delay, or independent (effects run separately on each light).
  - **Join and leave on the go**, from the panel or with the actions `companion.bond_join`, `companion.bond_leave` and `companion.bond_dissolve`. Joining saves a light's state; leaving puts it back. The first light gives the bond its look.
  - **Effects:** Companion's Fireplace, Candle, Breathe and Color loop, for lights without built-in effects (rate-limited for Zigbee), plus the lights' own effects.
  - **Changes by hand** (switch, app, voice, another automation) are told apart from Companion's own: apply to all, keep, undo, leave the bond, or **ask** with a phone notification that has buttons (and in the panel), with a default after a timeout.
  - Lights that can't do everything get the nearest thing (a white-only light gets the nearest white).
  - Each bond also has a mode select (`select.companion_bond_…_mode`). What bonds do is in the Timeline.
  - Bonds work right away: they run in Companion itself, not NetDaemon, so there is nothing to apply.

## 2.0.0

- **Most changes apply without restarting NetDaemon.** NetDaemon now runs one Companion app that reads your automations as data (`model.json`) and reloads them within seconds when you apply. Unchanged automations keep running untouched. Only new or changed **C#** (and Companion updates) still needs a restart; the apply dialog says which.
- **Kill switches:** every automation gets a switch in Home Assistant (`switch.companion_…`), plus **All automations**. Turning one off pauses that automation at once and stops whatever it is doing, loops included, without a restart. They work from dashboards, voice and other automations; the switches in Companion's list are the same ones.
- **Loops:** the new **Repeat** action repeats steps forever, while or until conditions hold, or a number of times. A loop needs a Wait inside, each round takes at least 0.1 s, and only the first rounds are shown in full in the Timeline (then a note every 100).
- **If / else** action, with its own conditions and steps.
- **Run modes:** when an automation triggers while it is still running, ignore the new trigger, restart, queue, or run both.
- **Run now** and **Stop** buttons in the editor.
- **Exclusions** from Home Assistant's picker ("Exclude target") work in triggers, conditions and actions.
- C# blocks: `run.Wait(...)` and `run.Alive` let long C# loops end when stopped.
- Upgrading: the first apply after updating restarts NetDaemon once (Companion update); your automations keep working.

## 1.4.0

- **Pool editor uses Home Assistant's own picker again**, plus a **Pools** picker that is always there. To leave something out (like one plug of an area), use the picker's own **Exclude target**; **Leave out pools** takes whole pools out.
- **Member of:** put a pool inside other pools from the pool itself. Companion refuses a pool that would end up inside itself.
- Renaming a pool's id updates every pool and automation that uses it.
- The "only kind" filter is gone from the editor; pools that use it keep working and show it.

## 1.3.0

- **Saving no longer restarts NetDaemon.** Changes you save are **pending**: a notice at the top lists them, and **Review and apply…** shows what will change and asks before restarting NetDaemon. Enabling, disabling, deleting and importing work the same way, and so does a Companion update (shown as "Companion update").
- **The page no longer resets.** Saving keeps you in the editor as it was (open steps, scroll position), and applying or a NetDaemon restart only updates the notices at the top. The automatic refresh no longer rebuilds lists and the timeline under you.
- While NetDaemon restarts, a notice says so, and compile errors appear as soon as NetDaemon reports them.
- "Restart NetDaemon" and "Point NetDaemon here" ask before restarting.

## 1.2.0

- **Fixed: the panel looked broken on Home Assistant 2026.11** (lists showed as plain text, the "New" button was a bare "+"). Home Assistant renamed the list and button elements Companion borrowed; Companion now draws those itself, in your theme's colors, and only uses Home Assistant controls that stay put (cards, forms, pickers, buttons, switches).
- **Pool editor redone as a plain list.** Add an entity, device, area, floor, label or **pool** with the buttons under the list, as many of each as you like. Each one shows what it covers. For devices, areas and pools, tap a kind ("light 2", "switch 1") to keep only that kind. **Leave out** works the same way.
- **Fixed: counts didn't match Home Assistant.** Like Home Assistant, a device, area, floor or label no longer includes settings, diagnostic or hidden entities (a smart plug is its switch and power sensor, not also its LED, firmware and signal entities). This applies to the preview and to your running automations. Entities you add one by one are always included.

## 1.1.0

- **Pools are built from rows.** Add as many rows as you like, each with any mix of entities, areas, devices, floors, labels and other pools, and each optionally narrowed to some kinds (e.g. only the lights of an area, plus a few switches, plus another pool).
- **Leave out:** rows whose entities are taken out of the pool, even if a row above includes them (e.g. the whole ground floor except the garage light, or one pool minus another).
- Each row shows what it covers right now; the pool shows the result.
- A pool cannot contain itself; loops through other pools are harmless.
- Existing pools keep working: their target and kinds become the first row.
- Colors follow themes that restyle Home Assistant, like Material You: cards, steps, chips, code and dialogs use the theme's own surfaces and colors.

## 1.0.1

Same as 0.4.1, numbered after the 1.0.0 release so that HACS offers it.

## 0.4.1

- The panel is rebuilt on Home Assistant's own page layout: the tabbed page used by Home Assistant's settings (tabs at the bottom on phones), forms laid out by Home Assistant (`ha-form`), collapsible steps with a readable summary ("If any of Living lights (pool) is on"), lists with on/off switches, the round "New" and "Save" buttons, and Home Assistant's own notifications.
- Fixed: misaligned switches and fields, a stray "null" under some fields, buttons wrapping in alerts, and missing labels on the Status page.

## 0.4.0

- **Companion is now a Home Assistant integration (installed through HACS)** with a panel in the sidebar, built from Home Assistant's own controls: the same target, action, state, time and duration pickers as Home Assistant's automation editor, following your theme. The Companion add-on is no longer needed.
- **Pools:** reusable groups of entities, areas, devices, floors, labels and other pools, optionally only some kinds (e.g. only lights). They stay up to date (a new light in an area is in the pool right away) and work in triggers, conditions ("any of" / "all of"), actions and C# (`Pools.Entities("id")`).
- Triggers, conditions and actions take targets: areas, devices, floors, labels and pools, not only entities. An action on an area or pool only reaches entities of its own kind, like in Home Assistant.
- Export includes the pools an automation uses; import reuses identical pools and renames different ones.
- "Point NetDaemon here" always works now (the integration has Home Assistant's own permissions).
- Your automations from 0.3 keep working: same folder, and the old entity fields are read as targets.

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
