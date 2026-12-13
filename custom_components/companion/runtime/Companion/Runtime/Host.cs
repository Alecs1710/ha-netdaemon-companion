#nullable enable
using System.IO;
using System.Reactive.Concurrency;
using System.Reactive.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Companion.Tracing;
using Microsoft.Extensions.Logging;
using NetDaemon.AppModel;
using NetDaemon.HassModel;

namespace Companion.Runtime;

/// <summary>
/// The one NetDaemon app Companion runs. It reads model.json (written by Companion when you apply changes),
/// keeps an automation running for each entry, and reloads within seconds when the file changes, so only
/// changed C# needs a NetDaemon restart. It also follows the kill switches and the panel's Stop/Run buttons.
/// </summary>
[NetDaemonApp(Id = "companion")]
public sealed class CompanionHost : IDisposable
{
    public const string DefaultModelPath = "/config/companion/netdaemon/model.json";
    private static readonly TimeSpan Poll = TimeSpan.FromSeconds(2);

    private readonly IHome _home;
    private readonly IScheduler _scheduler;
    private readonly ILogger? _log;
    private readonly IHaContext? _ha;
    private readonly TraceHub _hub;
    private readonly string _path;
    private readonly Lock _gate = new();
    private readonly Dictionary<string, (string Hash, ModelAutomation Automation)> _automations = new(StringComparer.Ordinal);
    private readonly List<IDisposable> _subscriptions = [];
    private readonly AutomationTracer _tracer;
    private string? _killAll;
    private string _loadedHash = "";
    private readonly string? _statusPath;
    private string _lastStatus = "";
    private DateTime _seen;

    public CompanionHost(IHaContext ha, IScheduler scheduler, ILogger<CompanionHost> log, IServiceProvider services)
        : this(new HaHome(ha, services), scheduler, log, ha, DefaultModelPath, TraceHub.Default, poll: true, statusPath: "/config/companion/status.json")
    {
    }

    public CompanionHost(IHome home, IScheduler scheduler, ILogger? log, IHaContext? ha, string modelPath, TraceHub hub, bool poll = false, string? statusPath = null)
    {
        _statusPath = statusPath;
        _home = home;
        _scheduler = scheduler;
        _log = log;
        _ha = ha;
        _hub = hub;
        _path = modelPath;
        _tracer = hub.For("Companion", log);
        Pools.Use(home);
        _subscriptions.Add(home.StateChanges.Subscribe(OnStateChange));
        _subscriptions.Add(home.Commands.Subscribe(OnCommand));
        Reload();
        if (poll)
        {
            _subscriptions.Add(scheduler.SchedulePeriodic(Poll, () =>
            {
                Reload();
                WriteStatus();
            }));
        }
    }

    /// <summary>The automations running now, by id.</summary>
    public IReadOnlyDictionary<string, ModelAutomation> Automations
    {
        get
        {
            lock (_gate)
            {
                return _automations.ToDictionary(kv => kv.Key, kv => kv.Value.Automation);
            }
        }
    }

    /// <summary>Read model.json again if it changed (called every few seconds).</summary>
    public void Reload()
    {
        try
        {
            var info = new FileInfo(_path);
            if (!info.Exists)
            {
                return;
            }

            if (info.LastWriteTimeUtc == _seen)
            {
                return;
            }

            var text = File.ReadAllText(_path, Encoding.UTF8);
            _seen = info.LastWriteTimeUtc;
            var hash = Hash(text);
            if (hash == _loadedHash)
            {
                return;
            }

            using var doc = JsonDocument.Parse(text);
            Apply(doc.RootElement);
            _loadedHash = hash;
        }
        catch (Exception e)
        {
            _log?.LogError(e, "Companion could not load {Path}", _path);
            _tracer.Run("loading your automations").Error(null, $"Could not load {_path}: {e.Message}");
        }
    }

    /// <summary>Bring the running automations in line with a model: unchanged ones keep running.</summary>
    public void Apply(JsonElement model)
    {
        var pools = Model.Items(model, "pools").Select(p => (
            Model.Str(p, "id") ?? "",
            new PoolDefinition(Model.Str(p, "name") ?? "", Model.Items(p, "include").Select(Model.Target).ToList(), Model.Items(p, "exclude").Select(Model.Target).ToList()) { Slots = Model.Slots(p) }));
        Pools.Define(pools);
        _killAll = Model.Str(model, "kill_all");

        var wanted = new Dictionary<string, (string Hash, JsonElement Def)>(StringComparer.Ordinal);
        foreach (var a in Model.Items(model, "automations"))
        {
            if (Model.Str(a, "id") is { } id)
            {
                wanted[id] = (Hash(a.GetRawText()), a);
            }
        }

        int added = 0, changed = 0, removed = 0, kept = 0;
        lock (_gate)
        {
            foreach (var id in _automations.Keys.Where(id => !wanted.ContainsKey(id)).ToList())
            {
                _automations[id].Automation.Dispose();
                _automations.Remove(id);
                removed++;
            }

            foreach (var (id, (hash, def)) in wanted)
            {
                if (_automations.TryGetValue(id, out var existing))
                {
                    if (existing.Hash == hash)
                    {
                        kept++;
                        continue;
                    }

                    existing.Automation.Dispose();
                    changed++;
                }
                else
                {
                    added++;
                }

                var automation = new ModelAutomation(def, _home, _scheduler, _log, _ha, _hub);
                _automations[id] = (hash, automation);
                var (paused, why) = PausedBySwitch(automation);
                if (paused)
                {
                    automation.SetPaused(true, why);
                }
            }
        }

        _tracer.Run("loading your automations").Note(null,
            $"Loaded: {added} new, {changed} changed, {removed} removed, {kept} unchanged; {Pools.Definitions.Count} pools.");
    }

    /// <summary>What every automation is doing now, as JSON (for the panel's live view).</summary>
    public string Status()
    {
        lock (_gate)
        {
            var automations = _automations.Values.Select(v => v.Automation).OrderBy(a => a.Id, StringComparer.Ordinal)
                .Select(a => new { id = a.Id, name = a.Name, paused = a.Paused, activity = a.Activity });
            return JsonSerializer.Serialize(new { automations });
        }
    }

    private void WriteStatus()
    {
        if (_statusPath is null)
        {
            return;
        }

        try
        {
            var status = Status();
            if (status == _lastStatus)
            {
                return;
            }

            var json = status.Insert(1, $"\"time\":\"{DateTimeOffset.UtcNow:o}\",");
            File.WriteAllText(_statusPath + ".tmp", json, new UTF8Encoding(false));
            File.Move(_statusPath + ".tmp", _statusPath, overwrite: true);
            _lastStatus = status;
        }
        catch (Exception e)
        {
            _log?.LogDebug(e, "Could not write {Path}", _statusPath);
        }
    }

    private (bool Paused, string Reason) PausedBySwitch(ModelAutomation a)
    {
        if (_killAll is { } all && _home.State(all) == "off")
        {
            return (true, $"{all} is off");
        }

        return a.Switch is { } s && _home.State(s) == "off" ? (true, $"{s} is off") : (false, "");
    }

    private void OnStateChange(StateChangeInfo c)
    {
        if (c.Old == c.New)
        {
            return;
        }

        List<ModelAutomation> affected;
        lock (_gate)
        {
            affected = _automations.Values.Select(v => v.Automation)
                .Where(a => c.EntityId == _killAll || c.EntityId == a.Switch).ToList();
        }

        foreach (var a in affected)
        {
            var (paused, why) = PausedBySwitch(a);
            a.SetPaused(paused, paused ? why : $"{c.EntityId} is {c.New}");
        }
    }

    private void OnCommand(CompanionCommand command)
    {
        ModelAutomation? a;
        lock (_gate)
        {
            a = command.Automation is { } id && _automations.TryGetValue(id, out var x) ? x.Automation : null;
        }

        if (a is null)
        {
            return;
        }

        switch (command.Command)
        {
            case "stop":
                a.Stop("Stop button");
                break;
            case "run":
                a.RunNow("Run button");
                break;
        }
    }

    public void Dispose()
    {
        lock (_gate)
        {
            foreach (var s in _subscriptions)
            {
                s.Dispose();
            }

            foreach (var (_, a) in _automations.Values)
            {
                a.Dispose();
            }

            _automations.Clear();
        }
    }

    private static string Hash(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text)));
}

/// <summary>A command from the Companion panel (sent as the Home Assistant event "companion_command").</summary>
public sealed record CompanionCommand(string? Command, string? Automation);
