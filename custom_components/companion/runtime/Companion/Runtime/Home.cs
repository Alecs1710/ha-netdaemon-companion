#nullable enable
using System.Reactive.Linq;
using NetDaemon.HassModel;
using NetDaemon.HassModel.Entities;

namespace Companion.Runtime;

/// <summary>A change of an entity's state (attribute-only changes have equal Old and New).</summary>
public sealed record StateChangeInfo(string EntityId, string? Old, string? New);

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

    /// <summary>Call a service on entity ids, e.g. ("light", "turn_on", ["light.porch"], { brightness_pct: 40 }).</summary>
    void CallService(string domain, string service, IReadOnlyList<string> entityIds, IReadOnlyDictionary<string, object?>? data);
}

/// <summary><see cref="IHome"/> backed by NetDaemon's connection to Home Assistant.</summary>
public sealed class HaHome : IHome
{
    private static readonly TimeSpan RegistryCacheTime = TimeSpan.FromSeconds(30);
    private readonly IHaContext _ha;
    private readonly Lock _gate = new();
    private (DateTime At, IReadOnlyList<EntityInfo> Entities)? _cache;

    public HaHome(IHaContext ha)
    {
        _ha = ha;
        StateChanges = ha.StateAllChanges().Select(c => new StateChangeInfo(c.Entity.EntityId, c.Old?.State, c.New?.State));
    }

    public IObservable<StateChangeInfo> StateChanges { get; }

    public string? State(string entityId) => _ha.Entity(entityId).State;

    public IReadOnlyList<EntityInfo> AllEntities()
    {
        lock (_gate)
        {
            if (_cache is { } c && DateTime.UtcNow - c.At < RegistryCacheTime)
            {
                return c.Entities;
            }

            var list = _ha.GetAllEntities().Select(e =>
            {
                var reg = e.Registration;
                var area = reg?.Area ?? reg?.Device?.Area;
                var labels = (reg?.Labels ?? []).Select(l => l.Id)
                    .Concat(reg?.Device?.Labels?.Select(l => l.Id) ?? [])
                    .Where(id => !string.IsNullOrEmpty(id)).Select(id => id!).Distinct().ToList();
                return new EntityInfo(e.EntityId, area?.Id, reg?.Device?.Id, area?.Floor?.Id, labels);
            }).ToList();
            _cache = (DateTime.UtcNow, list);
            return list;
        }
    }

    public void CallService(string domain, string service, IReadOnlyList<string> entityIds, IReadOnlyDictionary<string, object?>? data) =>
        _ha.CallService(domain, service, entityIds.Count > 0 ? ServiceTarget.FromEntities(entityIds) : null, data);
}
