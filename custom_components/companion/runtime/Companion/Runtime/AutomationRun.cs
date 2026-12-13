#nullable enable
using System.Globalization;
using System.Reactive.Concurrency;
using System.Reactive.Linq;
using System.Reactive.Threading.Tasks;
using Companion.Tracing;

namespace Companion.Runtime;

/// <summary>One run of an automation: condition checks and actions, each recorded in the trace.</summary>
public sealed class AutomationRun : IDisposable
{
    private readonly IHome _home;
    private readonly IScheduler _scheduler;
    private readonly CancellationTokenSource _stop = new();

    internal AutomationRun(IHome home, IScheduler scheduler, TraceRun trace, bool dryRun)
    {
        _home = home;
        _scheduler = scheduler;
        Trace = trace;
        DryRun = dryRun;
    }

    public TraceRun Trace { get; }
    public bool DryRun { get; }

    /// <summary>
    /// The name of the trigger that started this run (the trigger's "Name" in Companion), e.g.
    /// <c>if (run.Trigger == "idle") ...</c>; null if that trigger has no name.
    /// </summary>
    public string? Trigger { get; internal set; }

    /// <summary>For an automation that runs For each: the member's slots (name to entity id, or "pool:id").</summary>
    public IReadOnlyDictionary<string, string> Slots { get; internal set; } = new Dictionary<string, string>();

    /// <summary>A slot of the member this run is for, e.g. <c>run.Slot("power")</c> → "sensor.plug_power"; null if unset.</summary>
    public string? Slot(string name) => Slots.TryGetValue(name, out var v) ? v : null;

    /// <summary>The number state of a slot's entity, e.g. <c>run.SlotNumber("power")</c>.</summary>
    public double? SlotNumber(string name) => Slot(name) is { } id ? Number(id) : null;

    /// <summary>Cancelled when the run is stopped (kill switch, Stop button, restart mode).</summary>
    public CancellationToken Token => _stop.Token;

    /// <summary>False once the run was stopped. Check it in long C# loops: <c>while (run.Alive) { ... }</c>.</summary>
    public bool Alive => !_stop.IsCancellationRequested;

    /// <summary>What the run is doing now, for the live view (e.g. "waiting until 12:05:00").</summary>
    public string Doing { get; set; } = "running";

    /// <summary>Why the run was stopped, if it was.</summary>
    public string? StopReason { get; private set; }

    internal IScheduler Scheduler => _scheduler;

    /// <summary>Stop the run at its next step or wait.</summary>
    public void Stop(string reason)
    {
        StopReason ??= reason;
        try
        {
            _stop.Cancel();
        }
        catch (ObjectDisposedException)
        {
            // already finished
        }
    }

    /// <summary>Throws when the run was stopped, ending it cleanly.</summary>
    public void ThrowIfStopped() => _stop.Token.ThrowIfCancellationRequested();

    /// <summary>Wait, but stop right away when the run is stopped. For C# loops: <c>await run.Wait(TimeSpan.FromSeconds(5));</c>.</summary>
    public Task Wait(TimeSpan time) => Delay(time);

    public void Dispose() => _stop.Dispose();

    /// <summary>Current state of an entity, for C# blocks.</summary>
    public string? State(string entityId) => _home.State(entityId);

    /// <summary>Current state of an entity as a number, or null.</summary>
    public double? Number(string entityId) => ParseNumber(_home.State(entityId));

    /// <summary>Entity ids in a pool right now, for C# blocks.</summary>
    public IReadOnlyList<string> Pool(string poolId) => TargetResolver.Resolve(Target.Of(pools: [poolId]), _home);

    /// <summary>Entity ids a target covers right now.</summary>
    public IReadOnlyList<string> Resolve(Target target) => TargetResolver.Resolve(target, _home);

    // ---- Conditions: each records what it saw and whether it passed ----

    /// <summary>True when every condition passed. All of them are evaluated (and traced) first.</summary>
    public bool All(params bool[] results) => results.All(r => r);

    /// <summary>Whether any (or all) entities of a target are in one of the states.</summary>
    public bool StateIs(Target target, bool all, params string[] states) => Match(target, all, $"is {Join(states)}", s => states.Contains(s));

    /// <summary>Whether any (or all) entities of a target are in none of the states.</summary>
    public bool StateIsNot(Target target, bool all, params string[] states) => Match(target, all, $"is not {Join(states)}", s => !states.Contains(s));

    /// <summary>Whether any (or all) entities of a target are numbers in the range.</summary>
    public bool NumberIn(Target target, bool all, double? above = null, double? below = null) =>
        Match(target, all, $"is {CompanionAutomation.DescribeRange(above, below)}",
            s => ParseNumber(s) is { } x && (above is null || x > above) && (below is null || x < below));

    private bool Match(Target target, bool all, string what, Func<string?, bool> test)
    {
        var ids = TargetResolver.Resolve(target, _home);
        var hits = ids.Where(id => test(_home.State(id))).ToList();
        var ok = ids.Count > 0 && (all ? hits.Count == ids.Count : hits.Count > 0);
        var scope = $"{(all ? "all of" : "any of")} {target}";
        var detail = ids.Count == 0 ? "covers no entities"
            : all ? (ok ? $"all {ids.Count} {what}" : $"{ids.Count - hits.Count} of {ids.Count} not: {string.Join(", ", ids.Except(hits).Take(5).Select(id => $"{id} {Show(_home.State(id))}"))}")
            : (ok ? $"{string.Join(", ", hits.Take(5))} {what}" : $"none of {ids.Count} {what}");
        Trace.Condition($"{scope}: {detail}", ok);
        return ok;
    }

    private static string Join(string[] states) => string.Join(" or ", states.Select(Show));

    public bool StateIs(string entityId, params string[] states)
    {
        var s = _home.State(entityId);
        var ok = states.Contains(s);
        Trace.Condition($"{entityId} is {Show(s)}{(ok ? "" : $", needs {string.Join(" or ", states.Select(Show))}")}", ok);
        return ok;
    }

    public bool StateIsNot(string entityId, params string[] states)
    {
        var s = _home.State(entityId);
        var ok = !states.Contains(s);
        Trace.Condition($"{entityId} is {Show(s)}{(ok ? $", not {string.Join(" or ", states.Select(Show))}" : ", which is not allowed")}", ok);
        return ok;
    }

    public bool NumberIn(string entityId, double? above = null, double? below = null)
    {
        var s = _home.State(entityId);
        var v = ParseNumber(s);
        var ok = v is { } x && (above is null || x > above) && (below is null || x < below);
        Trace.Condition($"{entityId} is {Show(s)}, needs {CompanionAutomation.DescribeRange(above, below)}", ok);
        return ok;
    }

    /// <summary>Local time between two times of day; handles ranges over midnight (22:00 to 07:00).</summary>
    public bool TimeBetween(int afterHour, int afterMinute, int beforeHour, int beforeMinute)
    {
        var now = _scheduler.Now.ToLocalTime().TimeOfDay;
        var after = new TimeSpan(afterHour, afterMinute, 0);
        var before = new TimeSpan(beforeHour, beforeMinute, 0);
        var ok = after <= before ? now >= after && now < before : now >= after || now < before;
        Trace.Condition($"time is {now:hh\\:mm}, needs {after:hh\\:mm}–{before:hh\\:mm}", ok);
        return ok;
    }

    /// <summary>A C# condition; an exception counts as "not met" and is traced as an error.</summary>
    public bool Check(string label, Func<bool> condition)
    {
        bool ok;
        try
        {
            ok = condition();
        }
        catch (Exception e)
        {
            Trace.Error(null, $"{label}: {e.GetType().Name}: {e.Message}");
            ok = false;
        }

        Trace.Condition(label, ok);
        return ok;
    }

    // ---- Actions ----

    /// <summary>Call a Home Assistant service, e.g. "light.turn_on", on entity ids, with data.</summary>
    public Task Service(string service, string[] targets, IReadOnlyDictionary<string, object?>? data = null) =>
        Service(service, Target.Of(entities: targets), data);

    /// <summary>
    /// Call a service on everything a target covers. When some of those entities belong to the service's
    /// domain (light.turn_on on an area), only those are used, like Home Assistant does.
    /// </summary>
    public Task Service(string service, Target target, IReadOnlyDictionary<string, object?>? data = null)
    {
        var dot = service.IndexOf('.', StringComparison.Ordinal);
        if (dot <= 0 || dot == service.Length - 1)
        {
            throw new ArgumentException($"'{service}' is not a service like light.turn_on", nameof(service));
        }

        ThrowIfStopped();
        var domain = service[..dot];
        var ids = target.IsEmpty ? [] : TargetResolver.Resolve(target, _home);
        var forDomain = ids.Where(id => TargetResolver.DomainOf(id) == domain).ToList();
        var entityIds = domain == "homeassistant" || forDomain.Count == 0 ? ids.ToList() : forDomain;

        var inputs = data?.ToDictionary(kv => kv.Key, kv => Convert.ToString(kv.Value, CultureInfo.InvariantCulture));
        var detail = inputs is { Count: > 0 } ? string.Join(", ", inputs.Select(kv => $"{kv.Key}: {kv.Value}")) : "no data";
        var targetText = target.IsEmpty ? "(no target)"
            : entityIds.Count == 0 ? $"{target} (no entities right now)"
            : target.Entities.Count == entityIds.Count && target.Areas.Count + target.Devices.Count + target.Floors.Count + target.Labels.Count + target.Pools.Count == 0
                ? string.Join(", ", entityIds)
                : $"{string.Join(", ", entityIds)} (from {target})";
        Trace.Action(null, targetText, service, detail, DryRun, inputs);
        if (!target.IsEmpty && entityIds.Count == 0)
        {
            return Task.CompletedTask; // nothing to act on: e.g. an empty area
        }

        if (!DryRun)
        {
            _home.CallService(domain, service[(dot + 1)..], entityIds, data);
        }

        return Task.CompletedTask;
    }

    /// <summary>
    /// Change an entity that holds a value, whatever its kind, e.g. <c>await run.Set(run.Slot("limit")!, 80)</c>:
    /// a select, number, text or switch, its helper (input_*) or a sensor Companion made for a slot.
    /// </summary>
    public Task Set(string entityId, object value)
    {
        var text = Convert.ToString(value, CultureInfo.InvariantCulture) ?? "";
        Task Call(string service, string? field = null) =>
            Service(service, [entityId], field is null ? null : new Dictionary<string, object?> { [field] = field == "value" && value is not string ? value : text });
        var domain = TargetResolver.DomainOf(entityId);
        return domain switch
        {
            "select" or "input_select" => Call(domain + ".select_option", "option"),
            "number" or "input_number" or "text" or "input_text" => Call(domain + ".set_value", "value"),
            "sensor" => Service("companion.set_value", [entityId], new Dictionary<string, object?> { ["value"] = text }),
            "switch" or "input_boolean" => Call(domain + (value is true || text is "on" or "true" or "True" ? ".turn_on" : ".turn_off")),
            _ => throw new ArgumentException($"{entityId} does not hold a value that can be set", nameof(entityId)),
        };
    }

    /// <summary>Wait before the next action.</summary>
    public async Task Delay(TimeSpan time)
    {
        ThrowIfStopped();
        Trace.Note(null, $"Waiting {CompanionAutomation.Describe(time)}");
        var before = Doing;
        Doing = $"waiting until {(_scheduler.Now + time).ToLocalTime():HH:mm:ss}";
        await Sleep(time).ConfigureAwait(false);
        Doing = before;
    }

    /// <summary>
    /// Wait on the automation's scheduler without tracing. The run continues right when the timer fires
    /// (not later on another thread), so loops keep their pace; stopping the run ends the wait at once.
    /// </summary>
    internal async Task Sleep(TimeSpan time)
    {
        var done = new TaskCompletionSource();
        using var stop = _stop.Token.Register(() => done.TrySetCanceled(_stop.Token));
        using var timer = _scheduler.Schedule(time, () => done.TrySetResult());
        await done.Task.ConfigureAwait(false);
    }

    internal static double? ParseNumber(string? state) =>
        double.TryParse(state, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v) ? v : null;

    private static string Show(string? state) => state is null ? "missing" : $"'{state}'";
}

/// <summary>Ends a run on purpose (the Stop action, or a wait that timed out).</summary>
public sealed class StopRunException(string reason) : Exception(reason);
