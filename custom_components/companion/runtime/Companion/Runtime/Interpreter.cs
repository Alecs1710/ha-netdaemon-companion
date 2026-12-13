#nullable enable
using System.Globalization;
using System.Reactive.Concurrency;
using System.Text.Json;
using Companion.Tracing;
using Microsoft.Extensions.Logging;
using NetDaemon.HassModel;

namespace Companion.Runtime;

/// <summary>
/// An automation run straight from Companion's model (model.json), so changing it needs no compile and no
/// NetDaemon restart. Only C# blocks are compiled; they are looked up in <see cref="CodeBlocks"/>.
/// </summary>
public sealed class ModelAutomation : CompanionAutomation
{
    /// <summary>A loop iteration takes at least this long, so a loop can never flood Home Assistant.</summary>
    public static readonly TimeSpan MinIteration = TimeSpan.FromMilliseconds(100);

    /// <summary>Loop iterations traced in full before a loop goes quiet (then one note every <see cref="TraceEvery"/>).</summary>
    public const int TraceFirst = 3;
    public const int TraceEvery = 100;

    private readonly JsonElement _def;
    private readonly IHaContext? _ha;

    public ModelAutomation(JsonElement definition, IHome home, IScheduler scheduler, ILogger? log, IHaContext? ha, TraceHub? hub = null)
        : base(home, scheduler, log, Model.Str(definition, "name") ?? Model.Str(definition, "id") ?? "?", Model.Bool(definition, "dry_run"), hub, Model.Mode(definition))
    {
        _def = definition.Clone();
        _ha = ha;
        Id = Model.Str(_def, "id") ?? Name;
        Switch = Model.Str(_def, "switch");
        Declare(Model.Strings(_def, "reads"), Model.Strings(_def, "writes"));
        foreach (var t in Model.Items(_def, "triggers"))
        {
            AddTrigger(t);
        }
    }

    public string Id { get; }

    /// <summary>The kill switch entity of this automation, if it has one.</summary>
    public string? Switch { get; }

    private void AddTrigger(JsonElement t)
    {
        var forTime = Model.Seconds(t, "for") is { } f && f > 0 ? TimeSpan.FromSeconds(f) : (TimeSpan?)null;
        NextTriggerId = Model.Str(t, "id");
        switch (Model.Str(t, "type"))
        {
            case "state":
                WhenState(Model.Target(t, "target"), Model.Str(t, "from"), Model.Str(t, "to"), forTime, Model.Str(t, "attribute"), Model.Bool(t, "on_return"));
                break;
            case "sun":
                AtSun(Model.Str(t, "event") != "sunset", TimeSpan.FromSeconds(Model.Num(t, "offset") ?? 0));
                break;
            case "event" when Model.Str(t, "event_type") is { Length: > 0 } eventType:
                var match = t.TryGetProperty("data", out var data) && data.ValueKind == JsonValueKind.Object
                    ? data.EnumerateObject().ToDictionary(p => p.Name, p => p.Value.ValueKind == JsonValueKind.String ? p.Value.GetString()! : p.Value.GetRawText())
                    : null;
                WhenEvent(eventType, match is { Count: > 0 } ? match : null);
                break;
            case "number":
                WhenNumber(Model.Target(t, "target"), Model.Num(t, "above"), Model.Num(t, "below"), forTime);
                break;
            case "time" when Model.Time(t, "at") is { } at:
                AtTime(at.Hours, at.Minutes);
                break;
            case "interval" when Model.Seconds(t, "every") is { } every && every > 0:
                Every(TimeSpan.FromSeconds(every));
                break;
            case "startup":
                AtStartup();
                break;
            default:
                Tracer.Run("setup").Error(null, $"Unknown trigger '{Model.Str(t, "type")}'");
                break;
        }

        NextTriggerId = null;
    }

    protected override void Prepare(AutomationRun run)
    {
        run.Slots = Model.Slots(_def);
    }

    protected override bool Conditions(AutomationRun run) => Check(Model.Items(_def, "conditions"), run);

    protected override Task Actions(AutomationRun run) => Do(Model.Items(_def, "actions"), run);

    /// <summary>All conditions (every one is evaluated, so the trace shows each).</summary>
    private bool Check(IEnumerable<JsonElement> conditions, AutomationRun run) =>
        run.All(conditions.Select(c => Condition(c, run)).ToArray());

    private bool Condition(JsonElement c, AutomationRun run)
    {
        var all = Model.Str(c, "match") == "all";
        switch (Model.Str(c, "type"))
        {
            case "state":
                return run.StateIs(Model.Target(c, "target"), all, Model.Strings(c, "states").ToArray());
            case "not_state":
                return run.StateIsNot(Model.Target(c, "target"), all, Model.Strings(c, "states").ToArray());
            case "number":
                return run.NumberIn(Model.Target(c, "target"), all, Model.Num(c, "above"), Model.Num(c, "below"));
            case "time" when Model.Time(c, "after") is { } a && Model.Time(c, "before") is { } b:
                return run.TimeBetween(a.Hours, a.Minutes, b.Hours, b.Minutes);
            case "code":
                var label = Model.Str(c, "label") ?? "C# condition";
                if (!CodeBlocks.TryCondition(Model.Str(c, "key") ?? "", out var condition))
                {
                    run.Trace.Error(null, $"{label}: this C# changed and is not compiled yet. Apply the pending changes (NetDaemon restarts).");
                    return false;
                }

                return run.Check(label, () => condition(run, _ha));
            default:
                run.Trace.Error(null, $"Unknown condition '{Model.Str(c, "type")}'");
                return false;
        }
    }

    private async Task Do(IEnumerable<JsonElement> actions, AutomationRun run)
    {
        foreach (var a in actions)
        {
            run.ThrowIfStopped();
            switch (Model.Str(a, "type"))
            {
                case "service":
                    await run.Service(Model.Str(a, "service") ?? "", Model.Target(a, "target"), Model.Data(a, "data")).ConfigureAwait(false);
                    break;
                case "delay":
                    await run.Delay(TimeSpan.FromSeconds(Model.Seconds(a, "seconds") ?? 0)).ConfigureAwait(false);
                    break;
                case "code":
                    var label = Model.Str(a, "label") ?? "C# block";
                    if (!CodeBlocks.TryAction(Model.Str(a, "key") ?? "", out var block))
                    {
                        run.Trace.Error(null, $"{label}: this C# changed and is not compiled yet. Apply the pending changes (NetDaemon restarts).");
                        break;
                    }

                    await block(run, _ha).ConfigureAwait(false);
                    break;
                case "if":
                    var met = Check(Model.Items(a, "conditions"), run);
                    run.Trace.Note(null, met ? "If: yes" : "If: no, so the else steps");
                    await Do(Model.Items(a, met ? "actions" : "else"), run).ConfigureAwait(false);
                    break;
                case "repeat":
                    await Repeat(a, run).ConfigureAwait(false);
                    break;
                case "wait":
                    await WaitUntil(a, run).ConfigureAwait(false);
                    break;
                case "stop":
                    throw new StopRunException(Model.Str(a, "reason") is { Length: > 0 } r ? r : "the Stop step");
                default:
                    run.Trace.Error(null, $"Unknown action '{Model.Str(a, "type")}'");
                    break;
            }
        }
    }

    /// <summary>Wait until all conditions hold (checked on every state change), or until the timeout.</summary>
    private async Task WaitUntil(JsonElement a, AutomationRun run)
    {
        var conditions = Model.Items(a, "conditions").ToList();
        var timeout = Model.Num(a, "timeout") is { } t && t > 0 ? TimeSpan.FromSeconds(t) : (TimeSpan?)null;
        bool Quietly()
        {
            var quiet = run.Trace.Quiet;
            run.Trace.Quiet = true;
            try
            {
                return Check(conditions, run);
            }
            finally
            {
                run.Trace.Quiet = quiet;
            }
        }

        if (!Quietly())
        {
            run.Trace.Note(null, timeout is { } w ? $"Waiting until the conditions hold (at most {Describe(w)})" : "Waiting until the conditions hold");
            run.Doing = timeout is { } u ? $"waiting for conditions (until {(Scheduler.Now + u).ToLocalTime():HH:mm:ss})" : "waiting for conditions";
            var done = new TaskCompletionSource<bool>();
            using var changes = Home.StateChanges.Subscribe(_ =>
            {
                if (!done.Task.IsCompleted && Quietly())
                {
                    done.TrySetResult(true);
                }
            });
            using var timer = timeout is { } d ? Scheduler.Schedule(d, () => done.TrySetResult(false)) : null;
            using var stop = run.Token.Register(() => done.TrySetCanceled(run.Token));
            var met = await done.Task.ConfigureAwait(false);
            run.Doing = "running";
            if (!met)
            {
                run.Trace.Note(null, "The wait timed out");
                if (!Model.Bool(a, "continue_on_timeout"))
                {
                    throw new StopRunException("the wait timed out");
                }

                return;
            }
        }

        Check(conditions, run); // traced once: what it saw when it went on
    }

    private async Task Repeat(JsonElement a, AutomationRun run)
    {
        var kind = Model.Str(a, "repeat") ?? "forever";
        var count = (long)(Model.Num(a, "count") ?? 1);
        var conditions = Model.Items(a, "conditions").ToList();
        var steps = Model.Items(a, "actions").ToList();
        run.Trace.Note(null, kind switch
        {
            "count" => $"Repeat {count} times",
            "while" => "Repeat while the conditions hold",
            "until" => "Repeat until the conditions hold",
            _ => "Repeat forever (until stopped)",
        });
        var wasQuiet = run.Trace.Quiet;
        try
        {
            for (long i = 1; ; i++)
            {
                run.ThrowIfStopped();
                if (kind == "count" && i > count)
                {
                    break;
                }

                // The first iterations are traced in full; after that only a note now and then (and errors).
                run.Trace.Quiet = wasQuiet || i > TraceFirst;
                if (i > TraceFirst && i % TraceEvery == 0)
                {
                    run.Trace.Quiet = false;
                    run.Trace.Note(null, $"Repeat: iteration {i}");
                    run.Trace.Quiet = true;
                }

                if (kind == "while" && !Check(conditions, run))
                {
                    break;
                }

                run.Doing = $"repeat, round {i}";
                var started = run.Scheduler.Now;
                await Do(steps, run).ConfigureAwait(false);
                var took = run.Scheduler.Now - started;
                if (took < MinIteration)
                {
                    await run.Sleep(MinIteration - took).ConfigureAwait(false);
                }

                if (kind == "until" && Check(conditions, run))
                {
                    break;
                }
            }
        }
        finally
        {
            run.Trace.Quiet = wasQuiet;
        }

        run.Trace.Note(null, "Repeat finished");
    }
}

/// <summary>The compiled C# blocks, by key. The generated Code.cs fills them in.</summary>
public static partial class CodeBlocks
{
    private static readonly Lock Gate = new();
    private static Dictionary<string, Func<AutomationRun, IHaContext?, bool>>? _conditions;
    private static Dictionary<string, Func<AutomationRun, IHaContext?, Task>>? _actions;

    public static bool TryCondition(string key, out Func<AutomationRun, IHaContext?, bool> condition)
    {
        Ensure();
        return _conditions!.TryGetValue(key, out condition!);
    }

    public static bool TryAction(string key, out Func<AutomationRun, IHaContext?, Task> action)
    {
        Ensure();
        return _actions!.TryGetValue(key, out action!);
    }

    /// <summary>For tests: add blocks.</summary>
    public static void Add(string key, Func<AutomationRun, IHaContext?, bool>? condition = null, Func<AutomationRun, IHaContext?, Task>? action = null)
    {
        Ensure();
        lock (Gate)
        {
            if (condition is not null)
            {
                _conditions![key] = condition;
            }

            if (action is not null)
            {
                _actions![key] = action;
            }
        }
    }

    private static void Ensure()
    {
        lock (Gate)
        {
            if (_conditions is null)
            {
                _conditions = new(StringComparer.Ordinal);
                _actions = new(StringComparer.Ordinal);
                Load(_conditions, _actions);
            }
        }
    }

    static partial void Load(Dictionary<string, Func<AutomationRun, IHaContext?, bool>> conditions, Dictionary<string, Func<AutomationRun, IHaContext?, Task>> actions);
}

/// <summary>Reading Companion's model.json.</summary>
public static class Model
{
    public static string? Str(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind != JsonValueKind.Null
            ? v.ValueKind == JsonValueKind.String ? v.GetString() : v.GetRawText()
            : null;

    public static bool Bool(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;

    public static double? Num(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v)
            ? v.ValueKind == JsonValueKind.Number ? v.GetDouble()
            : v.ValueKind == JsonValueKind.String && double.TryParse(v.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var d) ? d
            : null
            : null;

    public static double? Seconds(JsonElement e, string name) => Num(e, name);

    public static TimeSpan? Time(JsonElement e, string name) =>
        Str(e, name) is { } s && TimeSpan.TryParse(s.Length == 5 ? s + ":00" : s, CultureInfo.InvariantCulture, out var t) ? t : null;

    public static IEnumerable<JsonElement> Items(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Array ? v.EnumerateArray() : [];

    public static IEnumerable<string> Strings(JsonElement e, string name) =>
        Items(e, name).Select(x => x.ValueKind == JsonValueKind.String ? x.GetString()! : x.GetRawText());

    public static RunMode Mode(JsonElement e) => Str(e, "mode") switch
    {
        "restart" => RunMode.Restart,
        "queued" => RunMode.Queued,
        "parallel" => RunMode.Parallel,
        _ => RunMode.Single,
    };

    public static Target Target(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var t) && t.ValueKind == JsonValueKind.Object ? Target(t) : Runtime.Target.Empty;

    public static IReadOnlyDictionary<string, string> Slots(JsonElement e) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty("slots", out var slots) && slots.ValueKind == JsonValueKind.Object
            ? slots.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.String).ToDictionary(p => p.Name, p => p.Value.GetString()!, StringComparer.Ordinal)
            : new Dictionary<string, string>();

    public static Target Target(JsonElement t)
    {
        string[] L(string key) => Strings(t, key).ToArray();
        var target = Runtime.Target.Of(L("entity_id"), L("area_id"), L("device_id"), L("floor_id"), L("label_id"), L("pool_id"), L("only"));
        return t.TryGetProperty("exclude", out var ex) && ex.ValueKind == JsonValueKind.Object ? target with { Except = Target(ex) } : target;
    }

    public static IReadOnlyDictionary<string, object?>? Data(JsonElement e, string name) =>
        e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var d) && d.ValueKind == JsonValueKind.Object && d.EnumerateObject().Any()
            ? (IReadOnlyDictionary<string, object?>)Value(d)!
            : null;

    private static object? Value(JsonElement v) => v.ValueKind switch
    {
        JsonValueKind.Object => v.EnumerateObject().ToDictionary(p => p.Name, p => Value(p.Value)),
        JsonValueKind.Array => v.EnumerateArray().Select(Value).ToArray(),
        JsonValueKind.String => v.GetString(),
        JsonValueKind.Number => v.TryGetInt64(out var l) ? l : v.GetDouble(),
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => null,
    };
}

