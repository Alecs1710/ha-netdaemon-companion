#nullable enable
namespace Companion.Runtime;

/// <summary>
/// What a trigger, condition or action applies to: entities, areas, devices, floors, labels and pools,
/// like Home Assistant's target picker, optionally narrowed to some domains (e.g. only "light").
/// Resolved live, so a light added to an area is included without regenerating anything.
/// </summary>
public sealed record Target(
    IReadOnlyList<string> Entities,
    IReadOnlyList<string> Areas,
    IReadOnlyList<string> Devices,
    IReadOnlyList<string> Floors,
    IReadOnlyList<string> Labels,
    IReadOnlyList<string> Pools,
    IReadOnlyList<string> Domains)
{
    public static readonly Target Empty = new([], [], [], [], [], [], []);

    public static Target Of(
        string[]? entities = null, string[]? areas = null, string[]? devices = null, string[]? floors = null,
        string[]? labels = null, string[]? pools = null, string[]? domains = null) =>
        new(entities ?? [], areas ?? [], devices ?? [], floors ?? [], labels ?? [], pools ?? [], domains ?? []);

    public static Target Entity(string entityId) => Of(entities: [entityId]);

    /// <summary>What is taken out again (Home Assistant's "Exclude target").</summary>
    public Target? Except { get; init; }

    public bool IsEmpty => Entities.Count + Areas.Count + Devices.Count + Floors.Count + Labels.Count + Pools.Count == 0;

    /// <summary>Short text for traces and the map, e.g. "light.porch, area:salon, pool:downstairs".</summary>
    public IEnumerable<string> Describe() =>
        Entities
            .Concat(Areas.Select(a => "area:" + a))
            .Concat(Devices.Select(d => "device:" + d))
            .Concat(Floors.Select(f => "floor:" + f))
            .Concat(Labels.Select(l => "label:" + l))
            .Concat(Pools.Select(p => "pool:" + p))
            .Concat(Domains.Count > 0 ? ["only " + string.Join("/", Domains)] : [])
            .Concat(Except is { IsEmpty: false } ex ? ["except " + string.Join(" ", ex.Describe())] : []);

    public override string ToString() => string.Join(", ", Describe());
}

/// <summary>
/// An entity with where it belongs, for resolving targets. <paramref name="Auxiliary"/>: a settings or
/// diagnostic entity, or a hidden one; areas, devices, floors and labels leave these out, as in Home Assistant.
/// </summary>
public sealed record EntityInfo(string Id, string? Area, string? Device, string? Floor, IReadOnlyList<string> Labels, bool Auxiliary = false)
{
    public string Domain => Id[..Math.Max(0, Id.IndexOf('.', StringComparison.Ordinal))];
}

/// <summary>
/// A pool: everything its <see cref="Include"/> targets cover, minus everything its <see cref="Exclude"/>
/// targets cover. Each target can have its own domains and can name other pools.
/// </summary>
public sealed record PoolDefinition(string Name, IReadOnlyList<Target> Include, IReadOnlyList<Target> Exclude)
{
    public PoolDefinition(string name, Target include) : this(name, [include], []) { }

    /// <summary>For a pool made from a blueprint: slot name to entity id (or "pool:id").</summary>
    public IReadOnlyDictionary<string, string> Slots { get; init; } = new Dictionary<string, string>();
}

/// <summary>
/// Your pools: named, reusable sets of entities built from entities, areas, devices, floors, labels and other
/// pools. Companion generates their definitions into <c>Pools.cs</c> next to your automations.
/// </summary>
public static partial class Pools
{
    private static readonly Lock Gate = new();
    private static Dictionary<string, PoolDefinition>? _definitions;
    private static IHome? _home;

    /// <summary>All defined pools by id.</summary>
    public static IReadOnlyDictionary<string, PoolDefinition> Definitions
    {
        get
        {
            lock (Gate)
            {
                if (_definitions is null)
                {
                    _definitions = new Dictionary<string, PoolDefinition>(StringComparer.Ordinal);
                    Load(_definitions);
                }

                return _definitions;
            }
        }
    }

    /// <summary>Entity ids in a pool right now, for C# blocks: <c>Pools.Entities("downstairs_lights")</c>.</summary>
    public static IReadOnlyList<string> Entities(string poolId)
    {
        var home = _home ?? throw new InvalidOperationException("Pools are available once an automation has started.");
        return TargetResolver.Resolve(Target.Of(pools: [poolId]), home);
    }

    /// <summary>A slot of any pool made from a blueprint, for C# blocks: <c>Pools.Slot("desk_plug", "power")</c>; null if unset.</summary>
    public static string? Slot(string poolId, string name) =>
        Definitions.TryGetValue(poolId, out var pool) && pool.Slots.TryGetValue(name, out var v) ? v : null;

    internal static void Use(IHome home) => _home ??= home;

    /// <summary>For tests: replace the definitions.</summary>
    public static void Define(IEnumerable<(string Id, PoolDefinition Pool)> pools)
    {
        lock (Gate)
        {
            _definitions = pools.ToDictionary(p => p.Id, p => p.Pool, StringComparer.Ordinal);
        }
    }

    /// <summary>For tests: replace the definitions with single-target pools.</summary>
    public static void Define(IEnumerable<(string Id, string Name, Target Target)> pools) =>
        Define(pools.Select(p => (p.Id, new PoolDefinition(p.Name, p.Target))));

    /// <summary>Implemented by the generated Pools.cs; without pools it does nothing.</summary>
    static partial void Load(Dictionary<string, PoolDefinition> pools);
}

/// <summary>Turns a target into the entity ids it covers right now.</summary>
public static class TargetResolver
{
    public static IReadOnlyList<string> Resolve(Target target, IHome home)
    {
        var all = home.AllEntities();
        var result = new SortedSet<string>(StringComparer.Ordinal);
        Collect(target, all, result, new HashSet<string>(StringComparer.Ordinal));
        return result.ToList();
    }

    /// <param name="path">The pools being resolved around this target, so a pool that (through others)
    /// contains itself stops there instead of looping.</param>
    private static void Collect(Target target, IReadOnlyList<EntityInfo> all, SortedSet<string> into, HashSet<string> path)
    {
        var found = new SortedSet<string>(target.Entities, StringComparer.Ordinal);
        foreach (var e in all)
        {
            if (!e.Auxiliary && ((e.Area is { } a && target.Areas.Contains(a))
                || (e.Device is { } d && target.Devices.Contains(d))
                || (e.Floor is { } f && target.Floors.Contains(f))
                || e.Labels.Any(target.Labels.Contains)))
            {
                found.Add(e.Id);
            }
        }

        foreach (var poolId in target.Pools)
        {
            if (Pools.Definitions.TryGetValue(poolId, out var pool) && path.Add(poolId))
            {
                var included = new SortedSet<string>(StringComparer.Ordinal);
                foreach (var t in pool.Include)
                {
                    Collect(t, all, included, path);
                }

                var excluded = new SortedSet<string>(StringComparer.Ordinal);
                foreach (var t in pool.Exclude)
                {
                    Collect(t, all, excluded, path);
                }

                included.ExceptWith(excluded);
                found.UnionWith(included);
                path.Remove(poolId);
            }
        }

        if (target.Except is { IsEmpty: false } except)
        {
            var left = new SortedSet<string>(StringComparer.Ordinal);
            Collect(except, all, left, path);
            found.ExceptWith(left);
        }

        foreach (var id in found)
        {
            if (target.Domains.Count == 0 || target.Domains.Contains(DomainOf(id)))
            {
                into.Add(id);
            }
        }
    }

    internal static string DomainOf(string entityId) => entityId[..Math.Max(0, entityId.IndexOf('.', StringComparison.Ordinal))];
}
