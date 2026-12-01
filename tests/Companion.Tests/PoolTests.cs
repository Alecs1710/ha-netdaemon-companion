using System.Reactive.Concurrency;
using Companion.Runtime;
using Companion.Tracing;

namespace Companion.Tests;

/// <summary>Pools are a static catalog, so these tests run one at a time.</summary>
[CollectionDefinition("Pools", DisableParallelization = true)]
public class PoolCollection;

[Collection("Pools")]
public class PoolTests
{
    private readonly FakeHome _home = new();
    private readonly HistoricalScheduler _clock = new(new DateTimeOffset(2026, 12, 1, 12, 0, 0, TimeSpan.Zero));
    private readonly MemoryTraceSink _sink = new();
    private readonly TraceHub _hub;

    public PoolTests()
    {
        _hub = new TraceHub(_sink, () => _clock.Now);
        _home
            .Add("light.salon_lamp", area: "salon", floor: "ground")
            .Add("light.salon_ceiling", area: "salon", floor: "ground")
            .Add("sensor.salon_temp", area: "salon", floor: "ground")
            .Add("light.kitchen", area: "kitchen", floor: "ground")
            .Add("light.bedroom", area: "bedroom", floor: "first", labels: ["night"])
            .Add("switch.fan", device: "fan_device", area: "bedroom", floor: "first")
            .Add("binary_sensor.front_door", labels: ["doors"])
            .Add("binary_sensor.back_door", labels: ["doors"]);
        Pools.Define([
            ("ground_lights", "Ground floor lights", Target.Of(floors: ["ground"], domains: ["light"])),
            ("doors", "Doors", Target.Of(labels: ["doors"])),
            ("everything_night", "Night", Target.Of(entities: ["switch.fan"], pools: ["ground_lights"], labels: ["night"])),
            ("loop_a", "A", Target.Of(entities: ["light.kitchen"], pools: ["loop_b"])),
            ("loop_b", "B", Target.Of(entities: ["light.bedroom"], pools: ["loop_a"])),
        ]);
    }

    private IReadOnlyList<string> Resolve(Target t) => TargetResolver.Resolve(t, _home);

    [Fact]
    public void Areas_floors_labels_and_domains_resolve_to_entities()
    {
        Assert.Equal(["light.salon_ceiling", "light.salon_lamp", "sensor.salon_temp"], Resolve(Target.Of(areas: ["salon"])));
        Assert.Equal(["light.kitchen", "light.salon_ceiling", "light.salon_lamp"], Resolve(Target.Of(pools: ["ground_lights"])));
        Assert.Equal(["binary_sensor.back_door", "binary_sensor.front_door"], Resolve(Target.Of(pools: ["doors"])));
    }

    [Fact]
    public void Pools_can_contain_other_pools_and_loops_are_harmless()
    {
        Assert.Equal(["light.bedroom", "light.kitchen", "light.salon_ceiling", "light.salon_lamp", "switch.fan"], Resolve(Target.Of(pools: ["everything_night"])));
        Assert.Equal(["light.bedroom", "light.kitchen"], Resolve(Target.Of(pools: ["loop_a"])));
    }

    [Fact]
    public void Pools_are_live_new_entities_in_an_area_join()
    {
        Assert.DoesNotContain("light.salon_new", Resolve(Target.Of(pools: ["ground_lights"])));
        _home.Add("light.salon_new", area: "salon", floor: "ground");
        Assert.Contains("light.salon_new", Resolve(Target.Of(pools: ["ground_lights"])));
    }

    [Fact]
    public void Pools_combine_rows_with_their_own_kinds_and_leave_out_others()
    {
        Pools.Define([
            ("ground_lights", new PoolDefinition("Ground floor lights", [Target.Of(floors: ["ground"], domains: ["light"])], [])),
            ("doors", new PoolDefinition("Doors", Target.Of(labels: ["doors"]))),
            ("mix", new PoolDefinition("Mix",
                [Target.Of(areas: ["salon"], domains: ["sensor"]), Target.Of(pools: ["ground_lights", "doors"])],
                [Target.Of(entities: ["light.salon_lamp", "binary_sensor.back_door"])])),
            ("all_but_doors", new PoolDefinition("Everything but doors", [Target.Of(floors: ["ground", "first"]), Target.Of(labels: ["doors"])], [Target.Of(pools: ["doors"])])),
        ]);
        Assert.Equal(["binary_sensor.front_door", "light.kitchen", "light.salon_ceiling", "sensor.salon_temp"], Resolve(Target.Of(pools: ["mix"])));
        Assert.DoesNotContain("binary_sensor.front_door", Resolve(Target.Of(pools: ["all_but_doors"])));
        Assert.Contains("switch.fan", Resolve(Target.Of(pools: ["all_but_doors"])));
        // A pool left out and also used elsewhere in the same target still counts there.
        Assert.Contains("binary_sensor.front_door", Resolve(Target.Of(pools: ["all_but_doors", "doors"])));
    }

    [Fact]
    public void Areas_and_devices_leave_out_settings_and_diagnostic_entities_but_named_ones_count()
    {
        _home.Registry.Add(new EntityInfo("switch.plug", null, "plug", null, []));
        _home.Registry.Add(new EntityInfo("switch.plug_led", null, "plug", null, [], Auxiliary: true));
        _home.Registry.Add(new EntityInfo("sensor.plug_signal", null, "plug", null, [], Auxiliary: true));
        Assert.Equal(["switch.plug"], Resolve(Target.Of(devices: ["plug"])));
        Assert.Equal(["switch.plug", "switch.plug_led"], Resolve(Target.Of(devices: ["plug"], entities: ["switch.plug_led"])));
    }

    [Fact]
    public void A_pool_trigger_fires_for_any_member()
    {
        using var a = new TestAutomation(_home, _clock, _hub, t => t.StateOf(Target.Of(pools: ["doors"]), to: "on"));
        _home.Set("binary_sensor.back_door", "off");
        _home.Set("binary_sensor.back_door", "on");
        _home.Set("light.kitchen", "on"); // not in the pool
        Assert.Single(_home.Calls);
        Assert.StartsWith("binary_sensor.back_door", _sink.Records.First(r => r.Kind == TraceKind.Trigger).Text);
    }

    [Fact]
    public void Any_and_all_conditions_over_a_pool_explain_themselves()
    {
        _home.Set("binary_sensor.front_door", "off");
        _home.Set("binary_sensor.back_door", "on");
        var doors = Target.Of(pools: ["doors"]);
        var results = new List<bool>();
        using var a = new TestAutomation(_home, _clock, _hub, t => t.State("input_button.test"),
            conditions: r => { results.Add(r.StateIs(doors, all: false, "on")); results.Add(r.StateIs(doors, all: true, "off")); return true; });
        _home.Set("input_button.test", "1");
        _home.Set("input_button.test", "2");

        Assert.Equal([true, false], results);
        var texts = _sink.Records.Where(r => r.Kind == TraceKind.Condition).Select(r => r.Text).ToList();
        Assert.Equal("any of pool:doors: binary_sensor.back_door is 'on'", texts[0]);
        Assert.Equal("all of pool:doors: 1 of 2 not: binary_sensor.back_door 'on'", texts[1]);
    }

    [Fact]
    public void A_service_on_an_area_only_reaches_entities_of_its_domain()
    {
        using var a = new TestAutomation(_home, _clock, _hub, t => t.State("input_button.go"),
            actions: r => r.Service("light.turn_off", Target.Of(areas: ["salon"])));
        _home.Set("input_button.go", "1");
        _home.Set("input_button.go", "2");
        Assert.Equal(["light.turn_off light.salon_ceiling,light.salon_lamp"], _home.Calls);
        Assert.Contains("(from area:salon)", _sink.Records.Single(r => r.Kind == TraceKind.Action).Entity);
    }

    [Fact]
    public void An_empty_area_calls_nothing_but_is_traced()
    {
        using var a = new TestAutomation(_home, _clock, _hub, t => t.State("input_button.go"),
            actions: r => r.Service("light.turn_off", Target.Of(areas: ["garage"])));
        _home.Set("input_button.go", "1");
        _home.Set("input_button.go", "2");
        Assert.Empty(_home.Calls);
        Assert.Contains("no entities right now", _sink.Records.Single(r => r.Kind == TraceKind.Action).Entity);
    }
}
