using System.Text.Json;
using Companion.Tracing;

namespace Companion.Tests;

public class TracingTests
{
    private static readonly DateTimeOffset T0 = new(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);

    private static (TraceHub Hub, MemoryTraceSink Sink, Func<DateTimeOffset> Clock, Action<TimeSpan> Advance) NewHub()
    {
        var now = T0;
        var sink = new MemoryTraceSink();
        var hub = new TraceHub(sink, () => now);
        return (hub, sink, () => now, by => now += by);
    }

    [Fact]
    public void Decisions_are_recorded_only_when_they_change()
    {
        var (hub, sink, _, advance) = NewHub();
        var tracer = hub.For("WasherDone");

        tracer.Run("timer").Decision("washer", "Waiting for power to stay below 3 W until 13:16");
        for (var i = 0; i < 10; i++)
        {
            advance(TimeSpan.FromSeconds(30));
            tracer.Run("timer").Decision("washer", "Waiting for power to stay below 3 W until 13:16");
        }

        tracer.Run("timer").Decision("washer", "Running");
        tracer.Run("timer").Decision("porch", "Light on until sunrise");

        Assert.Equal(
            ["washer: Waiting for power to stay below 3 W until 13:16", "washer: Running", "porch: Light on until sunrise"],
            sink.Records.Select(r => $"{r.Scope}: {r.Text}"));
        Assert.All(sink.Records, r => Assert.Equal(TraceKind.Decision, r.Kind));
    }

    [Fact]
    public void A_run_gets_a_number_only_when_it_records_something_and_its_records_share_it()
    {
        var (hub, sink, _, _) = NewHub();
        var tracer = hub.For("WasherDone");

        var quiet = tracer.Run("timer");
        Assert.Equal(0, quiet.Number);

        var run = tracer.Run("sensor.washer_power");
        run.Decision("washer", "a");
        run.Action("washer", "switch.washer", "switch.turn_off", "Power below 3 W for 5 min", dryRun: false);

        Assert.Equal(1, run.Number);
        Assert.All(sink.Records, r => Assert.Equal(1, r.Run));
        Assert.All(sink.Records, r => Assert.Equal("sensor.washer_power", r.Trigger));
    }

    [Fact]
    public void Actions_are_always_recorded_with_their_inputs_and_dry_run_flag()
    {
        var (hub, sink, _, _) = NewHub();
        var tracer = hub.For("WasherDone");
        var inputs = new Dictionary<string, string?> { ["sensor.porch_lux"] = "80", ["threshold"] = "10" };

        tracer.Run("timer").Action("porch", "light.porch", "switch.turn_off", "Lux below 10", dryRun: true, inputs);
        tracer.Run("timer").Action("porch", "light.porch", "switch.turn_off", "Lux below 10", dryRun: true, inputs);

        Assert.Equal(2, sink.Records.Count);
        var r = sink.Records[0];
        Assert.Equal(TraceKind.Action, r.Kind);
        Assert.Equal("light.porch", r.Entity);
        Assert.Equal("switch.turn_off", r.Service);
        Assert.True(r.DryRun);
        Assert.Equal("80", r.Inputs!["sensor.porch_lux"]);
    }

    [Fact]
    public void Two_automations_writing_the_same_entity_are_a_conflict()
    {
        var (hub, sink, _, _) = NewHub();
        hub.For("WasherDone").Reads(["sensor.washer_power"]).Writes(["switch.washer", "input_text.washer_status"]);
        Assert.Empty(hub.Conflicts);

        hub.For("NightMode").Writes(["switch.washer", "light.salon"]);

        var conflict = Assert.Single(hub.Conflicts);
        Assert.Equal("switch.washer", conflict.Entity);
        Assert.Equal(["NightMode", "WasherDone"], conflict.Automations);

        // The map handed to the sink has both automations and the conflict.
        Assert.Equal(["NightMode", "WasherDone"], sink.Automations.Select(a => a.Name));
        Assert.Equal(["sensor.washer_power"], sink.Automations.Single(a => a.Name == "WasherDone").Reads);
        Assert.Single(sink.Conflicts);
    }

    [Fact]
    public void Same_name_returns_the_same_tracer()
    {
        var (hub, _, _, _) = NewHub();
        Assert.Same(hub.For("WasherDone"), hub.For("WasherDone"));
    }

    [Fact]
    public void A_failing_sink_never_breaks_the_automation()
    {
        var hub = new TraceHub(new ThrowingSink());
        var tracer = hub.For("WasherDone").Writes(["switch.washer"]);
        var run = tracer.Run("timer");
        run.Decision("washer", "x");
        run.Action("washer", "switch.washer", "switch.turn_off", "y", dryRun: false);
        run.Error("washer", new InvalidOperationException("boom"));
    }

    [Fact]
    public void Json_lines_round_trip_including_awkward_text()
    {
        var record = new TraceRecord(
            T0, "WasherDone", 7, "timer", TraceKind.Action, "washer",
            "Línea \"1\"\nruta C:\\x\ttab \u0001 ñ",
            "switch.washer", "switch.turn_off", true,
            new Dictionary<string, string?> { ["b"] = "2", ["a"] = null });

        using var doc = JsonDocument.Parse(TraceJson.Line(record));
        var root = doc.RootElement;
        Assert.Equal("WasherDone", root.GetProperty("automation").GetString());
        Assert.Equal(7, root.GetProperty("run").GetInt64());
        Assert.Equal("action", root.GetProperty("kind").GetString());
        Assert.Equal(record.Text, root.GetProperty("text").GetString());
        Assert.True(root.GetProperty("dryRun").GetBoolean());
        Assert.Equal(JsonValueKind.Null, root.GetProperty("inputs").GetProperty("a").ValueKind);
        Assert.Equal(T0, root.GetProperty("time").GetDateTimeOffset());
    }

    [Fact]
    public void File_sink_writes_daily_json_lines_a_manifest_and_prunes_old_days()
    {
        var folder = Path.Combine(Path.GetTempPath(), "companion-trace-" + Guid.NewGuid().ToString("N"));
        try
        {
            var now = T0;
            var sink = new FileTraceSink(folder, retentionDays: 3, clock: () => now);
            var hub = new TraceHub(sink, () => now);
            var tracer = hub.For("WasherDone").Writes(["switch.washer"]);
            hub.For("Other").Writes(["switch.washer"]);

            // A stale file from long ago must be pruned on the first write of the day.
            File.WriteAllText(Path.Combine(folder, "traces", "2026-11-01.jsonl"), "{}\n");

            tracer.Run("timer").Decision("washer", "uno");
            tracer.Run("timer").Decision("washer", "dos");
            now = now.AddDays(1);
            tracer.Run("timer").Decision("washer", "tres");

            var files = Directory.GetFiles(Path.Combine(folder, "traces")).Select(Path.GetFileName).Order().ToList();
            Assert.Equal(["2026-11-30.jsonl", "2026-12-01.jsonl"], files);

            var day1 = File.ReadAllLines(Path.Combine(folder, "traces", "2026-11-30.jsonl"));
            Assert.Equal(2, day1.Length);
            Assert.All(day1, line => JsonDocument.Parse(line).Dispose());

            using var manifest = JsonDocument.Parse(File.ReadAllText(Path.Combine(folder, "manifest.json")));
            Assert.Equal(2, manifest.RootElement.GetProperty("automations").GetArrayLength());
            Assert.Equal("switch.washer", manifest.RootElement.GetProperty("conflicts")[0].GetProperty("entity").GetString());
        }
        finally
        {
            Directory.Delete(folder, recursive: true);
        }
    }

    private sealed class ThrowingSink : ITraceSink
    {
        public void Write(TraceRecord record) => throw new IOException("disk full");

        public void WriteManifest(IReadOnlyList<AutomationInfo> automations, IReadOnlyList<Conflict> conflicts) =>
            throw new IOException("disk full");
    }
}
