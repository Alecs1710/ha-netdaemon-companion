#nullable enable
using System.Globalization;
using System.Reactive.Concurrency;
using System.Reactive.Linq;
using System.Reactive.Threading.Tasks;
using Companion.Tracing;

namespace Companion.Runtime;

/// <summary>One run of an automation: condition checks and actions, each recorded in the trace.</summary>
public sealed class AutomationRun
{
    private readonly IHome _home;
    private readonly IScheduler _scheduler;

    internal AutomationRun(IHome home, IScheduler scheduler, TraceRun trace, bool dryRun)
    {
        _home = home;
        _scheduler = scheduler;
        Trace = trace;
        DryRun = dryRun;
    }

    public TraceRun Trace { get; }
    public bool DryRun { get; }

    /// <summary>Current state of an entity, for C# blocks.</summary>
    public string? State(string entityId) => _home.State(entityId);

    /// <summary>Current state of an entity as a number, or null.</summary>
    public double? Number(string entityId) => ParseNumber(_home.State(entityId));

    // ---- Conditions: each records what it saw and whether it passed ----

    /// <summary>True when every condition passed. All of them are evaluated (and traced) first.</summary>
    public bool All(params bool[] results) => results.All(r => r);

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

    /// <summary>Call a Home Assistant service, e.g. "light.turn_on", on the targets, with data.</summary>
    public Task Service(string service, string[] targets, IReadOnlyDictionary<string, object?>? data = null)
    {
        var dot = service.IndexOf('.', StringComparison.Ordinal);
        if (dot <= 0 || dot == service.Length - 1)
        {
            throw new ArgumentException($"'{service}' is not a service like light.turn_on", nameof(service));
        }

        var inputs = data?.ToDictionary(kv => kv.Key, kv => Convert.ToString(kv.Value, CultureInfo.InvariantCulture));
        var detail = inputs is { Count: > 0 } ? string.Join(", ", inputs.Select(kv => $"{kv.Key}: {kv.Value}")) : "no data";
        Trace.Action(null, targets.Length > 0 ? string.Join(", ", targets) : "(no target)", service, detail, DryRun, inputs);
        if (!DryRun)
        {
            _home.CallService(service[..dot], service[(dot + 1)..], targets, data);
        }

        return Task.CompletedTask;
    }

    /// <summary>Wait before the next action.</summary>
    public async Task Delay(TimeSpan time)
    {
        Trace.Note(null, $"Waiting {CompanionAutomation.Describe(time)}");
        await Observable.Timer(time, _scheduler).ToTask().ConfigureAwait(false);
    }

    internal static double? ParseNumber(string? state) =>
        double.TryParse(state, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v) ? v : null;

    private static string Show(string? state) => state is null ? "missing" : $"'{state}'";
}
