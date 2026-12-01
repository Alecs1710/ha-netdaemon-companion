#nullable enable
using System.IO;
using Microsoft.Extensions.Logging;

namespace Companion.Tracing;

/// <summary>
/// Collects traces from every automation. Automations get their tracer with
/// <c>TraceHub.Default.For("Name", logger)</c>.
/// </summary>
/// <remarks>
/// All NetDaemon apps in source mode are compiled into one assembly, so a shared static hub is how
/// automations reach the same trace store without needing custom dependency-injection registration.
/// </remarks>
public sealed class TraceHub
{
    /// <summary>Default trace folder on Home Assistant; included in HA backups.</summary>
    public const string DefaultFolder = "/config/companion";

    private static TraceHub? _default;
    private readonly Lock _gate = new();
    private readonly Dictionary<string, AutomationTracer> _automations = new(StringComparer.Ordinal);
    private readonly Func<DateTimeOffset> _clock;
    private ITraceSink _sink;
    private IReadOnlyList<Conflict> _conflicts = [];

    public TraceHub(ITraceSink sink, Func<DateTimeOffset>? clock = null)
    {
        _sink = sink;
        _clock = clock ?? (() => DateTimeOffset.Now);
    }

    /// <summary>
    /// The shared hub. Writes to <see cref="DefaultFolder"/> when <c>/config</c> exists (inside the
    /// NetDaemon add-on), otherwise discards.
    /// </summary>
    public static TraceHub Default
    {
        get
        {
            if (_default is null)
            {
                ITraceSink sink = Directory.Exists("/config") ? new FileTraceSink(DefaultFolder) : new NullTraceSink();
                Interlocked.CompareExchange(ref _default, new TraceHub(sink), null);
            }

            return _default;
        }
    }

    internal DateTimeOffset Now => _clock();

    /// <summary>Entities written by more than one automation.</summary>
    public IReadOnlyList<Conflict> Conflicts
    {
        get
        {
            lock (_gate)
            {
                return _conflicts;
            }
        }
    }

    public IReadOnlyList<AutomationInfo> Automations
    {
        get
        {
            lock (_gate)
            {
                return _automations.Values.Select(a => a.Info).OrderBy(a => a.Name, StringComparer.Ordinal).ToList();
            }
        }
    }

    /// <summary>Replace where traces go, e.g. another folder or retention from configuration.</summary>
    public void UseSink(ITraceSink sink)
    {
        lock (_gate)
        {
            _sink = sink;
            WriteManifestLocked();
        }
    }

    /// <summary>The tracer for one automation. Calling it again with the same name returns the same tracer.</summary>
    public AutomationTracer For(string automation, ILogger? log = null)
    {
        lock (_gate)
        {
            if (!_automations.TryGetValue(automation, out var tracer))
            {
                tracer = new AutomationTracer(this, automation, log);
                _automations[automation] = tracer;
            }
            else if (log is not null)
            {
                tracer.Log = log;
            }

            return tracer;
        }
    }

    internal void Write(TraceRecord record, ILogger? log)
    {
        lock (_gate)
        {
            try
            {
                _sink.Write(record);
            }
            catch (Exception e)
            {
                // Tracing must never break an automation.
                log?.LogWarning(e, "Could not write trace record");
            }
        }

        if (log is null)
        {
            return;
        }

        var scope = record.Scope is null ? "" : "/" + record.Scope;
        switch (record.Kind)
        {
            case TraceKind.Action:
                log.LogInformation(
                    "[trace] {Automation}{Scope} #{Run} {DryRun}{Service} {Entity}: {Text}",
                    record.Automation, scope, record.Run, record.DryRun == true ? "[DRY-RUN] would " : "", record.Service, record.Entity, record.Text);
                break;
            case TraceKind.Error:
                log.LogError("[trace] {Automation}{Scope} #{Run} error: {Text}", record.Automation, scope, record.Run, record.Text);
                break;
            case TraceKind.Condition:
                log.LogInformation("[trace] {Automation} #{Run} {Mark} {Text}", record.Automation, record.Run, record.Passed == true ? "pass" : "FAIL", record.Text);
                break;
            default:
                log.LogInformation("[trace] {Automation}{Scope} #{Run}: {Text}", record.Automation, scope, record.Run, record.Text);
                break;
        }
    }

    internal void Declared(ILogger? log)
    {
        IReadOnlyList<Conflict> added;
        lock (_gate)
        {
            var before = _conflicts.Select(c => c.Entity + "|" + string.Join(",", c.Automations)).ToHashSet(StringComparer.Ordinal);
            _conflicts = _automations.Values
                .SelectMany(a => a.Info.Writes.Select(e => (Entity: e, a.Info.Name)))
                .GroupBy(x => x.Entity, StringComparer.Ordinal)
                .Where(g => g.Select(x => x.Name).Distinct().Count() > 1)
                .Select(g => new Conflict(g.Key, g.Select(x => x.Name).Distinct().OrderBy(n => n, StringComparer.Ordinal).ToList()))
                .OrderBy(c => c.Entity, StringComparer.Ordinal)
                .ToList();
            added = _conflicts.Where(c => !before.Contains(c.Entity + "|" + string.Join(",", c.Automations))).ToList();
            WriteManifestLocked();
        }

        foreach (var c in added)
        {
            log?.LogWarning("[trace] Conflict: {Entity} is written by {Automations}", c.Entity, string.Join(" and ", c.Automations));
        }
    }

    private void WriteManifestLocked()
    {
        try
        {
            _sink.WriteManifest(_automations.Values.Select(a => a.Info).OrderBy(a => a.Name, StringComparer.Ordinal).ToList(), _conflicts);
        }
        catch
        {
            // Tracing must never break an automation; the next declaration retries.
        }
    }
}

/// <summary>Tracing for one automation.</summary>
public sealed class AutomationTracer
{
    private readonly TraceHub _hub;
    private readonly Lock _gate = new();
    private readonly SortedSet<string> _reads = new(StringComparer.Ordinal);
    private readonly SortedSet<string> _writes = new(StringComparer.Ordinal);
    private readonly Dictionary<string, string> _lastDecision = new(StringComparer.Ordinal);
    private long _runs;

    internal AutomationTracer(TraceHub hub, string name, ILogger? log)
    {
        _hub = hub;
        Name = name;
        Log = log;
    }

    public string Name { get; }
    internal ILogger? Log { get; set; }

    internal AutomationInfo Info
    {
        get
        {
            lock (_gate)
            {
                return new AutomationInfo(Name, _reads.ToList(), _writes.ToList());
            }
        }
    }

    /// <summary>Declare entities this automation reads (for the map).</summary>
    public AutomationTracer Reads(IEnumerable<string?> entityIds)
    {
        lock (_gate)
        {
            foreach (var id in entityIds.Where(id => !string.IsNullOrWhiteSpace(id)))
            {
                _reads.Add(id!);
            }
        }

        _hub.Declared(Log);
        return this;
    }

    /// <summary>Declare entities this automation changes (for the map and conflict detection).</summary>
    public AutomationTracer Writes(IEnumerable<string?> entityIds)
    {
        lock (_gate)
        {
            foreach (var id in entityIds.Where(id => !string.IsNullOrWhiteSpace(id)))
            {
                _writes.Add(id!);
            }
        }

        _hub.Declared(Log);
        return this;
    }

    /// <summary>Start a run, e.g. for one state change or timer tick.</summary>
    public TraceRun Run(string trigger) => new(this, trigger);

    /// <summary>Forget remembered decisions, so the next run records every scope again (e.g. after re-enabling).</summary>
    public void ResetDecisions()
    {
        lock (_gate)
        {
            _lastDecision.Clear();
        }
    }

    internal long NextRun()
    {
        lock (_gate)
        {
            return ++_runs;
        }
    }

    internal bool DecisionChanged(string scope, string text)
    {
        lock (_gate)
        {
            if (_lastDecision.TryGetValue(scope, out var last) && last == text)
            {
                return false;
            }

            _lastDecision[scope] = text;
            return true;
        }
    }

    internal void Write(TraceRecord record) => _hub.Write(record, Log);
    internal DateTimeOffset Now => _hub.Now;
}

/// <summary>
/// One run of an automation. Records are written as they happen; a run that records nothing leaves no
/// trace and uses no run number.
/// </summary>
public sealed class TraceRun
{
    private readonly AutomationTracer _tracer;
    private readonly string _trigger;
    private long _run;

    internal TraceRun(AutomationTracer tracer, string trigger)
    {
        _tracer = tracer;
        _trigger = trigger;
    }

    /// <summary>Run number, or 0 while nothing has been recorded.</summary>
    public long Number => _run;

    /// <summary>While true only errors are recorded (used inside long loops, so they don't flood the Timeline).</summary>
    public bool Quiet { get; set; }

    /// <summary>
    /// Record how the automation sees <paramref name="scope"/> now. Only written when it differs from the
    /// last decision for that scope, so periodic runs do not flood the trace.
    /// </summary>
    public void Decision(string scope, string text)
    {
        if (_tracer.DecisionChanged(scope, text))
        {
            Write(TraceKind.Decision, scope, text);
        }
    }

    /// <summary>Record an action (or, in dry run, an action that was only logged), with the inputs that led to it.</summary>
    public void Action(string? scope, string entity, string service, string reason, bool dryRun, IReadOnlyDictionary<string, string?>? inputs = null) =>
        Write(TraceKind.Action, scope, reason, entity, service, dryRun, inputs);

    public void Error(string? scope, string text) => Write(TraceKind.Error, scope, text);

    public void Error(string? scope, Exception e) => Write(TraceKind.Error, scope, $"{e.GetType().Name}: {e.Message}");

    public void Note(string? scope, string text) => Write(TraceKind.Note, scope, text);

    /// <summary>Record what started this run.</summary>
    public void Trigger(string text) => Write(TraceKind.Trigger, null, text);

    /// <summary>Record a checked condition, what it saw, and whether it passed.</summary>
    public void Condition(string text, bool passed) => Write(TraceKind.Condition, null, text, passed: passed);

    private void Write(
        TraceKind kind,
        string? scope,
        string text,
        string? entity = null,
        string? service = null,
        bool? dryRun = null,
        IReadOnlyDictionary<string, string?>? inputs = null,
        bool? passed = null)
    {
        if (Quiet && kind != TraceKind.Error)
        {
            return;
        }

        if (_run == 0)
        {
            _run = _tracer.NextRun();
        }

        _tracer.Write(new TraceRecord(_tracer.Now, _tracer.Name, _run, _trigger, kind, scope, text, entity, service, dryRun, inputs, passed));
    }
}
