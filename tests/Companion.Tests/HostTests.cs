using System.Reactive.Concurrency;
using System.Text.Json;
using Companion.Runtime;
using Companion.Tracing;

namespace Companion.Tests;

/// <summary>Automations run from model.json by <see cref="CompanionHost"/>.</summary>
[Collection("Pools")]
public class HostTests : IDisposable
{
    private readonly FakeHome _home = new();
    private readonly HistoricalScheduler _clock = new(new DateTimeOffset(2026, 12, 1, 12, 0, 0, TimeSpan.Zero));
    private readonly MemoryTraceSink _sink = new();
    private readonly TraceHub _hub;
    private readonly string _dir = Directory.CreateTempSubdirectory("companion").FullName;

    public HostTests()
    {
        // xunit's synchronization context makes awaits resume later on another thread; NetDaemon's threads have
        // none, so a run continues the moment its timer fires. Match that here.
        SynchronizationContext.SetSynchronizationContext(null);
        _hub = new TraceHub(_sink, () => _clock.Now);
        _home.Add("light.hall", area: "hall").Add("light.hall_night", area: "hall").Add("light.kitchen", area: "kitchen");
        _home.Set("input_button.go", "never");
    }

    public void Dispose() => Directory.Delete(_dir, true);

    private string Model(object model)
    {
        SynchronizationContext.SetSynchronizationContext(null); // see the constructor
        var path = Path.Combine(_dir, "model.json");
        File.WriteAllText(path, JsonSerializer.Serialize(model));
        return path;
    }

    private static object Toggle(string id, string? sw, object[] actions, string mode = "single") => new
    {
        id, name = id, dry_run = false, mode, @switch = sw,
        triggers = new object[] { new { type = "state", target = new { entity_id = new[] { "input_button.go" } } } },
        conditions = Array.Empty<object>(),
        actions,
    };

    private static readonly object Wait1 = new { type = "delay", seconds = 1 };
    private static readonly object ToggleHall = new { type = "service", service = "light.toggle", target = new { area_id = new[] { "hall" }, exclude = new { entity_id = new[] { "light.hall_night" } } } };

    private void Press()
    {
        SynchronizationContext.SetSynchronizationContext(null);
        _home.Set("input_button.go", _clock.Now.Ticks.ToString());
    }

    [Fact]
    public void A_loop_runs_until_its_kill_switch_turns_off_and_the_timeline_stays_short()
    {
        _home.Set("switch.companion_blink", "on");
        var path = Model(new { kill_all = "switch.companion_all", pools = Array.Empty<object>(), automations = new[] {
            Toggle("blink", "switch.companion_blink", [new { type = "repeat", repeat = "forever", actions = new[] { ToggleHall, Wait1 } }]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);

        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(500.5));
        Assert.Equal(501, _home.Calls.Count);
        Assert.All(_home.Calls, c => Assert.Equal("light.toggle light.hall", c)); // the excluded night light is left alone

        _home.Set("switch.companion_blink", "off");
        _clock.AdvanceBy(TimeSpan.FromSeconds(10));
        Assert.Equal(501, _home.Calls.Count);
        Assert.True(host.Automations["blink"].Paused);
        Press(); // ignored while off
        _clock.AdvanceBy(TimeSpan.FromSeconds(10));
        Assert.Equal(501, _home.Calls.Count);
        Assert.Contains(_sink.Records, r => r.Text == "Stopped: switch.companion_blink is off");
        Assert.True(_sink.Records.Count(r => r.Kind == TraceKind.Action) <= 3); // only the first iterations in full
        Assert.Contains(_sink.Records, r => r.Text == "Repeat: iteration 500");

        _home.Set("switch.companion_blink", "on");
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(0.5));
        Assert.Equal(502, _home.Calls.Count);
    }

    [Fact]
    public void Named_triggers_say_which_one_started_the_run()
    {
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] { new
        {
            id = "named", name = "named", dry_run = false, mode = "parallel", @switch = (string?)null,
            triggers = new object[]
            {
                new { type = "state", id = "press", target = new { entity_id = new[] { "input_button.go" } } },
                new { type = "interval", id = "tick", every = 60 },
                new { type = "interval", every = 90 },
            },
            conditions = Array.Empty<object>(),
            actions = new[] { ToggleHall },
        } } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(91));
        var triggers = _sink.Records.Where(r => r.Kind == TraceKind.Trigger).Select(r => r.Text).ToList();
        Assert.Contains(triggers, t => t.StartsWith("press: input_button.go", StringComparison.Ordinal));
        Assert.Contains(triggers, t => t.StartsWith("tick: every", StringComparison.Ordinal));
        Assert.Contains(triggers, t => t.StartsWith("every", StringComparison.Ordinal)); // unnamed: as before
    }

    [Fact]
    public void The_all_switch_and_the_stop_button_stop_runs()
    {
        _home.Set("switch.companion_all", "on");
        var path = Model(new { kill_all = "switch.companion_all", pools = Array.Empty<object>(), automations = new[] {
            Toggle("a", null, [new { type = "repeat", repeat = "forever", actions = new[] { ToggleHall, Wait1 } }]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(2.5));
        _home.CommandSubject.OnNext(new CompanionCommand("stop", "a"));
        _clock.AdvanceBy(TimeSpan.FromSeconds(5));
        Assert.Equal(3, _home.Calls.Count);
        Assert.Contains(_sink.Records, r => r.Text == "Stopped: Stop button");

        _home.CommandSubject.OnNext(new CompanionCommand("run", "a"));
        _clock.AdvanceBy(TimeSpan.FromSeconds(0.5));
        _home.Set("switch.companion_all", "off");
        _clock.AdvanceBy(TimeSpan.FromSeconds(5));
        Assert.Equal(4, _home.Calls.Count);
    }

    [Fact]
    public void Restart_mode_stops_the_busy_run_and_queued_waits()
    {
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] {
            Toggle("r", null, [ToggleHall, new { type = "delay", seconds = 10 }, new { type = "service", service = "light.turn_off", target = new { entity_id = new[] { "light.kitchen" } } }], "restart"),
            Toggle("q", null, [new { type = "delay", seconds = 10 }, new { type = "service", service = "light.turn_on", target = new { entity_id = new[] { "light.kitchen" } } }], "queued") } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(5));
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(30));
        Assert.Equal(1, _home.Calls.Count(c => c == "light.turn_off light.kitchen")); // the first run was restarted
        Assert.Equal(2, _home.Calls.Count(c => c == "light.turn_on light.kitchen"));  // the second waited, then ran
        Assert.Contains(_sink.Records, r => r.Text == "Stopped: restarted by a new trigger");
    }

    [Fact]
    public void Changing_the_model_reloads_only_what_changed()
    {
        var a = Toggle("a", null, [ToggleHall]);
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] { a, Toggle("b", null, [ToggleHall]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        var before = host.Automations;
        Model(new { pools = Array.Empty<object>(), automations = new[] { a, Toggle("c", null, [ToggleHall]) } });
        File.SetLastWriteTimeUtc(path, DateTime.UtcNow.AddSeconds(5));
        host.Reload();
        Assert.Same(before["a"], host.Automations["a"]);
        Assert.Equal(["a", "c"], host.Automations.Keys.Order());
        Assert.Contains(_sink.Records, r => r.Text.StartsWith("Loaded: 1 new, 0 changed, 1 removed, 1 unchanged", StringComparison.Ordinal));
    }

    [Fact]
    public void If_else_and_missing_code_are_traced()
    {
        _home.Set("light.kitchen", "on");
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] {
            Toggle("i", null, [new {
                type = "if",
                conditions = new object[] { new { type = "state", target = new { entity_id = new[] { "light.kitchen" } }, match = "any", states = new[] { "off" } } },
                actions = new object[] { ToggleHall },
                @else = new object[] { new { type = "code", key = "nope", label = "New C#" } },
            }]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(1));
        Assert.Empty(_home.Calls);
        Assert.Contains(_sink.Records, r => r.Text == "If: no, so the else steps");
        Assert.Contains(_sink.Records, r => r.Kind == TraceKind.Error && r.Text.StartsWith("New C#: this C# changed and is not compiled yet", StringComparison.Ordinal));
    }

    [Fact]
    public void An_automation_for_each_member_sees_its_slots()
    {
        string? seen = null;
        CodeBlocks.Add("slot_test", action: (run, _) => { seen = run.Slot("power"); return Task.CompletedTask; });
        var a = new
        {
            id = "charge__laptop", name = "Charge · Laptop", dry_run = false, mode = "single",
            slots = new Dictionary<string, string> { ["switch"] = "switch.plug_a", ["power"] = "sensor.meter_b_power" },
            triggers = new object[] { new { type = "state", target = new { entity_id = new[] { "input_button.go" } } } },
            conditions = Array.Empty<object>(),
            actions = new object[] { new { type = "code", key = "slot_test", label = "Slot" } },
        };
        using var host = new CompanionHost(_home, _clock, null, null, Model(new { pools = Array.Empty<object>(), automations = new[] { a } }), _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(1));
        Assert.Equal("sensor.meter_b_power", seen);
    }

    [Fact]
    public void Slots_of_other_pools_can_be_read_and_any_value_entity_can_be_set()
    {
        CodeBlocks.Add("set_test", action: async (run, _) =>
        {
            await run.Set(Pools.Slot("desk", "device")!, "Phone");
            await run.Set(Pools.Slot("desk", "mode")!, "Manual");
            await run.Set("input_select.mode", "Manual");
            await run.Set("number.limit", 80);
            await run.Set("input_text.shown", "Phone");
            await run.Set("switch.away", false);
            await run.Set("input_boolean.away", "on");
            Assert.Null(Pools.Slot("desk", "nope"));
            Assert.Null(Pools.Slot("nope", "mode"));
            await Assert.ThrowsAsync<ArgumentException>(() => run.Set("light.hall", "on"));
        });
        var desk = new { id = "desk", name = "Desk", slots = new { mode = "select.desk_mode", device = "sensor.desk_device" }, include = Array.Empty<object>(), exclude = Array.Empty<object>() };
        using var host = new CompanionHost(_home, _clock, null, null, Model(new { pools = new[] { desk }, automations = new[] {
            Toggle("s", null, [new { type = "code", key = "set_test", label = "Set" }]) } }), _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(1));
        Assert.DoesNotContain(_sink.Records, r => r.Kind == TraceKind.Error);
        Assert.Equal(
        [
            "companion.set_value sensor.desk_device value=Phone", "select.select_option select.desk_mode option=Manual",
            "input_select.select_option input_select.mode option=Manual", "number.set_value number.limit value=80",
            "input_text.set_value input_text.shown value=Phone", "switch.turn_off switch.away", "input_boolean.turn_on input_boolean.away",
        ], _home.Calls);
    }

    private static object Auto(string id, object[] triggers, object[] actions) => new
    {
        id, name = id, dry_run = false, mode = "single", triggers, conditions = Array.Empty<object>(), actions,
    };

    private static readonly object KitchenOn = new { type = "state", target = new { entity_id = new[] { "light.kitchen" } }, match = "any", states = new[] { "on" } };
    private static readonly object TurnOffHall = new { type = "service", service = "light.turn_off", target = new { entity_id = new[] { "light.hall" } } };

    [Fact]
    public void Wait_until_goes_on_when_conditions_hold_or_stops_on_timeout_and_shows_in_the_status()
    {
        _home.Set("light.kitchen", "off");
        var go = new object[] { new { type = "state", target = new { entity_id = new[] { "input_button.go" } } } };
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] {
            Auto("w", go, [new { type = "wait", conditions = new[] { KitchenOn }, timeout = 60 }, TurnOffHall]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(10));
        Assert.Contains("waiting for conditions", host.Status(), StringComparison.Ordinal);
        _home.Set("light.kitchen", "on");
        Assert.Equal(["light.turn_off light.hall"], _home.Calls);

        _home.Set("light.kitchen", "off");
        Press();
        _clock.AdvanceBy(TimeSpan.FromSeconds(61));
        Assert.Single(_home.Calls);
        Assert.Contains(_sink.Records, r => r.Text == "Stopped: the wait timed out");
    }

    [Fact]
    public void Attribute_event_sun_triggers_and_the_stop_step()
    {
        _home.Attributes["sun.sun"] = new() { ["next_setting"] = _clock.Now.AddHours(2).ToString("o") };
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] {
            Auto("attr", [new { type = "state", target = new { entity_id = new[] { "media_player.tv" } }, attribute = "source", to = "HDMI 2" }], [TurnOffHall]),
            Auto("evt", [new { type = "event", event_type = "doorbell", data = new { button = "front" } }], [TurnOffHall, new { type = "stop", reason = "enough" }, TurnOffHall]),
            Auto("sun", [new { type = "sun", @event = "sunset", offset = -1800 }], [TurnOffHall]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        JsonElement Attrs(string source) => JsonDocument.Parse($"{{\"source\":\"{source}\"}}").RootElement;
        _home.Set("media_player.tv", "on");
        _home.Changes(new StateChangeInfo("media_player.tv", "on", "on", Attrs("HDMI 1"), Attrs("HDMI 2")));
        Assert.Single(_home.Calls);
        _home.EventSubject.OnNext(new HaEventInfo("doorbell", JsonDocument.Parse("{\"button\":\"back\"}").RootElement));
        _home.EventSubject.OnNext(new HaEventInfo("doorbell", JsonDocument.Parse("{\"button\":\"front\"}").RootElement));
        Assert.Equal(2, _home.Calls.Count); // the stop step ended the run before its second action
        Assert.Contains(_sink.Records, r => r.Text == "Stopped: enough");
        _clock.AdvanceBy(TimeSpan.FromMinutes(89));
        Assert.Equal(2, _home.Calls.Count);
        _clock.AdvanceBy(TimeSpan.FromMinutes(2));
        Assert.Equal(3, _home.Calls.Count); // 30 min before sunset
    }

    [Fact]
    public void An_attribute_keeps_its_value_over_a_dropout_and_on_return_comes_from_the_model()
    {
        var path = Model(new { pools = Array.Empty<object>(), automations = new[] {
            Auto("attr", [new { type = "state", target = new { entity_id = new[] { "media_player.tv" } }, attribute = "source" }], [TurnOffHall]),
            Auto("back", [new { type = "state", target = new { entity_id = new[] { "sensor.laptop" } }, to = "Offline", on_return = true }], [TurnOffHall]) } });
        using var host = new CompanionHost(_home, _clock, null, null, path, _hub);
        JsonElement Attrs(string source) => JsonDocument.Parse($"{{\"source\":\"{source}\"}}").RootElement;
        _home.Changes(new StateChangeInfo("media_player.tv", "on", "unavailable", Attrs("HDMI 1"), null));
        _home.Changes(new StateChangeInfo("media_player.tv", "unavailable", "on", null, Attrs("HDMI 1")));
        Assert.Empty(_home.Calls);
        _home.Changes(new StateChangeInfo("media_player.tv", "on", "unavailable", Attrs("HDMI 1"), null));
        _home.Changes(new StateChangeInfo("media_player.tv", "unavailable", "on", null, Attrs("HDMI 2")));
        Assert.Single(_home.Calls);
        _home.Changes(new StateChangeInfo("sensor.laptop", "unavailable", "Offline"));
        Assert.Equal(2, _home.Calls.Count);
    }

    [Fact]
    public void The_generated_sample_model_loads()
    {
        if (Environment.GetEnvironmentVariable("COMPANION_GENERATED") is not { Length: > 0 } generated)
        {
            return;
        }

        using var host = new CompanionHost(_home, _clock, null, null, Path.Combine(generated, "model.json"), _hub);
        Assert.Contains("blink_while_door_open", host.Automations.Keys);
        Assert.DoesNotContain(_sink.Records, r => r.Kind == TraceKind.Error);
    }
}
