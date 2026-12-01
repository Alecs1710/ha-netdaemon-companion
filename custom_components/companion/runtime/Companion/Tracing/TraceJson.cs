#nullable enable
using System.Globalization;
using System.Text;

namespace Companion.Tracing;

/// <summary>
/// Minimal JSON writer for trace files. Hand-written on purpose: NetDaemon's source mode only guarantees
/// the core framework, so the tracing layer avoids depending on System.Text.Json being loaded.
/// </summary>
public static class TraceJson
{
    /// <summary>One record as a single JSON line (no trailing newline). Null fields are left out.</summary>
    public static string Line(TraceRecord r)
    {
        var sb = new StringBuilder(256);
        sb.Append('{');
        Field(sb, "time", r.Time.ToString("o", CultureInfo.InvariantCulture), first: true);
        Field(sb, "automation", r.Automation);
        sb.Append(",\"run\":").Append(r.Run.ToString(CultureInfo.InvariantCulture));
        Field(sb, "trigger", r.Trigger);
        Field(sb, "kind", r.Kind.ToString().ToLowerInvariant());
        Field(sb, "scope", r.Scope);
        Field(sb, "text", r.Text);
        Field(sb, "entity", r.Entity);
        Field(sb, "service", r.Service);
        if (r.DryRun is { } dry)
        {
            sb.Append(",\"dryRun\":").Append(dry ? "true" : "false");
        }

        if (r.Passed is { } passed)
        {
            sb.Append(",\"passed\":").Append(passed ? "true" : "false");
        }

        if (r.Inputs is { Count: > 0 } inputs)
        {
            sb.Append(",\"inputs\":");
            Object(sb, inputs);
        }

        sb.Append('}');
        return sb.ToString();
    }

    /// <summary>The map: every automation with what it reads and writes, plus conflicts.</summary>
    public static string Manifest(DateTimeOffset updated, IEnumerable<AutomationInfo> automations, IEnumerable<Conflict> conflicts)
    {
        var sb = new StringBuilder(1024);
        sb.Append("{\n  \"updated\": ");
        String(sb, updated.ToString("o", CultureInfo.InvariantCulture));
        sb.Append(",\n  \"automations\": [");
        var firstA = true;
        foreach (var a in automations)
        {
            sb.Append(firstA ? "\n    {" : ",\n    {");
            firstA = false;
            sb.Append("\"name\": ");
            String(sb, a.Name);
            sb.Append(", \"reads\": ");
            Array(sb, a.Reads);
            sb.Append(", \"writes\": ");
            Array(sb, a.Writes);
            sb.Append('}');
        }

        sb.Append(firstA ? "]" : "\n  ]");
        sb.Append(",\n  \"conflicts\": [");
        var firstC = true;
        foreach (var c in conflicts)
        {
            sb.Append(firstC ? "\n    {" : ",\n    {");
            firstC = false;
            sb.Append("\"entity\": ");
            String(sb, c.Entity);
            sb.Append(", \"automations\": ");
            Array(sb, c.Automations);
            sb.Append('}');
        }

        sb.Append(firstC ? "]" : "\n  ]");
        sb.Append("\n}\n");
        return sb.ToString();
    }

    private static void Field(StringBuilder sb, string name, string? value, bool first = false)
    {
        if (value is null)
        {
            return;
        }

        if (!first)
        {
            sb.Append(',');
        }

        String(sb, name);
        sb.Append(':');
        String(sb, value);
    }

    private static void Object(StringBuilder sb, IReadOnlyDictionary<string, string?> values)
    {
        sb.Append('{');
        var first = true;
        foreach (var (k, v) in values.OrderBy(kv => kv.Key, StringComparer.Ordinal))
        {
            if (!first)
            {
                sb.Append(',');
            }

            first = false;
            String(sb, k);
            sb.Append(':');
            if (v is null)
            {
                sb.Append("null");
            }
            else
            {
                String(sb, v);
            }
        }

        sb.Append('}');
    }

    private static void Array(StringBuilder sb, IEnumerable<string> values)
    {
        sb.Append('[');
        var first = true;
        foreach (var v in values)
        {
            if (!first)
            {
                sb.Append(", ");
            }

            first = false;
            String(sb, v);
        }

        sb.Append(']');
    }

    private static void String(StringBuilder sb, string value)
    {
        sb.Append('"');
        foreach (var c in value)
        {
            switch (c)
            {
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                case '\n': sb.Append("\\n"); break;
                case '\r': sb.Append("\\r"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < 0x20)
                    {
                        sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                    }
                    else
                    {
                        sb.Append(c);
                    }

                    break;
            }
        }

        sb.Append('"');
    }
}
