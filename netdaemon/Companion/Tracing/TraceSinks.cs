#nullable enable
using System.Globalization;
using System.IO;

namespace Companion.Tracing;

/// <summary>Where trace records and the map go.</summary>
public interface ITraceSink
{
    void Write(TraceRecord record);

    void WriteManifest(IReadOnlyList<AutomationInfo> automations, IReadOnlyList<Conflict> conflicts);
}

/// <summary>Discards everything (used when there is no /config folder, e.g. on a dev machine).</summary>
public sealed class NullTraceSink : ITraceSink
{
    public void Write(TraceRecord record)
    {
    }

    public void WriteManifest(IReadOnlyList<AutomationInfo> automations, IReadOnlyList<Conflict> conflicts)
    {
    }
}

/// <summary>Keeps records in memory (tests, and later the GUI's live view).</summary>
public sealed class MemoryTraceSink : ITraceSink
{
    private readonly List<TraceRecord> _records = [];

    public IReadOnlyList<TraceRecord> Records
    {
        get
        {
            lock (_records)
            {
                return _records.ToList();
            }
        }
    }

    public IReadOnlyList<AutomationInfo> Automations { get; private set; } = [];
    public IReadOnlyList<Conflict> Conflicts { get; private set; } = [];

    public void Write(TraceRecord record)
    {
        lock (_records)
        {
            _records.Add(record);
        }
    }

    public void WriteManifest(IReadOnlyList<AutomationInfo> automations, IReadOnlyList<Conflict> conflicts)
    {
        Automations = automations;
        Conflicts = conflicts;
    }
}

/// <summary>
/// Writes to a folder (by default <c>/config/companion</c>, so it is in HA backups):
/// <list type="bullet">
/// <item><c>traces/YYYY-MM-DD.jsonl</c>: one JSON record per line, one file per day, kept for
/// <see cref="RetentionDays"/> days.</item>
/// <item><c>manifest.json</c>: every automation with what it reads and writes, plus conflicts.</item>
/// </list>
/// </summary>
public sealed class FileTraceSink : ITraceSink
{
    private readonly string _traceFolder;
    private readonly string _manifestPath;
    private readonly Func<DateTimeOffset> _clock;
    private DateOnly _lastPrune;

    public FileTraceSink(string folder, int retentionDays = 14, Func<DateTimeOffset>? clock = null)
    {
        Folder = folder;
        RetentionDays = Math.Max(1, retentionDays);
        _clock = clock ?? (() => DateTimeOffset.Now);
        _traceFolder = Path.Combine(folder, "traces");
        _manifestPath = Path.Combine(folder, "manifest.json");
        Directory.CreateDirectory(_traceFolder);
    }

    public string Folder { get; }
    public int RetentionDays { get; }

    public void Write(TraceRecord record)
    {
        var day = DateOnly.FromDateTime(record.Time.DateTime);
        var path = Path.Combine(_traceFolder, day.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) + ".jsonl");
        File.AppendAllText(path, TraceJson.Line(record) + "\n");
        Prune();
    }

    public void WriteManifest(IReadOnlyList<AutomationInfo> automations, IReadOnlyList<Conflict> conflicts)
    {
        var tmp = _manifestPath + ".tmp";
        File.WriteAllText(tmp, TraceJson.Manifest(_clock(), automations, conflicts));
        File.Move(tmp, _manifestPath, overwrite: true);
    }

    private void Prune()
    {
        var today = DateOnly.FromDateTime(_clock().DateTime);
        if (today == _lastPrune)
        {
            return;
        }

        _lastPrune = today;
        var oldest = today.AddDays(-(RetentionDays - 1));
        foreach (var file in Directory.EnumerateFiles(_traceFolder, "*.jsonl"))
        {
            if (DateOnly.TryParseExact(Path.GetFileNameWithoutExtension(file), "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var d)
                && d < oldest)
            {
                File.Delete(file);
            }
        }
    }
}
