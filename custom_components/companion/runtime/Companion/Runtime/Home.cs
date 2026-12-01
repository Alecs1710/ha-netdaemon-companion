#nullable enable
using System.Globalization;
using System.Reactive.Linq;
using System.Text.Json;
using NetDaemon.Client;
using NetDaemon.Client.HomeAssistant.Model;
using NetDaemon.HassModel;
using NetDaemon.HassModel.Entities;

namespace Companion.Runtime;

/// <summary>A change of an entity's state (attribute-only changes have equal Old and New).</summary>
public sealed record StateChangeInfo(string EntityId, string? Old, string? New, JsonElement? OldAttributes = null, JsonElement? NewAttributes = null)
{
    /// <summary>An attribute's value before and after, as text (numbers in invariant culture).</summary>
    public (string? Old, string? New) Attribute(string name) => (HaHome.AttributeText(OldAttributes, name), HaHome.AttributeText(NewAttributes, name));
}

/// <summary>A Home Assistant event: its type and data.</summary>
public sealed record HaEventInfo(string Type, JsonElement? Data);

/// <summary>
/// The parts of Home Assistant an automation needs. Wrapping them keeps automations testable without a
/// live Home Assistant.
/// </summary>
public interface IHome
{
    /// <summary>Current state of an entity, or null when it does not exist.</summary>
    string? State(string entityId);

    /// <summary>Every state change in Home Assistant.</summary>
    IObservable<StateChangeInfo> StateChanges { get; }

    /// <summary>Every entity with its area, device, floor and labels (for areas, labels and pools).</summary>
    IReadOnlyList<EntityInfo> AllEntities();

    /// <summary>An attribute of an entity as text, or null.</summary>
    string? Attribute(string entityId, string name);

    /// <summary>Every Home Assistant event.</summary>
    IObservable<HaEventInfo> Events { get; }

    /// <summary>Commands from the Companion panel (Stop, Run now).</summary>
    IObservable<CompanionCommand> Commands { get; }

    /// <summary>Call a service on entity ids, e.g. ("light", "turn_on", ["light.porch"], { brightness_pct: 40 }).</summary>
    void CallService(string domain, string service, IReadOnlyList<string> entityIds, IReadOnlyDictionary<string, object?>? data);
}

/// <summary><see cref="IHome"/> backed by NetDaemon's connection to Home Assistant.</summary>
public sealed class HaHome : IHome
{
    private static readonly TimeSpan RegistryCacheTime = TimeSpan.FromSeconds(30);
    private readonly IHaContext _ha;
    // Shared by all automations, so the registry is read at most once per RegistryCacheTime.
    private static readonly Lock Gate = new();
    private static (DateTime At, IReadOnlyList<EntityInfo> Entities)? _cache;
    private readonly IHomeAssistantRunner? _runner;

    /// <param name="services">Used to reach Home Assistant's entity registry, which says which entities are
    /// settings or diagnostics (NetDaemon's own registration does not).</param>
    public HaHome(IHaContext ha, IServiceProvider? services = null)
    {
        _ha = ha;
        _runner = services?.GetService(typeof(IHomeAssistantRunner)) as IHomeAssistantRunner;
        StateChanges = ha.StateAllChanges().Select(c => new StateChangeInfo(c.Entity.EntityId, c.Old?.State, c.New?.State, c.Old?.AttributesJson, c.New?.AttributesJson));
        Events = ha.Events.Select(e => new HaEventInfo(e.EventType, e.DataElement));
        Commands = ha.Events.Filter<CommandEvent>("companion_command")
            .Select(e => new CompanionCommand(e.Data?.command, e.Data?.automation));
    }

    public IObservable<StateChangeInfo> StateChanges { get; }

    public IObservable<CompanionCommand> Commands { get; }

    public IObservable<HaEventInfo> Events { get; }

    public string? Attribute(string entityId, string name) => AttributeText(_ha.Entity(entityId).EntityState?.AttributesJson, name);

    internal static string? AttributeText(JsonElement? attributes, string name) =>
        attributes is { ValueKind: JsonValueKind.Object } a && a.TryGetProperty(name, out var v)
            ? v.ValueKind switch
            {
                JsonValueKind.String => v.GetString(),
                JsonValueKind.Number => v.GetDouble().ToString(CultureInfo.InvariantCulture),
                JsonValueKind.True => "true",
                JsonValueKind.False => "false",
                JsonValueKind.Null => null,
                _ => v.GetRawText(),
            }
            : null;

    // The event's data as Home Assistant sends it (snake_case keys).
    private sealed record CommandEvent(string? command, string? automation);

    public string? State(string entityId) => _ha.Entity(entityId).State;

    public IReadOnlyList<EntityInfo> AllEntities()
    {
        lock (Gate)
        {
            if (_cache is { } c && DateTime.UtcNow - c.At < RegistryCacheTime)
            {
                return c.Entities;
            }

            var auxiliary = AuxiliaryEntities();
            var list = _ha.GetAllEntities().Select(e =>
            {
                var reg = e.Registration;
                var area = reg?.Area ?? reg?.Device?.Area;
                var labels = (reg?.Labels ?? []).Select(l => l.Id)
                    .Concat(reg?.Device?.Labels?.Select(l => l.Id) ?? [])
                    .Where(id => !string.IsNullOrEmpty(id)).Select(id => id!).Distinct().ToList();
                return new EntityInfo(e.EntityId, area?.Id, reg?.Device?.Id, area?.Floor?.Id, labels, auxiliary.Contains(e.EntityId));
            }).ToList();
            _cache = (DateTime.UtcNow, list);
            return list;
        }
    }

    /// <summary>
    /// Entities that are settings (entity_category: config), diagnostics or hidden. Like Home Assistant, an
    /// area, device, floor or label does not include them; naming them as entities still does.
    /// </summary>
    private HashSet<string> AuxiliaryEntities()
    {
        var result = new HashSet<string>(StringComparer.Ordinal);
        var connection = _runner?.CurrentConnection;
        if (connection is null)
        {
            return result;
        }

        try
        {
            var task = connection.SendCommandAndReturnResponseRawAsync(new CommandMessage { Type = "config/entity_registry/list" }, CancellationToken.None);
            if (!Task.Run(async () => await task.ConfigureAwait(false)).Wait(TimeSpan.FromSeconds(10)) || task.Result is not { ValueKind: JsonValueKind.Array } list)
            {
                return result;
            }

            foreach (var e in list.EnumerateArray())
            {
                if (e.TryGetProperty("entity_id", out var id) && id.GetString() is { } entityId
                    && (IsSet(e, "entity_category") || IsSet(e, "hidden_by")))
                {
                    result.Add(entityId);
                }
            }
        }
        catch (Exception)
        {
            // Without the registry every entity counts; better than none.
        }

        return result;
    }

    private static bool IsSet(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined);

    public void CallService(string domain, string service, IReadOnlyList<string> entityIds, IReadOnlyDictionary<string, object?>? data) =>
        _ha.CallService(domain, service, entityIds.Count > 0 ? ServiceTarget.FromEntities(entityIds) : null, data);
}
