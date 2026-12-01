#nullable enable
namespace Companion.Tracing;

/// <summary>What a trace record describes.</summary>
public enum TraceKind
{
    /// <summary>The automation's view of something changed (e.g. "off, idle, next probe at 14:45").</summary>
    Decision,

    /// <summary>The automation acted, or would have acted in dry run.</summary>
    Action,

    /// <summary>Something went wrong.</summary>
    Error,

    /// <summary>Anything else worth keeping (start-up, configuration problems).</summary>
    Note,

    /// <summary>What started a run, e.g. "sensor.washer_power: 120 → 2.5 for 5 min".</summary>
    Trigger,

    /// <summary>A condition that was checked, with the value it saw and whether it passed.</summary>
    Condition,
}

/// <summary>One line in the trace log.</summary>
/// <param name="Time">When it happened.</param>
/// <param name="Automation">Automation name, e.g. "Washer done".</param>
/// <param name="Run">Run number within the automation since start-up; records of one run share it.</param>
/// <param name="Trigger">What started the run: an entity id, "timer", "startup".</param>
/// <param name="Kind">Decision, action, error or note.</param>
/// <param name="Scope">The part of the automation it is about (e.g. a plug id), or null.</param>
/// <param name="Text">Plain-language description: the decision, the action's reason, the error.</param>
/// <param name="Entity">The entity acted on, for actions.</param>
/// <param name="Service">The service called, e.g. "switch.turn_off", for actions.</param>
/// <param name="DryRun">For actions: true when it was only logged, not executed.</param>
/// <param name="Inputs">The values the automation saw when it acted (entity id or name to value).</param>
/// <param name="Passed">For conditions: whether it passed.</param>
public sealed record TraceRecord(
    DateTimeOffset Time,
    string Automation,
    long Run,
    string Trigger,
    TraceKind Kind,
    string? Scope,
    string Text,
    string? Entity = null,
    string? Service = null,
    bool? DryRun = null,
    IReadOnlyDictionary<string, string?>? Inputs = null,
    bool? Passed = null);

/// <summary>What an automation declares it reads and writes: the basis of the map and of conflict checks.</summary>
public sealed record AutomationInfo(string Name, IReadOnlyList<string> Reads, IReadOnlyList<string> Writes);

/// <summary>An entity written by more than one automation.</summary>
public sealed record Conflict(string Entity, IReadOnlyList<string> Automations);
