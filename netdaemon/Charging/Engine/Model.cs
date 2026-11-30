#nullable enable
namespace Charging.Core;

/// <summary>How a plug is managed, mirrored from its <c>input_select.modo_enchufe_*</c>.</summary>
public enum PlugMode
{
    /// <summary>"Carga Inteligente": cut at the battery limit or when idle, re-arm by hysteresis or probing.</summary>
    SmartCharge,

    /// <summary>"Estacion de Trabajo": the plug is kept on.</summary>
    Workstation,

    /// <summary>"Manual": the engine never touches the plug.</summary>
    Manual,
}

/// <summary>Tunables, read from the <c>input_number.carga_*</c> helpers.</summary>
public sealed record ChargingSettings
{
    /// <summary>Below this power (W) the plug counts as idle.</summary>
    public double IdleThresholdW { get; init; } = 0.5;

    /// <summary>How long the plug must stay idle before it is cut.</summary>
    public TimeSpan IdleDuration { get; init; } = TimeSpan.FromMinutes(15);

    /// <summary>A device cut at its limit is re-armed once it drops this many points below it.</summary>
    public double HysteresisPct { get; init; } = 20;

    /// <summary>Minimum time a plug stays off after the engine (or the user) switched it off.</summary>
    public TimeSpan Cooldown { get; init; } = TimeSpan.FromMinutes(15);

    /// <summary>A plug that was cut for being idle is switched on again this often, to find newly plugged devices.</summary>
    public TimeSpan ProbeInterval { get; init; } = TimeSpan.FromMinutes(60);

    /// <summary>A device that went on charger this long before the session started can still be attributed to it.</summary>
    public TimeSpan AssignmentWindow { get; init; } = TimeSpan.FromMinutes(2);

    /// <summary>How long to wait for HA to reflect a command before treating the plug state as authoritative again.</summary>
    public TimeSpan CommandTimeout { get; init; } = TimeSpan.FromSeconds(60);
}

/// <summary>Current reading of one battery-powered device (phone, tablet, watch, laptop).</summary>
/// <param name="Id">Stable key from the configuration.</param>
/// <param name="Name">Friendly name, used in the status text.</param>
/// <param name="BatteryPct">Battery level, or null when unknown/unavailable.</param>
/// <param name="OnCharger">True when the device reports external power (e.g. <c>charging</c>/<c>full</c>, or <c>Online</c> for the Legion), null when unknown.</param>
/// <param name="OnChargerSince">When the device last went on charger; null when not on charger or unknown.</param>
/// <param name="Limit">Configured charge limit (%).</param>
/// <param name="ChargeFullWhenLeaving">True when "Salir de casa" should take this device to 100 %.</param>
public sealed record DeviceReading(
    string Id,
    string Name,
    double? BatteryPct,
    bool? OnCharger,
    DateTimeOffset? OnChargerSince,
    double Limit,
    bool ChargeFullWhenLeaving);

/// <summary>Current reading of one smart plug.</summary>
/// <param name="Id">Stable key from the configuration.</param>
/// <param name="Mode">Management mode.</param>
/// <param name="IsOn">Switch state, or null when unavailable/unknown.</param>
/// <param name="PowerW">Power draw, or null when unknown.</param>
public sealed record PlugReading(string Id, PlugMode Mode, bool? IsOn, double? PowerW);

/// <summary>Everything the engine needs for one evaluation.</summary>
public sealed record Snapshot(
    DateTimeOffset Now,
    bool LeavingHome,
    ChargingSettings Settings,
    IReadOnlyList<PlugReading> Plugs,
    IReadOnlyList<DeviceReading> Devices);

public enum CommandKind
{
    TurnOn,
    TurnOff,
}

/// <summary>An action the host must perform on a plug.</summary>
public sealed record PlugCommand(string PlugId, CommandKind Kind, string Reason);

/// <summary>
/// Result of an evaluation: commands to execute, the status text for every plug, which device each plug
/// is charging, and a plain-language explanation of why each plug is in its current state.
/// </summary>
public sealed record EngineResult(
    IReadOnlyList<PlugCommand> Commands,
    IReadOnlyDictionary<string, string> Status,
    IReadOnlyDictionary<string, string?> AssignedDevices,
    IReadOnlyDictionary<string, string> Explanations);

/// <summary>Status texts written to <c>input_text.enchufe_*_dispositivo</c>.</summary>
public static class StatusText
{
    public const string Manual = "Manual";
    public const string Workstation = "Estacion de Trabajo";
    public const string Unavailable = "No disponible";
    public const string External = "Dispositivo Externo";
    public const string Waiting = "Esperando dispositivo";
    public const string Suspended = "Suspension";
    public static string Charging(string device) => $"Cargando: {device}";
    public static string Full(string device) => $"Carga Completa: {device}";
}
