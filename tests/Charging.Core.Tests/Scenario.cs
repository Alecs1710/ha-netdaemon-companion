using Charging.Core;

namespace Charging.Core.Tests;

/// <summary>
/// A tiny simulated house: one or more plugs and devices, a clock, and an engine whose commands are
/// applied to the simulated plugs (as Home Assistant would) unless told otherwise.
/// </summary>
internal sealed class Scenario
{
    private readonly ChargingEngine _engine = new();
    private readonly Dictionary<string, PlugReading> _plugs = new();
    private readonly Dictionary<string, DeviceReading> _devices = new();

    public DateTimeOffset Now { get; private set; } = new(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);
    public bool LeavingHome { get; set; }
    public ChargingSettings Settings { get; set; } = new();
    public EngineResult Last { get; private set; } = null!;
    public List<PlugCommand> History { get; } = new();

    public Scenario Plug(string id, bool? on, double? power = 0, PlugMode mode = PlugMode.SmartCharge)
    {
        _plugs[id] = new PlugReading(id, mode, on, power);
        return this;
    }

    public Scenario Device(string id, double? battery, bool? onCharger = false, double limit = 80, bool fullWhenLeaving = false)
    {
        _devices[id] = new DeviceReading(id, id, battery, onCharger, onCharger == true ? Now : null, limit, fullWhenLeaving);
        return this;
    }

    public PlugReading P(string id) => _plugs[id];
    public DeviceReading D(string id) => _devices[id];

    public void SetPower(string plug, double? watts) => _plugs[plug] = _plugs[plug] with { PowerW = watts };
    public void SetSwitch(string plug, bool? on) => _plugs[plug] = _plugs[plug] with { IsOn = on };
    public void SetMode(string plug, PlugMode mode) => _plugs[plug] = _plugs[plug] with { Mode = mode };
    public void SetBattery(string device, double? pct) => _devices[device] = _devices[device] with { BatteryPct = pct };

    public void SetOnCharger(string device, bool? onCharger)
    {
        var d = _devices[device];
        var since = onCharger == true ? (d.OnCharger == true ? d.OnChargerSince : Now) : null;
        _devices[device] = d with { OnCharger = onCharger, OnChargerSince = since };
    }

    public void Advance(TimeSpan by) => Now += by;

    /// <summary>Run one evaluation; when <paramref name="apply"/> is true the commands take effect on the plugs.</summary>
    public IReadOnlyList<PlugCommand> Tick(bool apply = true)
    {
        Last = _engine.Evaluate(new Snapshot(Now, LeavingHome, Settings, _plugs.Values.ToList(), _devices.Values.ToList()));
        History.AddRange(Last.Commands);
        if (apply)
        {
            foreach (var c in Last.Commands)
            {
                SetSwitch(c.PlugId, c.Kind == CommandKind.TurnOn);
                if (c.Kind == CommandKind.TurnOff)
                {
                    SetPower(c.PlugId, 0);
                }
            }
        }

        return Last.Commands;
    }

    /// <summary>Tick every minute for <paramref name="duration"/>; returns all commands issued.</summary>
    public List<PlugCommand> Run(TimeSpan duration, Action? eachMinute = null)
    {
        var issued = new List<PlugCommand>();
        var end = Now + duration;
        while (Now < end)
        {
            Advance(TimeSpan.FromMinutes(1));
            eachMinute?.Invoke();
            issued.AddRange(Tick());
        }

        return issued;
    }

    public string Status(string plug) => Last.Status[plug];
    public string? Assigned(string plug) => Last.AssignedDevices.GetValueOrDefault(plug);
}
