#nullable enable
using System.Reactive.Concurrency;
using System.Reactive.Linq;
using Charging.Core;
using Microsoft.Extensions.Logging;
using NetDaemon.AppModel;
using NetDaemon.HassModel;
using NetDaemon.HassModel.Entities;

namespace Charging;

/// <summary>
/// Smart-charging app. Reads plugs, devices and helpers from Home Assistant, runs them through the
/// pure <see cref="ChargingEngine"/>, and switches the plugs / writes status texts.
/// </summary>
[NetDaemonApp]
public sealed class ChargingApp : IDisposable
{
    private static readonly TimeSpan DryRunLogRepeat = TimeSpan.FromMinutes(30);

    private readonly IHaContext _ha;
    private readonly ILogger<ChargingApp> _log;
    private readonly ChargingConfig _config;
    private readonly ChargingEngine _engine = new();
    private readonly Lock _gate = new();
    private readonly Dictionary<string, DateTimeOffset> _onChargerSince = new(StringComparer.Ordinal);
    private readonly Dictionary<string, (string Text, DateTimeOffset At)> _dryRunLogged = new(StringComparer.Ordinal);
    private readonly List<IDisposable> _subscriptions = [];
    private bool _wasEnabled;
    private bool _warnedMissingSwitch;
    private bool? _lastDryRun;

    public ChargingApp(IHaContext ha, IScheduler scheduler, IAppConfig<ChargingConfig> config, ILogger<ChargingApp> log)
    {
        _ha = ha;
        _log = log;
        _config = config.Value;

        var problems = Validate(_config).ToList();
        foreach (var p in problems)
        {
            _log.LogError("Charging config: {Problem}", p);
        }

        if (problems.Count > 0)
        {
            _log.LogError("Charging app is idle until ChargingConfig.yaml is fixed");
            return;
        }

        _log.LogInformation(
            "Charging app started: {Plugs} plugs, {Devices} devices, {Mode}",
            _config.Plugs.Count,
            _config.Devices.Count,
            IsDryRun() ? "DRY-RUN (nothing will be switched)" : "LIVE");

        var watched = WatchedEntities().ToHashSet(StringComparer.Ordinal);
        _subscriptions.Add(_ha.StateAllChanges()
            .Where(c => watched.Contains(c.Entity.EntityId))
            .Subscribe(OnStateChange));

        var every = TimeSpan.FromSeconds(Math.Max(5, _config.EvaluateEverySeconds));
        _subscriptions.Add(Observable.Interval(every, scheduler).Subscribe(_ => Evaluate("timer")));

        Evaluate("startup");
    }

    public void Dispose()
    {
        foreach (var s in _subscriptions)
        {
            s.Dispose();
        }
    }

    private void OnStateChange(StateChange change)
    {
        foreach (var d in _config.Devices.Where(d => d.ChargingEntity == change.Entity.EntityId))
        {
            var was = Readings.OnCharger(change.Old?.State, d.EffectiveChargingStates) == true;
            var now = Readings.OnCharger(change.New?.State, d.EffectiveChargingStates) == true;
            lock (_gate)
            {
                if (now && !was)
                {
                    _onChargerSince[d.Id] = DateTimeOffset.UtcNow;
                }
                else if (!now)
                {
                    _onChargerSince.Remove(d.Id);
                }
            }
        }

        Evaluate(change.Entity.EntityId);
    }

    private void Evaluate(string trigger)
    {
        try
        {
            lock (_gate)
            {
                EvaluateLocked(trigger);
            }
        }
        catch (Exception e)
        {
            // Never let one bad evaluation tear down the subscriptions.
            _log.LogError(e, "Charging evaluation failed (trigger {Trigger})", trigger);
        }
    }

    private void EvaluateLocked(string trigger)
    {
        if (!IsEnabled())
        {
            if (_wasEnabled)
            {
                _log.LogInformation("Charging engine disabled by {Entity}; plugs are left as they are", _config.EnabledEntity);
                _engine.Reset();
            }

            _wasEnabled = false;
            return;
        }

        if (!_wasEnabled)
        {
            _log.LogInformation("Charging engine enabled");
            _wasEnabled = true;
        }

        var snapshot = BuildSnapshot();
        var result = _engine.Evaluate(snapshot);

        foreach (var cmd in result.Commands)
        {
            Execute(cmd, trigger);
        }

        foreach (var (plugId, text) in result.Status)
        {
            WriteStatus(_config.Plugs.First(p => p.Id == plugId), text);
        }
    }

    private bool IsEnabled()
    {
        if (string.IsNullOrWhiteSpace(_config.EnabledEntity))
        {
            return true;
        }

        var state = _ha.Entity(_config.EnabledEntity).State;
        if (state is null && !_warnedMissingSwitch)
        {
            _log.LogWarning("Kill switch {Entity} does not exist; the engine stays off until it is created and turned on", _config.EnabledEntity);
            _warnedMissingSwitch = true;
        }

        return state == "on";
    }

    private Snapshot BuildSnapshot()
    {
        var now = DateTimeOffset.UtcNow;
        var s = _config.Settings;
        var defaults = new ChargingSettings();
        var settings = defaults with
        {
            IdleThresholdW = Number(s.IdleThresholdEntity) ?? defaults.IdleThresholdW,
            IdleDuration = Minutes(s.IdleMinutesEntity) ?? defaults.IdleDuration,
            HysteresisPct = Number(s.HysteresisEntity) ?? defaults.HysteresisPct,
            Cooldown = Minutes(s.CooldownMinutesEntity) ?? defaults.Cooldown,
            ProbeInterval = TimeSpan.FromMinutes(Math.Max(5, s.ProbeIntervalMinutes)),
        };

        var plugs = _config.Plugs.Select(p => new PlugReading(
            p.Id,
            p.Mode is null ? PlugMode.SmartCharge : Readings.Mode(_ha.Entity(p.Mode).State),
            Readings.Switch(_ha.Entity(p.Switch).State),
            Number(p.Power))).ToList();

        var devices = _config.Devices.Select(d =>
        {
            var charging = _ha.Entity(d.ChargingEntity);
            var onCharger = Readings.OnCharger(charging.State, d.EffectiveChargingStates);
            DateTimeOffset? since = null;
            if (onCharger == true)
            {
                since = _onChargerSince.TryGetValue(d.Id, out var t)
                    ? t
                    : charging.EntityState?.LastChanged is { } lc ? new DateTimeOffset(lc.ToUniversalTime(), TimeSpan.Zero) : now;
                _onChargerSince.TryAdd(d.Id, since.Value);
            }

            return new DeviceReading(
                d.Id,
                d.Name ?? d.Id,
                Number(d.Battery),
                onCharger,
                since,
                Number(d.LimitEntity) ?? d.DefaultLimit,
                d.LeavingFullEntity is not null && _ha.Entity(d.LeavingFullEntity).State == "on");
        }).ToList();

        var leaving = _config.LeavingHomeEntity is not null && _ha.Entity(_config.LeavingHomeEntity).State == "on";
        return new Snapshot(now, leaving, settings, plugs, devices);
    }

    private void Execute(PlugCommand cmd, string trigger)
    {
        var plug = _config.Plugs.First(p => p.Id == cmd.PlugId);
        var service = cmd.Kind == CommandKind.TurnOn ? "turn_on" : "turn_off";

        if (IsDryRun())
        {
            var text = $"{service}: {cmd.Reason}";
            var key = $"cmd:{plug.Id}";
            if (ShouldLogDryRun(key, text))
            {
                _log.LogInformation("[DRY-RUN] {Plug} ({Switch}) would {Text} (trigger {Trigger})", plug.Id, plug.Switch, text, trigger);
            }

            return;
        }

        _log.LogInformation("{Plug} ({Switch}) {Service}: {Reason} (trigger {Trigger})", plug.Id, plug.Switch, service, cmd.Reason, trigger);
        _ha.CallService("switch", service, ServiceTarget.FromEntity(plug.Switch));
    }

    private void WriteStatus(PlugConfig plug, string text)
    {
        if (plug.Status is null)
        {
            return;
        }

        var entity = _ha.Entity(plug.Status);
        if (entity.EntityState?.Attributes is IDictionary<string, object> attrs
            && attrs.TryGetValue("max", out var maxObj)
            && int.TryParse(maxObj?.ToString(), out var max)
            && text.Length > max)
        {
            text = text[..max];
        }

        if (entity.State == text)
        {
            return;
        }

        if (IsDryRun())
        {
            if (ShouldLogDryRun($"status:{plug.Id}", text))
            {
                _log.LogInformation("[DRY-RUN] {Plug} status would be \"{Text}\" (now \"{Current}\")", plug.Id, text, entity.State);
            }

            return;
        }

        _ha.CallService("input_text", "set_value", ServiceTarget.FromEntity(plug.Status), new { value = text });
    }

    /// <summary>
    /// Dry run when forced in the YAML, or while the dry-run helper is anything but "off"
    /// (a missing helper therefore means dry run).
    /// </summary>
    private bool IsDryRun()
    {
        var dry = _config.DryRun
            || (!string.IsNullOrWhiteSpace(_config.DryRunEntity) && _ha.Entity(_config.DryRunEntity).State != "off");
        if (dry != _lastDryRun)
        {
            _log.LogInformation("Charging engine is now {Mode}", dry ? "DRY-RUN (nothing will be switched)" : "LIVE");
            _lastDryRun = dry;
        }

        return dry;
    }

    private bool ShouldLogDryRun(string key, string text)
    {
        var now = DateTimeOffset.UtcNow;
        if (_dryRunLogged.TryGetValue(key, out var last) && last.Text == text && now - last.At < DryRunLogRepeat)
        {
            return false;
        }

        _dryRunLogged[key] = (text, now);
        return true;
    }

    private double? Number(string? entityId) =>
        string.IsNullOrWhiteSpace(entityId) ? null : Readings.Number(_ha.Entity(entityId).State);

    private TimeSpan? Minutes(string? entityId) => Number(entityId) is { } m ? TimeSpan.FromMinutes(m) : null;

    private IEnumerable<string> WatchedEntities()
    {
        IEnumerable<string?> ids =
        [
            _config.EnabledEntity,
            _config.DryRunEntity,
            _config.LeavingHomeEntity,
            .. _config.Plugs.SelectMany(p => new[] { p.Switch, p.Power, p.Mode }),
            .. _config.Devices.SelectMany(d => new[] { d.Battery, d.ChargingEntity, d.LimitEntity, d.LeavingFullEntity }),
        ];
        return ids.Where(id => !string.IsNullOrWhiteSpace(id)).Select(id => id!);
    }

    private static IEnumerable<string> Validate(ChargingConfig c)
    {
        if (c.Plugs.Count == 0)
        {
            yield return "no plugs configured";
        }

        foreach (var dup in c.Plugs.GroupBy(p => p.Id).Where(g => g.Count() > 1))
        {
            yield return $"duplicate plug id '{dup.Key}'";
        }

        foreach (var dup in c.Devices.GroupBy(d => d.Id).Where(g => g.Count() > 1))
        {
            yield return $"duplicate device id '{dup.Key}'";
        }

        foreach (var p in c.Plugs.Where(p => string.IsNullOrWhiteSpace(p.Id) || !p.Switch.StartsWith("switch.", StringComparison.Ordinal)))
        {
            yield return $"plug '{p.Id}' needs an id and a switch.* entity";
        }

        foreach (var d in c.Devices.Where(d => string.IsNullOrWhiteSpace(d.Id) || string.IsNullOrWhiteSpace(d.Battery) || string.IsNullOrWhiteSpace(d.ChargingEntity)))
        {
            yield return $"device '{d.Id}' needs an id, a battery entity and a charging entity";
        }
    }
}
