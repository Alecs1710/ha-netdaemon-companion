#nullable enable
using System.Globalization;
using System.Reactive.Concurrency;
using System.Reactive.Linq;
using Companion.Tracing;
using Microsoft.Extensions.Logging;
using NetDaemon.HassModel;

namespace Companion.Runtime;

/// <summary>
/// Base for automations built in Companion (the generated classes derive from it): triggers start a run,
/// conditions decide whether it continues, actions do the work. Every step is traced, so the Timeline
/// shows what fired, what each condition saw and what was done.
/// </summary>
/// <remarks>
/// A trigger that fires while a run is still busy (e.g. in a delay) is skipped and traced as such,
/// like Home Assistant's "single" mode.
/// </remarks>
public abstract class CompanionAutomation : IDisposable
{
    private static readonly string[] Missing = ["unavailable", "unknown"];
    private readonly List<IDisposable> _subscriptions = [];
    private readonly Lock _gate = new();
    private bool _running;
    private bool _disposed;

    protected CompanionAutomation(IHome home, IScheduler scheduler, ILogger? log, string name, bool dryRun, TraceHub? hub = null)
    {
        Home = home;
        Scheduler = scheduler;
        Name = name;
        DryRun = dryRun;
        Tracer = (hub ?? TraceHub.Default).For(name, log);
        Pools.Use(home);
    }

    public string Name { get; }

    /// <summary>When true, actions are traced but not executed.</summary>
    public bool DryRun { get; }

    /// <summary>The Home Assistant wrapper used by triggers, conditions and actions.</summary>
    protected IHome Home { get; }

    protected IScheduler Scheduler { get; }

    /// <summary>NetDaemon's full Home Assistant API, for C# blocks. Null in tests.</summary>
    protected IHaContext? Ha { get; set; }

    protected AutomationTracer Tracer { get; }

    /// <summary>Decide whether a run continues. Use <see cref="AutomationRun.All"/> so every condition is traced.</summary>
    protected abstract bool Conditions(AutomationRun run);

    /// <summary>The actions of a run.</summary>
    protected abstract Task Actions(AutomationRun run);

    /// <summary>Declare entities for the map and conflict detection.</summary>
    protected void Declare(IEnumerable<string> reads, IEnumerable<string> writes) => Tracer.Reads(reads).Writes(writes);

    /// <summary>
    /// Fires when <paramref name="entity"/> changes state, optionally only from/to given states and only
    /// once it has stayed in the new state for <paramref name="forTime"/>. Changes to or from
    /// "unavailable"/"unknown" are ignored unless <paramref name="from"/> or <paramref name="to"/> name them.
    /// </summary>
    protected void WhenState(string entity, string? from = null, string? to = null, TimeSpan? forTime = null) =>
        WhenState(Target.Entity(entity), from, to, forTime);

    /// <summary>Like <see cref="WhenState(string, string?, string?, TimeSpan?)"/> for any entity in a target (each has its own timer).</summary>
    protected void WhenState(Target target, string? from = null, string? to = null, TimeSpan? forTime = null)
    {
        var pendings = new Dictionary<string, IDisposable>(StringComparer.Ordinal);
        Subscribe(Home.StateChanges
            .Where(c => c.Old != c.New && Covers(target, c.EntityId))
            .Subscribe(c =>
            {
                var entity = c.EntityId;
                if (pendings.Remove(entity, out var old))
                {
                    old.Dispose();
                }

                var involvesMissing = IsMissing(c.Old) || IsMissing(c.New);
                var namesMissing = (from is not null && IsMissing(from)) || (to is not null && IsMissing(to));
                if (involvesMissing && !namesMissing)
                {
                    return;
                }

                if ((from is not null && c.Old != from) || (to is not null && c.New != to))
                {
                    return;
                }

                var what = $"{entity}: {c.Old ?? "?"} → {c.New ?? "?"}";
                if (forTime is { } wait)
                {
                    pendings[entity] = Scheduler.Schedule(wait, () =>
                    {
                        pendings.Remove(entity);
                        Fire($"{what} for {Describe(wait)}");
                    });
                }
                else
                {
                    Fire(what);
                }
            }));
    }

    /// <summary>
    /// Fires when a numeric entity enters the range (above <paramref name="above"/> and/or below
    /// <paramref name="below"/>), optionally only once it has stayed there for <paramref name="forTime"/>.
    /// </summary>
    protected void WhenNumber(string entity, double? above = null, double? below = null, TimeSpan? forTime = null) =>
        WhenNumber(Target.Entity(entity), above, below, forTime);

    /// <summary>Like <see cref="WhenNumber(string, double?, double?, TimeSpan?)"/> for any entity in a target.</summary>
    protected void WhenNumber(Target target, double? above = null, double? below = null, TimeSpan? forTime = null)
    {
        bool InRange(string? state) =>
            AutomationRun.ParseNumber(state) is { } v && (above is null || v > above) && (below is null || v < below);

        var range = DescribeRange(above, below);
        var pendings = new Dictionary<string, IDisposable>(StringComparer.Ordinal);
        Subscribe(Home.StateChanges
            .Where(c => c.Old != c.New && Covers(target, c.EntityId))
            .Subscribe(c =>
            {
                var entity = c.EntityId;
                if (!InRange(c.New))
                {
                    if (pendings.Remove(entity, out var old))
                    {
                        old.Dispose();
                    }

                    return;
                }

                if (InRange(c.Old))
                {
                    return; // already in range: no new crossing
                }

                var what = $"{entity} = {c.New} ({range})";
                if (forTime is { } wait)
                {
                    pendings[entity] = Scheduler.Schedule(wait, () =>
                    {
                        pendings.Remove(entity);
                        Fire($"{what} for {Describe(wait)}");
                    });
                }
                else
                {
                    Fire(what);
                }
            }));
    }

    /// <summary>Fires every day at the given local time.</summary>
    protected void AtTime(int hour, int minute)
    {
        void ScheduleNext()
        {
            var now = Scheduler.Now.ToLocalTime();
            var next = new DateTimeOffset(now.Date + new TimeSpan(hour, minute, 0), now.Offset);
            if (next <= now)
            {
                next = next.AddDays(1);
            }

            Subscribe(Scheduler.Schedule(next, () =>
            {
                Fire($"time {hour:00}:{minute:00}");
                ScheduleNext();
            }));
        }

        ScheduleNext();
    }

    /// <summary>Fires repeatedly with the given interval.</summary>
    protected void Every(TimeSpan interval) =>
        Subscribe(Scheduler.SchedulePeriodic(interval, () => Fire($"every {Describe(interval)}")));

    /// <summary>Fires once when NetDaemon starts the automation.</summary>
    protected void AtStartup() => Subscribe(Scheduler.Schedule(TimeSpan.Zero, () => Fire("NetDaemon started")));

    public void Dispose()
    {
        lock (_gate)
        {
            _disposed = true;
            foreach (var s in _subscriptions)
            {
                s.Dispose();
            }

            _subscriptions.Clear();
        }

        GC.SuppressFinalize(this);
    }

    /// <summary>Start a run for <paramref name="trigger"/>; skipped when one is already busy.</summary>
    protected void Fire(string trigger)
    {
        lock (_gate)
        {
            if (_disposed)
            {
                return;
            }

            if (_running)
            {
                Tracer.Run(trigger).Trigger($"{trigger} (skipped: the previous run is still busy)");
                return;
            }

            _running = true;
        }

        _ = RunAsync(trigger);
    }

    private async Task RunAsync(string trigger)
    {
        var run = new AutomationRun(Home, Scheduler, Tracer.Run(trigger), DryRun);
        try
        {
            run.Trace.Trigger(trigger);
            if (!Conditions(run))
            {
                run.Trace.Note(null, "Stopped: not all conditions were met");
                return;
            }

            await Actions(run).ConfigureAwait(false);
            run.Trace.Note(null, DryRun ? "Done (dry run: nothing was changed)" : "Done");
        }
        catch (Exception e)
        {
            run.Trace.Error(null, e);
        }
        finally
        {
            lock (_gate)
            {
                _running = false;
            }
        }
    }

    private void Subscribe(IDisposable subscription)
    {
        lock (_gate)
        {
            if (_disposed)
            {
                subscription.Dispose();
                return;
            }

            _subscriptions.Add(subscription);
        }
    }

    /// <summary>Whether a target covers an entity; plain entity lists are checked without the registry.</summary>
    private bool Covers(Target target, string entityId)
    {
        if (target.Entities.Contains(entityId) && (target.Domains.Count == 0 || target.Domains.Contains(TargetResolver.DomainOf(entityId))))
        {
            return true;
        }

        if (target.Areas.Count + target.Devices.Count + target.Floors.Count + target.Labels.Count + target.Pools.Count == 0)
        {
            return false;
        }

        return TargetResolver.Resolve(target, Home).Contains(entityId);
    }

    private static bool IsMissing(string? state) => state is null || Missing.Contains(state, StringComparer.OrdinalIgnoreCase);

    internal static string Describe(TimeSpan t) =>
        t.TotalSeconds < 60 ? $"{t.TotalSeconds:0} s"
        : t.TotalMinutes < 60 ? $"{t.TotalMinutes:0.#} min"
        : $"{t.TotalHours:0.#} h";

    internal static string DescribeRange(double? above, double? below) => (above, below) switch
    {
        ({ } a, { } b) => $"between {Num(a)} and {Num(b)}",
        ({ } a, null) => $"above {Num(a)}",
        (null, { } b) => $"below {Num(b)}",
        _ => "any number",
    };

    internal static string Num(double v) => v.ToString("0.###", CultureInfo.InvariantCulture);
}
