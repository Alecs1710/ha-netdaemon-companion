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
/// What happens when a trigger fires while a run is still busy (e.g. waiting) depends on <see cref="Mode"/>,
/// like Home Assistant's automation modes. A paused automation (kill switch off) ignores its triggers.
/// </remarks>
public abstract class CompanionAutomation : IDisposable
{
    /// <summary>At most this many runs wait in "queued" or run at once in "parallel".</summary>
    public const int MaxRuns = 10;
    private static readonly string[] Missing = ["unavailable", "unknown"];
    private readonly List<IDisposable> _subscriptions = [];
    private readonly List<AutomationRun> _active = [];
    private Task _queueTail = Task.CompletedTask; // queued mode: each run waits for the one before it
    private readonly Lock _gate = new();
    private int _waiting;
    private readonly Dictionary<string, (DateTimeOffset Due, string What)> _timers = new(StringComparer.Ordinal);
    private bool _disposed;

    protected CompanionAutomation(IHome home, IScheduler scheduler, ILogger? log, string name, bool dryRun, TraceHub? hub = null, RunMode mode = RunMode.Single)
    {
        Home = home;
        Scheduler = scheduler;
        Name = name;
        DryRun = dryRun;
        Mode = mode;
        Tracer = (hub ?? TraceHub.Default).For(name, log);
        Pools.Use(home);
    }

    public string Name { get; }

    public RunMode Mode { get; }

    /// <summary>True while the kill switch is off: triggers are ignored and nothing runs.</summary>
    public bool Paused { get; private set; }

    /// <summary>Runs going on right now.</summary>
    public int ActiveRuns
    {
        get
        {
            lock (_gate)
            {
                return _active.Count;
            }
        }
    }

    /// <summary>Pause (stopping what runs now) or resume. Traced, so the Timeline shows it.</summary>
    public void SetPaused(bool paused, string reason)
    {
        lock (_gate)
        {
            if (Paused == paused)
            {
                return;
            }

            Paused = paused;
        }

        Tracer.Run(reason).Note(null, paused ? $"Paused: {reason}" : $"Running again: {reason}");
        if (paused)
        {
            Stop(reason);
        }
    }

    /// <summary>Stop every run going on now (they stop at their next step or wait).</summary>
    public int Stop(string reason)
    {
        List<AutomationRun> runs;
        lock (_gate)
        {
            runs = _active.ToList();
        }

        foreach (var r in runs)
        {
            r.Stop(reason);
        }

        return runs.Count;
    }

    /// <summary>What it is doing now, for the live view: each run, and each "stays like that for" timer.</summary>
    public IReadOnlyList<string> Activity
    {
        get
        {
            lock (_gate)
            {
                return _active.Select(r => r.Doing)
                    .Concat(_timers.Values.Select(t => $"{t.What}: fires at {t.Due.ToLocalTime():HH:mm:ss} if it stays")).ToList();
            }
        }
    }

    private IDisposable Timer(string key, string what, TimeSpan wait, Action fire)
    {
        lock (_gate)
        {
            _timers[key] = (Scheduler.Now + wait, what);
        }

        var handle = Scheduler.Schedule(wait, () =>
        {
            lock (_gate)
            {
                _timers.Remove(key);
            }

            fire();
        });
        return System.Reactive.Disposables.Disposable.Create(() =>
        {
            handle.Dispose();
            lock (_gate)
            {
                _timers.Remove(key);
            }
        });
    }

    /// <summary>Start a run now, as if a trigger fired (conditions still apply).</summary>
    public void RunNow(string reason) => Fire(reason);

    /// <summary>When true, actions are traced but not executed.</summary>
    public bool DryRun { get; }

    /// <summary>The Home Assistant wrapper used by triggers, conditions and actions.</summary>
    protected IHome Home { get; }

    protected IScheduler Scheduler { get; }

    /// <summary>NetDaemon's full Home Assistant API, for C# blocks. Null in tests.</summary>
    protected IHaContext? Ha { get; set; }

    protected AutomationTracer Tracer { get; }

    /// <summary>The name the next trigger set up gets (its runs see it as <see cref="AutomationRun.Trigger"/>).</summary>
    protected string? NextTriggerId { get; set; }

    /// <summary>Decide whether a run continues. Use <see cref="AutomationRun.All"/> so every condition is traced.</summary>
    protected abstract bool Conditions(AutomationRun run);

    /// <summary>Called for every new run before it starts (e.g. to give it its slots).</summary>
    protected virtual void Prepare(AutomationRun run)
    {
    }

    /// <summary>The actions of a run.</summary>
    protected abstract Task Actions(AutomationRun run);

    /// <summary>Declare entities for the map and conflict detection.</summary>
    protected void Declare(IEnumerable<string> reads, IEnumerable<string> writes) => Tracer.Reads(reads).Writes(writes);

    /// <summary>
    /// Fires when <paramref name="entity"/> changes state, optionally only from/to given states and only
    /// once it has stayed in the new state for <paramref name="forTime"/>.
    /// Going "unavailable"/"unknown" is not a change, unless <paramref name="from"/> or <paramref name="to"/> name
    /// them. What changed meanwhile is: an entity that was off, went missing and comes back on went from off to on.
    /// With <paramref name="onReturn"/>, coming back counts as a change whatever it was before.
    /// </summary>
    protected void WhenState(string entity, string? from = null, string? to = null, TimeSpan? forTime = null, bool onReturn = false) =>
        WhenState(Target.Entity(entity), from, to, forTime, onReturn: onReturn);

    /// <summary>Like <see cref="WhenState(string, string?, string?, TimeSpan?, bool)"/> for any entity in a target (each has its own timer).</summary>
    protected void WhenState(Target target, string? from = null, string? to = null, TimeSpan? forTime = null, string? attribute = null, bool onReturn = false)
    {
        var triggerId = NextTriggerId;
        var pendings = new Dictionary<string, IDisposable>(StringComparer.Ordinal);
        var away = new Dictionary<string, (string? Value, bool Waiting)>(StringComparer.Ordinal); // what entities that went missing were
        var namesMissing = (from is not null && IsMissing(from)) || (to is not null && IsMissing(to));
        bool Cancel(string entity)
        {
            if (!pendings.Remove(entity, out var old))
            {
                return false;
            }

            old.Dispose();
            return true;
        }

        Subscribe(Home.StateChanges
            .Where(c => Covers(target, c.EntityId))
            .Subscribe(c =>
            {
                var entity = c.EntityId;
                var (oldValue, newValue) = attribute is null ? (c.Old, c.New) : c.Attribute(attribute);
                var returned = false; // it comes back, and that alone counts
                var back = "";
                if (!namesMissing && IsMissing(c.New))
                {
                    var waiting = Cancel(entity);
                    if (!IsMissing(c.Old))
                    {
                        away[entity] = (oldValue, waiting);
                    }

                    return;
                }

                if (!namesMissing && IsMissing(c.Old))
                {
                    var known = away.Remove(entity, out var before);
                    if (known)
                    {
                        oldValue = before.Value;
                    }
                    else if (attribute is null && !onReturn)
                    {
                        return; // what it was before is not known
                    }

                    // Back as it was in the middle of a "stays like that for": that starts again.
                    returned = onReturn || (before.Waiting && oldValue == newValue);
                    back = $" (back from {c.Old ?? "missing"})";
                }

                if (oldValue == newValue && !returned)
                {
                    return;
                }

                Cancel(entity);
                if ((from is not null && oldValue != from && !returned) || (to is not null && newValue != to))
                {
                    return;
                }

                var what = $"{entity}{(attribute is null ? "" : "." + attribute)}: {(IsMissing(oldValue) ? "?" : oldValue)} → {newValue ?? "?"}{back}";
                if (forTime is { } wait)
                {
                    pendings[entity] = Timer($"state:{entity}:{attribute}", what, wait, () =>
                    {
                        pendings.Remove(entity);
                        Fire($"{what} for {Describe(wait)}", triggerId);
                    });
                }
                else
                {
                    Fire(what, triggerId);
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
        var triggerId = NextTriggerId;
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
                    pendings[entity] = Timer($"number:{entity}", what, wait, () =>
                    {
                        pendings.Remove(entity);
                        Fire($"{what} for {Describe(wait)}", triggerId);
                    });
                }
                else
                {
                    Fire(what, triggerId);
                }
            }));
    }

    /// <summary>Fires every day at the given local time.</summary>
    protected void AtTime(int hour, int minute)
    {
        var triggerId = NextTriggerId;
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
                Fire($"time {hour:00}:{minute:00}", triggerId);
                ScheduleNext();
            }));
        }

        ScheduleNext();
    }

    /// <summary>Fires at sunrise or sunset (from sun.sun), shifted by an offset (negative: before).</summary>
    protected void AtSun(bool sunrise, TimeSpan offset)
    {
        var triggerId = NextTriggerId;
        var name = sunrise ? "sunrise" : "sunset";
        void ScheduleNext(TimeSpan retry)
        {
            var text = Home.Attribute("sun.sun", sunrise ? "next_rising" : "next_setting");
            if (!DateTimeOffset.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.None, out var at))
            {
                Subscribe(Scheduler.Schedule(retry, () => ScheduleNext(TimeSpan.FromMinutes(5)))); // sun.sun not there yet
                return;
            }

            var when = at + offset;
            if (when <= Scheduler.Now)
            {
                when = when.AddDays(1); // the offset put it in the past: tomorrow's (close enough within a day)
            }

            Subscribe(Scheduler.Schedule(when, () =>
            {
                Fire(offset == TimeSpan.Zero ? name : $"{name} {(offset < TimeSpan.Zero ? "-" : "+")}{Describe(offset.Duration())}", triggerId);
                Subscribe(Scheduler.Schedule(TimeSpan.FromMinutes(2), () => ScheduleNext(TimeSpan.FromMinutes(1))));
            }));
        }

        ScheduleNext(TimeSpan.FromMinutes(1));
    }

    /// <summary>Fires on a Home Assistant event, optionally only when its data has the given values.</summary>
    protected void WhenEvent(string eventType, IReadOnlyDictionary<string, string>? match = null)
    {
        var triggerId = NextTriggerId;
        Subscribe(Home.Events.Where(e => e.Type == eventType).Subscribe(e =>
        {
            if (match is not null && match.Any(kv => HaHome.AttributeText(e.Data, kv.Key) != kv.Value))
            {
                return;
            }

            Fire($"event {eventType}", triggerId);
        }));
    }

    /// <summary>Fires repeatedly with the given interval.</summary>
    protected void Every(TimeSpan interval)
    {
        var triggerId = NextTriggerId;
        Subscribe(Scheduler.SchedulePeriodic(interval, () => Fire($"every {Describe(interval)}", triggerId)));
    }

    /// <summary>Fires once when NetDaemon starts the automation.</summary>
    protected void AtStartup()
    {
        var triggerId = NextTriggerId;
        Subscribe(Scheduler.Schedule(TimeSpan.Zero, () => Fire("NetDaemon started", triggerId)));
    }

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

        Stop("the automation was replaced or removed");
        GC.SuppressFinalize(this);
    }

    /// <summary>Start a run for <paramref name="trigger"/>, following <see cref="Mode"/>.</summary>
    protected void Fire(string trigger, string? triggerId = null)
    {
        if (!string.IsNullOrEmpty(triggerId))
        {
            trigger = $"{triggerId}: {trigger}"; // the Timeline shows which trigger it was
        }

        AutomationRun run;
        List<AutomationRun> restart = [];
        Task before = Task.CompletedTask;
        TaskCompletionSource? turn = null;
        lock (_gate)
        {
            if (_disposed || Paused)
            {
                return;
            }

            var skip = Mode switch
            {
                RunMode.Single when _active.Count > 0 => "the previous run is still busy",
                RunMode.Queued when _waiting >= MaxRuns => $"{MaxRuns} runs are already waiting",
                RunMode.Parallel when _active.Count >= MaxRuns => $"{MaxRuns} runs are already going",
                _ => null,
            };
            if (skip is not null)
            {
                Tracer.Run(trigger).Trigger($"{trigger} (skipped: {skip})");
                return;
            }

            if (Mode == RunMode.Restart)
            {
                restart = _active.ToList();
            }

            run = new AutomationRun(Home, Scheduler, Tracer.Run(trigger), DryRun) { Trigger = triggerId };
            Prepare(run);
            _active.Add(run);
            if (Mode == RunMode.Queued)
            {
                _waiting++;
                before = _queueTail;
                turn = new TaskCompletionSource();
                _queueTail = turn.Task;
            }
        }

        // Stopped outside the lock: a stopped run finishes (and leaves _active) right away.
        foreach (var r in restart)
        {
            r.Stop("restarted by a new trigger");
        }

        _ = RunAsync(trigger, run, before, turn);
    }

    private async Task RunAsync(string trigger, AutomationRun run, Task before, TaskCompletionSource? turn)
    {
        var queued = turn is not null;
        var holding = false;
        try
        {
            run.Trace.Trigger(trigger);
            if (queued)
            {
                if (!before.IsCompleted)
                {
                    // Resume as soon as the previous run ends (inline, like waits), or when this one is stopped.
                    var go = new TaskCompletionSource();
                    using var stop = run.Token.Register(() => go.TrySetCanceled(run.Token));
                    _ = before.ContinueWith(_ => go.TrySetResult(), CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
                    await go.Task.ConfigureAwait(false);
                }

                holding = true;
                lock (_gate)
                {
                    _waiting--;
                }
            }

            if (!Conditions(run))
            {
                run.Trace.Note(null, "Stopped: not all conditions were met");
                return;
            }

            await Actions(run).ConfigureAwait(false);
            run.Trace.Note(null, DryRun ? "Done (dry run: nothing was changed)" : "Done");
        }
        catch (StopRunException e)
        {
            run.Trace.Quiet = false;
            run.Trace.Note(null, $"Stopped: {e.Message}");
        }
        catch (OperationCanceledException) when (run.Token.IsCancellationRequested)
        {
            run.Trace.Quiet = false;
            run.Trace.Note(null, $"Stopped: {run.StopReason ?? "stopped"}");
        }
        catch (Exception e)
        {
            run.Trace.Quiet = false;
            run.Trace.Error(null, e);
        }
        finally
        {
            if (queued && !holding)
            {
                // Stopped while waiting: the next run must still wait for the one before this.
                _ = before.ContinueWith(_ => turn!.TrySetResult(), CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
            }
            else
            {
                turn?.TrySetResult();
            }

            lock (_gate)
            {
                if (queued && !holding)
                {
                    _waiting--;
                }

                _active.Remove(run);
            }

            run.Dispose();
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
        if (target.Except is null && target.Entities.Contains(entityId) && (target.Domains.Count == 0 || target.Domains.Contains(TargetResolver.DomainOf(entityId))))
        {
            return true;
        }

        if (target.Except is null && target.Areas.Count + target.Devices.Count + target.Floors.Count + target.Labels.Count + target.Pools.Count == 0)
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

/// <summary>What happens when a trigger fires while a run is still busy.</summary>
public enum RunMode
{
    /// <summary>The new trigger is skipped.</summary>
    Single,

    /// <summary>The busy run stops and a new one starts.</summary>
    Restart,

    /// <summary>The new run waits for the busy one to finish.</summary>
    Queued,

    /// <summary>Both run at the same time.</summary>
    Parallel,
}
