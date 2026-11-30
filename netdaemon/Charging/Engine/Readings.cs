#nullable enable
using System.Globalization;

namespace Charging.Core;

/// <summary>Turns raw Home Assistant state strings into engine readings.</summary>
public static class Readings
{
    private static readonly string[] Missing = ["unavailable", "unknown", "none", ""];

    /// <summary>
    /// Whether a device is on external power, given the state of its "charging" entity and the states
    /// that mean "on charger" (e.g. <c>charging</c>/<c>full</c> for Android, <c>Online</c> for a laptop's
    /// powerline status). Returns null when the entity is unavailable or unknown.
    /// </summary>
    public static bool? OnCharger(string? state, IEnumerable<string> onChargerStates)
    {
        if (state is null || Missing.Contains(state, StringComparer.OrdinalIgnoreCase))
        {
            return null;
        }

        return onChargerStates.Contains(state, StringComparer.OrdinalIgnoreCase);
    }

    /// <summary>Parses a numeric state; null when unavailable, unknown or not a number.</summary>
    public static double? Number(string? state) =>
        double.TryParse(state, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v) ? v : null;

    /// <summary>Switch state: true for <c>on</c>, false for <c>off</c>, null otherwise.</summary>
    public static bool? Switch(string? state) => state switch
    {
        "on" => true,
        "off" => false,
        _ => null,
    };

    /// <summary>
    /// Maps the <c>input_select.modo_enchufe_*</c> option to a mode. Anything unrecognised is treated as
    /// <see cref="PlugMode.Manual"/> so an unexpected value never makes the engine switch a plug.
    /// </summary>
    public static PlugMode Mode(string? state) => Normalize(state) switch
    {
        "carga inteligente" => PlugMode.SmartCharge,
        "estacion de trabajo" => PlugMode.Workstation,
        _ => PlugMode.Manual,
    };

    private static string Normalize(string? s)
    {
        if (string.IsNullOrWhiteSpace(s))
        {
            return string.Empty;
        }

        var decomposed = s.Trim().ToLowerInvariant().Normalize(System.Text.NormalizationForm.FormD);
        return new string(decomposed.Where(c => CharUnicodeInfo.GetUnicodeCategory(c) != UnicodeCategory.NonSpacingMark).ToArray());
    }
}
