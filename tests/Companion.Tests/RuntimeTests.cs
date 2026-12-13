using System.Reactive.Concurrency;
using System.Reactive.Subjects;
using Companion.Runtime;
using Companion.Tracing;

namespace Companion.Tests;

/// <summary>A Home Assistant stand-in: states you set, service calls it records.</summary>
internal sealed class FakeHome : IHome
{
    private readonly Dictionary<string, string?> _states = new();
    private readonly Subject<StateChangeInfo> _changes = new();

    public List<string> Calls { get; } = [];
    public List<EntityInfo> Registry { get; } = [];
    public IObservable<StateChangeInfo> StateChanges => _changes;
    public Subject<CompanionCommand> CommandSubject { get; } = new();
    public IObservable<CompanionCommand> Commands => CommandSubject;
    public Subject<HaEventInfo> EventSubject { get; } = new();
    public IObservable<HaEventInfo> Events => EventSubject;
    public Dictionary<string, Dictionary<string, string>> Attributes { get; } = new();
    public string? Attribute(string entityId, string name) => Attributes.GetValueOrDefault(entityId)?.GetValueOrDefault(name);

    public IReadOnlyList<EntityInfo> AllEntities() => Registry.ToList();

    public FakeHome Add(string id, string? area = null, string? device = null, string? floor = null, params string[] labels)
    {
        Registry.Add(new EntityInfo(id, area, device, floor, labels));
        return this;
    }

    public string? State(string entityId) => _states.GetValueOrDefault(entityId);

    public void Changes(StateChangeInfo change) => _changes.OnNext(change);

    public void Set(string entityId, string? state)
    {
        var old = _states.GetValueOrDefault(entityId);
        _states[entityId] = state;
        _changes.OnNext(new StateChangeInfo(entityId, old, state));
    }

    public void CallService(string domain, string service, IReadOnlyList<string> entityIds, IReadOnlyDictionary<string, object?>? data) =>
        Calls.Add($"{domain}.{service} {string.Join(",", entityIds)} {string.Join(",", (data ?? new Dictionary<string, object?>()).Select(kv => $"{kv.Key}={kv.Value}"))}".Trim());
}

/// <summary>An automation assembled from lambdas, the way generated code assembles it from statements.</summary>
internal sealed class TestAutomation : CompanionAutomation
{
    private readonly Func<AutomationRun, bool> _conditions;
    private readonly Func<AutomationRun, Task> _actions;

    public TestAutomation(FakeHome home, IScheduler scheduler, TraceHub hub, Action<TestAutomation> triggers,
        Func<AutomationRun, bool>? conditions = null, Func<AutomationRun, Task>? actions = null, bool dryRun = false)
        : base(home, scheduler, null, "Test", dryRun, hub)
    {
        _conditions = conditions ?? (_ => true);
        _actions = actions ?? (r => r.Service("light.turn_on", ["light.porch"]));
        triggers(this);
    }

    public void State(string e, string? from = null, string? to = null, TimeSpan? forTime = null, bool onReturn = false) => WhenState(e, from, to, forTime, onReturn);
    public void StateOf(Target t, string? from = null, string? to = null, TimeSpan? forTime = null) => WhenState(t, from, to, forTime);
    public void Number(string e, double? above = null, double? below = null, TimeSpan? forTime = null) => WhenNumber(e, above, below, forTime);
    public void Time(int h, int m) => AtTime(h, m);
    public void Interval(TimeSpan t) => Every(t);

    protected override bool Conditions(AutomationRun run) => _conditions(run);
    protected override Task Actions(AutomationRun run) => _actions(run);
}

public class RuntimeTests
{
    private readonly FakeHome _home = new();
    private readonly HistoricalScheduler _clock = new(new DateTimeOffset(2026, 12, 1, 12, 0, 0, TimeSpan.Zero));
    private readonly MemoryTraceSink _sink = new();
    private readonly TraceHub _hub;

    public RuntimeTests() => _hub = new TraceHub(_sink, () => _clock.Now);

    private TestAutomation Build(Action<TestAutomation> triggers, Func<AutomationRun, bool>? conditions = null,
        Func<AutomationRun, Task>? actions = null, bool dryRun = false) =>
        new(_home, _clock, _hub, triggers, conditions, actions, dryRun);

    private void Advance(TimeSpan by) => _clock.AdvanceBy(by);

    /// <summary>Actions continue asynchronously after a delay; wait for them briefly.</summary>
    private static void Eventually(Func<bool> condition)
    {
        var until = DateTime.UtcNow.AddSeconds(5);
        while (!condition() && DateTime.UtcNow < until)
        {
            Thread.Sleep(10);
        }

        Assert.True(condition());
    }

    private List<string> Kinds() => _sink.Records.Select(r => r.Kind.ToString()).ToList();

    [Fact]
    public void State_change_runs_the_actions_and_traces_each_step()
    {
        using var a = Build(t => t.State("binary_sensor.door", to: "on"));
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");

        Assert.Equal(["light.turn_on light.porch"], _home.Calls);
        Assert.Equal(["Trigger", "Action", "Note"], Kinds());
        Assert.Equal("binary_sensor.door: off → on", _sink.Records[0].Text);
    }

    [Fact]
    public void Changes_to_or_from_unavailable_do_not_trigger_unless_named()
    {
        using var a = Build(t => t.State("light.kitchen"));
        _home.Set("light.kitchen", "off");
        _home.Set("light.kitchen", "unavailable");
        _home.Set("light.kitchen", "off");
        Assert.Empty(_home.Calls);

        using var b = Build(t => t.State("sensor.zigbee", to: "unavailable"));
        _home.Set("sensor.zigbee", "ok");
        _home.Set("sensor.zigbee", "unavailable");
        Assert.Single(_home.Calls);
    }

    [Fact]
    public void What_changed_while_an_entity_was_unavailable_is_a_change()
    {
        using var a = Build(t => t.State("sensor.laptop", from: "Online", to: "Offline"));
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "Offline");
        Assert.Empty(_home.Calls); // what it was before is not known
        _home.Set("sensor.laptop", "Online");
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "unknown");
        Assert.Empty(_home.Calls);
        _home.Set("sensor.laptop", "Offline");
        Assert.Single(_home.Calls);
        Assert.Equal("sensor.laptop: Online → Offline (back from unknown)", _sink.Records[0].Text);
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "Offline");
        Assert.Single(_home.Calls); // the same as it left
    }

    [Fact]
    public void Coming_back_can_count_as_a_change_by_itself()
    {
        using var a = Build(t => t.State("sensor.laptop", to: "Offline", onReturn: true));
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "Offline");
        Assert.Single(_home.Calls); // also when what it was is not known
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "Offline");
        Assert.Equal(2, _home.Calls.Count);
        _home.Set("sensor.laptop", "unavailable");
        _home.Set("sensor.laptop", "Online");
        Assert.Equal(2, _home.Calls.Count); // not the state it waits for
    }

    [Fact]
    public void A_wait_starts_again_after_a_short_dropout()
    {
        using var a = Build(t => t.State("binary_sensor.motion", to: "off", forTime: TimeSpan.FromMinutes(10)));
        _home.Set("binary_sensor.motion", "on");
        _home.Set("binary_sensor.motion", "off");
        _clock.AdvanceBy(TimeSpan.FromMinutes(5));
        _home.Set("binary_sensor.motion", "unavailable");
        _clock.AdvanceBy(TimeSpan.FromMinutes(20));
        Assert.Empty(_home.Calls); // nobody knows whether it stayed off
        _home.Set("binary_sensor.motion", "off");
        _clock.AdvanceBy(TimeSpan.FromMinutes(9));
        Assert.Empty(_home.Calls);
        _clock.AdvanceBy(TimeSpan.FromMinutes(2));
        Assert.Single(_home.Calls);
        _home.Set("binary_sensor.motion", "unavailable");
        _home.Set("binary_sensor.motion", "off");
        _clock.AdvanceBy(TimeSpan.FromMinutes(20));
        Assert.Single(_home.Calls); // it had already run for this one
    }

    [Fact]
    public void From_and_to_filter_the_change()
    {
        using var a = Build(t => t.State("input_select.mode", from: "Away", to: "Home"));
        _home.Set("input_select.mode", "Night");
        _home.Set("input_select.mode", "Home");
        Assert.Empty(_home.Calls);
        _home.Set("input_select.mode", "Away");
        _home.Set("input_select.mode", "Home");
        Assert.Single(_home.Calls);
    }

    [Fact]
    public void Stays_for_waits_and_is_cancelled_by_a_change_back()
    {
        using var a = Build(t => t.State("binary_sensor.motion", to: "off", forTime: TimeSpan.FromMinutes(5)));
        _home.Set("binary_sensor.motion", "on");
        _home.Set("binary_sensor.motion", "off");
        Advance(TimeSpan.FromMinutes(4));
        _home.Set("binary_sensor.motion", "on");
        Advance(TimeSpan.FromMinutes(10));
        Assert.Empty(_home.Calls);

        _home.Set("binary_sensor.motion", "off");
        Advance(TimeSpan.FromMinutes(5));
        Assert.Single(_home.Calls);
        Assert.Contains("for 5 min", _sink.Records.First(r => r.Kind == TraceKind.Trigger).Text);
    }

    [Fact]
    public void Number_trigger_fires_on_entering_the_range_only()
    {
        using var a = Build(t => t.Number("sensor.washer_power", below: 3, forTime: TimeSpan.FromMinutes(5)));
        _home.Set("sensor.washer_power", "120");
        _home.Set("sensor.washer_power", "2.5");
        Advance(TimeSpan.FromMinutes(2));
        _home.Set("sensor.washer_power", "1.0"); // still in range: the timer keeps running
        Advance(TimeSpan.FromMinutes(3));
        Assert.Single(_home.Calls);

        _home.Set("sensor.washer_power", "0.5"); // no new crossing
        Advance(TimeSpan.FromMinutes(10));
        Assert.Single(_home.Calls);
    }

    [Fact]
    public void Every_condition_is_traced_and_a_failure_stops_the_run()
    {
        _home.Set("input_boolean.guests", "off");
        _home.Set("sensor.lux", "250");
        using var a = Build(
            t => t.State("binary_sensor.door", to: "on"),
            conditions: r => r.All(r.StateIs("input_boolean.guests", "on"), r.NumberIn("sensor.lux", below: 10)));
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");

        Assert.Empty(_home.Calls);
        var conditions = _sink.Records.Where(r => r.Kind == TraceKind.Condition).ToList();
        Assert.Equal(2, conditions.Count);
        Assert.All(conditions, c => Assert.False(c.Passed));
        Assert.Equal("input_boolean.guests is 'off', needs 'on'", conditions[0].Text);
        Assert.Equal("sensor.lux is '250', needs below 10", conditions[1].Text);
        Assert.Equal("Stopped: not all conditions were met", _sink.Records.Last().Text);
    }

    [Fact]
    public void Dry_run_traces_actions_without_calling_them()
    {
        using var a = Build(t => t.State("binary_sensor.door", to: "on"), dryRun: true);
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");

        Assert.Empty(_home.Calls);
        var action = Assert.Single(_sink.Records, r => r.Kind == TraceKind.Action);
        Assert.True(action.DryRun);
        Assert.Equal("light.turn_on", action.Service);
    }

    [Fact]
    public void A_trigger_during_a_busy_run_is_skipped_and_traced()
    {
        using var a = Build(
            t => t.State("binary_sensor.door", to: "on"),
            actions: async r =>
            {
                await r.Delay(TimeSpan.FromMinutes(1));
                await r.Service("light.turn_off", ["light.porch"]);
            });
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");
        Assert.Contains(_sink.Records, r => r.Kind == TraceKind.Trigger && r.Text.Contains("skipped"));

        Advance(TimeSpan.FromMinutes(1));
        Eventually(() => _home.Calls.Count == 1);
        Assert.Equal("light.turn_off light.porch", _home.Calls[0]);
    }

    [Fact]
    public void Time_trigger_fires_daily_and_interval_repeats()
    {
        var at = _clock.Now.ToLocalTime().AddMinutes(30);
        using var daily = Build(t => t.Time(at.Hour, at.Minute));
        Advance(TimeSpan.FromMinutes(29));
        Assert.Empty(_home.Calls);
        Advance(TimeSpan.FromMinutes(1));
        Assert.Single(_home.Calls);
        Advance(TimeSpan.FromDays(1));
        Assert.Equal(2, _home.Calls.Count);

        _home.Calls.Clear();
        using var every = Build(t => t.Interval(TimeSpan.FromMinutes(10)));
        Advance(TimeSpan.FromMinutes(35));
        Assert.Equal(3, _home.Calls.Count);
    }

    [Fact]
    public void Errors_are_traced_and_the_automation_keeps_working()
    {
        var fail = true;
        using var a = Build(
            t => t.State("binary_sensor.door", to: "on"),
            conditions: r => r.All(r.Check("custom check", () => fail ? throw new InvalidOperationException("boom") : true)));
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");
        Assert.Contains(_sink.Records, r => r.Kind == TraceKind.Error && r.Text.Contains("boom"));
        Assert.Empty(_home.Calls);

        fail = false;
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");
        Assert.Single(_home.Calls);
    }

    [Fact]
    public void Service_data_is_passed_and_traced()
    {
        using var a = Build(
            t => t.State("binary_sensor.door", to: "on"),
            actions: r => r.Service("light.turn_on", ["light.porch", "light.hall"], new Dictionary<string, object?> { ["brightness_pct"] = 40 }));
        _home.Set("binary_sensor.door", "off");
        _home.Set("binary_sensor.door", "on");

        Assert.Equal(["light.turn_on light.hall,light.porch brightness_pct=40"], _home.Calls);
        Assert.Equal("40", _sink.Records.Single(r => r.Kind == TraceKind.Action).Inputs!["brightness_pct"]);
    }
}
