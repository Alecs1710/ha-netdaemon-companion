#nullable enable
namespace Charging.Core;

/// <summary>
/// Pure charging state machine. It holds per-plug memory between evaluations but never talks to
/// Home Assistant: the host feeds it a <see cref="Snapshot"/> and executes the returned commands.
/// </summary>
/// <remarks>
/// Per plug in <see cref="PlugMode.SmartCharge"/>:
/// <list type="bullet">
/// <item><b>On</b>: a device that goes on charger during the session is assigned to the plug. The plug is
/// cut when the assigned device reaches its limit (<b>OffFull</b>) or, if no assigned device is charging,
/// when power stays below the idle threshold for the idle duration (<b>OffIdle</b>).</item>
/// <item><b>OffFull</b>: re-armed only when the device drops to <c>limit - hysteresis</c>, or when
/// "Salir de casa" asks for 100 %. Never on a timer.</item>
/// <item><b>OffIdle</b>: probed (switched on) every probe interval, so a device plugged in while the
/// plug was off is eventually found. This is what keeps a plug from getting stuck off.</item>
/// </list>
/// Every off state respects the cool-down. A change the engine did not command (the user switching the
/// plug by hand) is accepted: a manual "on" starts a new session, a manual "off" starts the cool-down.
/// </remarks>
public sealed class ChargingEngine
{
    private readonly Dictionary<string, PlugState> _plugs = new(StringComparer.Ordinal);

    /// <summary>Forget all memory, e.g. after the engine was disabled and enabled again.</summary>
    public void Reset() => _plugs.Clear();

    public EngineResult Evaluate(Snapshot snapshot)
    {
        var commands = new List<PlugCommand>();
        var status = new Dictionary<string, string>(StringComparer.Ordinal);
        var devices = snapshot.Devices.ToDictionary(d => d.Id, StringComparer.Ordinal);

        foreach (var plug in snapshot.Plugs)
        {
            if (!_plugs.TryGetValue(plug.Id, out var state))
            {
                state = new PlugState();
                _plugs[plug.Id] = state;
            }

            status[plug.Id] = plug.Mode switch
            {
                PlugMode.Manual => EvaluateManual(state),
                PlugMode.Workstation => EvaluateWorkstation(plug, state, snapshot, commands),
                _ => EvaluateSmart(plug, state, snapshot, devices, commands),
            };
        }

        // Drop memory for plugs that are no longer configured.
        foreach (var gone in _plugs.Keys.Except(snapshot.Plugs.Select(p => p.Id)).ToList())
        {
            _plugs.Remove(gone);
        }

        return new EngineResult(
            commands,
            status,
            _plugs.ToDictionary(kv => kv.Key, kv => kv.Value.AssignedDeviceId, StringComparer.Ordinal),
            _plugs.ToDictionary(kv => kv.Key, kv => kv.Value.Why ?? "", StringComparer.Ordinal));
    }

    private static string EvaluateManual(PlugState state)
    {
        state.Clear();
        state.Why = "Modo manual: el motor no toca este enchufe";
        return StatusText.Manual;
    }

    private static string EvaluateWorkstation(PlugReading plug, PlugState state, Snapshot s, List<PlugCommand> commands)
    {
        state.AssignedDeviceId = null;
        state.PowerLowSince = null;

        if (plug.IsOn is null)
        {
            state.Why = "Enchufe no disponible: sin acciones";
            return StatusText.Unavailable;
        }

        if (state.IsAwaitingCommand(plug, s))
        {
            state.Why = "Esperando a que Home Assistant aplique la orden";
            return StatusText.Workstation;
        }

        state.Phase = PlugPhase.On;
        state.Why = "Estacion de trabajo: se mantiene encendido";
        if (plug.IsOn == false)
        {
            Issue(plug, state, s, CommandKind.TurnOn, "modo estacion de trabajo", commands);
        }

        return StatusText.Workstation;
    }

    private string EvaluateSmart(
        PlugReading plug,
        PlugState state,
        Snapshot s,
        IReadOnlyDictionary<string, DeviceReading> devices,
        List<PlugCommand> commands)
    {
        if (plug.IsOn is null)
        {
            state.Why = "Enchufe no disponible: sin acciones";
            return StatusText.Unavailable;
        }

        var isOn = plug.IsOn.Value;

        if (state.IsAwaitingCommand(plug, s))
        {
            state.Why = "Esperando a que Home Assistant aplique la orden";
            return state.LastStatus ?? StatusText.Waiting;
        }

        Reconcile(state, isOn, s.Now);

        var assigned = state.AssignedDeviceId is { } id && devices.TryGetValue(id, out var d) ? d : null;
        var text = isOn
            ? EvaluateSmartOn(plug, state, s, devices, assigned, commands)
            : EvaluateSmartOff(plug, state, s, devices, assigned, commands);
        state.LastStatus = text;
        return text;
    }

    /// <summary>Bring the remembered phase in line with the real switch state after an external change.</summary>
    private static void Reconcile(PlugState state, bool isOn, DateTimeOffset now)
    {
        if (isOn && state.Phase != PlugPhase.On)
        {
            // Switched on by the user, by another automation, or already on at start-up: new session.
            state.Phase = PlugPhase.On;
            state.SessionStart = now;
            state.AssignedDeviceId = null;
            state.PowerLowSince = null;
        }
        else if (!isOn && state.Phase is PlugPhase.On or PlugPhase.Unknown)
        {
            // Switched off by someone else, or off at start-up: respect it for at least the cool-down.
            state.Phase = PlugPhase.OffIdle;
            state.OffSince = now;
            state.AssignedDeviceId = null;
        }
    }

    private string EvaluateSmartOn(
        PlugReading plug,
        PlugState state,
        Snapshot s,
        IReadOnlyDictionary<string, DeviceReading> devices,
        DeviceReading? assigned,
        List<PlugCommand> commands)
    {
        var settings = s.Settings;
        var drawing = plug.PowerW is { } w && w >= settings.IdleThresholdW;

        // The assigned device was unplugged: release it.
        if (assigned is { OnCharger: false })
        {
            state.AssignedDeviceId = null;
            assigned = null;
        }

        // Attribute a device that went on charger during this session.
        if (assigned is null && drawing)
        {
            assigned = FindNewDevice(plug.Id, state, s, devices.Values);
            state.AssignedDeviceId = assigned?.Id;
        }

        if (assigned is { BatteryPct: { } pct } && pct >= EffectiveLimit(assigned, s))
        {
            Issue(plug, state, s, CommandKind.TurnOff, $"{assigned.Name} al {pct:0}% (limite {EffectiveLimit(assigned, s):0}%)", commands);
            state.Phase = PlugPhase.OffFull;
            state.OffSince = s.Now;
            state.Why = FullWhy(assigned, state, s);
            return StatusText.Full(assigned.Name);
        }

        state.PowerLowSince = drawing ? null : state.PowerLowSince ?? s.Now;

        // A known device below its limit is still charging, even if it draws little (trickle, thermal pause).
        var deviceStillCharging = assigned is { OnCharger: true };
        if (!deviceStillCharging
            && state.PowerLowSince is { } lowSince
            && s.Now - lowSince >= settings.IdleDuration)
        {
            Issue(plug, state, s, CommandKind.TurnOff, $"en reposo {(s.Now - lowSince).TotalMinutes:0} min", commands);
            state.Phase = PlugPhase.OffIdle;
            state.OffSince = s.Now;
            state.AssignedDeviceId = null;
            state.Why = IdleWhy(state, s);
            return StatusText.Suspended;
        }

        if (assigned is not null)
        {
            state.Why = $"Cargando {assigned.Name} hasta {EffectiveLimit(assigned, s):0}%";
            return StatusText.Charging(assigned.Name);
        }

        if (drawing)
        {
            state.Why = "Encendido y consumiendo; dispositivo no identificado, se deja cargar";
            return StatusText.External;
        }

        state.Why = state.PowerLowSince is { } since
            ? $"Encendido sin consumo desde las {since:HH:mm}; se apaga a las {since + settings.IdleDuration:HH:mm} si sigue asi"
            : "Encendido, esperando un dispositivo";
        return StatusText.Waiting;
    }

    private string EvaluateSmartOff(
        PlugReading plug,
        PlugState state,
        Snapshot s,
        IReadOnlyDictionary<string, DeviceReading> devices,
        DeviceReading? assigned,
        List<PlugCommand> commands)
    {
        var settings = s.Settings;
        var offFor = s.Now - (state.OffSince ?? s.Now);
        var cooledDown = offFor >= settings.Cooldown;

        if (state.Phase == PlugPhase.OffFull)
        {
            // Device gone from config, or now charging somewhere else: nothing to wait for on this plug.
            if (assigned is null || assigned.OnCharger == true)
            {
                state.Phase = PlugPhase.OffIdle;
                state.AssignedDeviceId = null;
                state.Why = IdleWhy(state, s);
                return StatusText.Suspended;
            }

            if (cooledDown && assigned.BatteryPct is { } pct)
            {
                string? reason = null;
                if (pct <= assigned.Limit - settings.HysteresisPct)
                {
                    reason = $"{assigned.Name} bajo al {pct:0}% (rearme a {assigned.Limit - settings.HysteresisPct:0}%)";
                }
                else if (s.LeavingHome && assigned.ChargeFullWhenLeaving && pct < 100)
                {
                    reason = $"salir de casa: {assigned.Name} al {pct:0}%, cargar al 100%";
                }

                if (reason is not null)
                {
                    Issue(plug, state, s, CommandKind.TurnOn, reason, commands);
                    StartSession(state, s.Now, keepDevice: true);
                    state.Why = $"Encendido para cargar {assigned.Name}: {reason}";
                    return StatusText.Charging(assigned.Name);
                }
            }

            state.Why = FullWhy(assigned, state, s);
            return StatusText.Full(assigned.Name);
        }

        // OffIdle: probe periodically, or straight after the cool-down when leaving home and a device wants 100 %.
        if (cooledDown)
        {
            var wantsFull = s.LeavingHome && devices.Values.Any(d =>
                d.ChargeFullWhenLeaving
                && d.OnCharger != true
                && d.BatteryPct is < 100
                && !IsAssignedElsewhere(d.Id, plug.Id));

            string? reason = offFor >= settings.ProbeInterval ? $"sondeo tras {offFor.TotalMinutes:0} min apagado"
                : wantsFull ? "salir de casa: buscar dispositivo a cargar al 100%"
                : null;

            if (reason is not null)
            {
                Issue(plug, state, s, CommandKind.TurnOn, reason, commands);
                StartSession(state, s.Now, keepDevice: false);
                state.Why = $"Encendido: {reason}";
                return StatusText.Waiting;
            }
        }

        state.Why = IdleWhy(state, s);
        return StatusText.Suspended;
    }

    private static string FullWhy(DeviceReading device, PlugState state, Snapshot s)
    {
        var rearmAt = device.Limit - s.Settings.HysteresisPct;
        var cooldownUntil = (state.OffSince ?? s.Now) + s.Settings.Cooldown;
        var leaving = s.LeavingHome && device.ChargeFullWhenLeaving ? "; o ya, por salir de casa (100%)" : "";
        return $"Completo ({device.Name}); se vuelve a encender cuando baje a {rearmAt:0}%{leaving}, no antes de las {cooldownUntil:HH:mm}";
    }

    private static string IdleWhy(PlugState state, Snapshot s)
    {
        var off = state.OffSince ?? s.Now;
        var probeAt = off + (s.Settings.ProbeInterval > s.Settings.Cooldown ? s.Settings.ProbeInterval : s.Settings.Cooldown);
        return $"Apagado por reposo desde las {off:HH:mm}; se enciende para comprobar a las {probeAt:HH:mm}";
    }

    private DeviceReading? FindNewDevice(string plugId, PlugState state, Snapshot s, IEnumerable<DeviceReading> devices)
    {
        var earliest = (state.SessionStart ?? s.Now) - s.Settings.AssignmentWindow;
        return devices
            .Where(d => d.OnCharger == true
                        && d.OnChargerSince is { } since && since >= earliest
                        && !IsAssignedElsewhere(d.Id, plugId))
            .OrderBy(d => d.OnChargerSince)
            .FirstOrDefault();
    }

    private bool IsAssignedElsewhere(string deviceId, string plugId) =>
        _plugs.Any(kv => kv.Key != plugId && kv.Value.AssignedDeviceId == deviceId);

    private static double EffectiveLimit(DeviceReading d, Snapshot s) =>
        s.LeavingHome && d.ChargeFullWhenLeaving ? 100 : d.Limit;

    private static void StartSession(PlugState state, DateTimeOffset now, bool keepDevice)
    {
        state.Phase = PlugPhase.On;
        state.SessionStart = now;
        state.PowerLowSince = null;
        if (!keepDevice)
        {
            state.AssignedDeviceId = null;
        }
    }

    private static void Issue(PlugReading plug, PlugState state, Snapshot s, CommandKind kind, string reason, List<PlugCommand> commands)
    {
        commands.Add(new PlugCommand(plug.Id, kind, reason));
        state.Pending = kind;
        state.PendingSince = s.Now;
    }

    private enum PlugPhase
    {
        Unknown,
        On,
        OffFull,
        OffIdle,
    }

    private sealed class PlugState
    {
        public PlugPhase Phase { get; set; }
        public string? AssignedDeviceId { get; set; }
        public DateTimeOffset? SessionStart { get; set; }
        public DateTimeOffset? PowerLowSince { get; set; }
        public DateTimeOffset? OffSince { get; set; }
        public CommandKind? Pending { get; set; }
        public DateTimeOffset? PendingSince { get; set; }
        public string? LastStatus { get; set; }

        /// <summary>Plain-language explanation of the current state, for traces.</summary>
        public string? Why { get; set; }

        /// <summary>
        /// True while a command we issued has not shown up in HA yet, so the stale state is not mistaken
        /// for a manual change. Clears once the switch matches, or after the command timeout.
        /// </summary>
        public bool IsAwaitingCommand(PlugReading plug, Snapshot s)
        {
            if (Pending is not { } kind)
            {
                return false;
            }

            var applied = plug.IsOn == (kind == CommandKind.TurnOn);
            var expired = s.Now - (PendingSince ?? s.Now) >= s.Settings.CommandTimeout;
            if (applied || expired)
            {
                Pending = null;
                PendingSince = null;
                return false;
            }

            return true;
        }

        public void Clear()
        {
            Phase = PlugPhase.Unknown;
            AssignedDeviceId = null;
            SessionStart = null;
            PowerLowSince = null;
            OffSince = null;
            Pending = null;
            PendingSince = null;
            LastStatus = null;
            Why = null;
        }
    }
}
