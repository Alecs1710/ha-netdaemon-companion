#nullable enable
namespace Charging;

/// <summary>Bound from <c>ChargingConfig.yaml</c>. Every entity id lives there, none in code.</summary>
public sealed class ChargingConfig
{
    /// <summary>Forces dry run regardless of <see cref="DryRunEntity"/>: the app only logs what it would do.</summary>
    public bool DryRun { get; set; }

    /// <summary>
    /// <c>input_boolean</c> that controls dry run from Home Assistant: dry run unless it is <c>off</c>.
    /// A missing helper counts as dry run.
    /// </summary>
    public string? DryRunEntity { get; set; }

    /// <summary>
    /// Optional <c>input_boolean</c> kill switch. When set, the engine only acts while it is <c>on</c>;
    /// a missing entity counts as off.
    /// </summary>
    public string? EnabledEntity { get; set; }

    /// <summary><c>input_boolean</c> for "Salir de casa".</summary>
    public string? LeavingHomeEntity { get; set; }

    /// <summary>Periodic evaluation, on top of the evaluation on every relevant state change.</summary>
    public int EvaluateEverySeconds { get; set; } = 30;

    public SettingsConfig Settings { get; set; } = new();
    public List<PlugConfig> Plugs { get; set; } = [];
    public List<DeviceConfig> Devices { get; set; } = [];
}

public sealed class SettingsConfig
{
    public string? IdleThresholdEntity { get; set; }
    public string? IdleMinutesEntity { get; set; }
    public string? HysteresisEntity { get; set; }
    public string? CooldownMinutesEntity { get; set; }

    /// <summary>How often a plug cut for being idle is switched on again to look for a device.</summary>
    public double ProbeIntervalMinutes { get; set; } = 60;
}

public sealed class PlugConfig
{
    public string Id { get; set; } = "";
    public string Switch { get; set; } = "";
    public string? Power { get; set; }

    /// <summary><c>input_select</c> with "Carga Inteligente" / "Estacion de Trabajo" / "Manual".</summary>
    public string? Mode { get; set; }

    /// <summary>Optional <c>input_text</c> that receives the status text.</summary>
    public string? Status { get; set; }
}

public sealed class DeviceConfig
{
    public string Id { get; set; } = "";
    public string? Name { get; set; }
    public string Battery { get; set; } = "";

    /// <summary>Entity that says whether the device is on external power.</summary>
    public string ChargingEntity { get; set; } = "";

    /// <summary>
    /// States of <see cref="ChargingEntity"/> that mean "on charger". Empty means <c>charging</c>/<c>full</c>.
    /// (No default in the initializer: the configuration binder appends to a pre-filled list instead of replacing it.)
    /// </summary>
    public List<string> ChargingStates { get; set; } = [];

    public IReadOnlyList<string> EffectiveChargingStates => ChargingStates.Count > 0 ? ChargingStates : ["charging", "full"];

    public string? LimitEntity { get; set; }
    public double DefaultLimit { get; set; } = 80;

    /// <summary>Optional <c>input_boolean</c>: charge to 100 % while "Salir de casa" is on.</summary>
    public string? LeavingFullEntity { get; set; }
}
