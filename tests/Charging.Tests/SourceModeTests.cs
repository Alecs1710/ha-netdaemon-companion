using System.Reflection;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using NetDaemon.AppModel;
using NetDaemon.HassModel;

namespace Charging.Core.Tests;

/// <summary>
/// The NetDaemon add-on compiles <c>netdaemon/</c> itself ("source mode"): every *.cs file, recursively,
/// with default compiler options (no implicit usings, nullable off unless a file opts in), against the
/// assemblies loaded in its host. These tests reproduce that, so a file that would fail in Home
/// Assistant fails here first.
/// </summary>
public class SourceModeTests
{
    private static string SourceFolder
    {
        get
        {
            var dir = new DirectoryInfo(AppContext.BaseDirectory);
            while (dir is not null && !Directory.Exists(Path.Combine(dir.FullName, "netdaemon")))
            {
                dir = dir.Parent;
            }

            return Path.Combine(dir?.FullName ?? throw new DirectoryNotFoundException("netdaemon/ not found"), "netdaemon");
        }
    }

    [Fact]
    public void Netdaemon_folder_compiles_like_the_addon_does()
    {
        var trees = Directory.EnumerateFiles(SourceFolder, "*.cs", SearchOption.AllDirectories)
            .Select(f => CSharpSyntaxTree.ParseText(File.ReadAllText(f), path: f))
            .ToList();
        Assert.NotEmpty(trees);

        // The add-on host references the framework plus NetDaemon and its dependencies.
        _ = typeof(NetDaemonAppAttribute);
        _ = typeof(IHaContext);
        _ = typeof(NetDaemon.Extensions.Scheduler.INetDaemonScheduler);
        var framework = ((string)AppContext.GetData("TRUSTED_PLATFORM_ASSEMBLIES")!).Split(Path.PathSeparator);
        var loaded = AppDomain.CurrentDomain.GetAssemblies()
            .Where(a => !a.IsDynamic && !string.IsNullOrEmpty(a.Location)
                        && a.GetName().Name is { } n
                        && (n.StartsWith("NetDaemon", StringComparison.Ordinal)
                            || n.StartsWith("System.Reactive", StringComparison.Ordinal)
                            || n.StartsWith("Microsoft.Extensions", StringComparison.Ordinal)))
            .Select(a => a.Location);
        var references = framework.Concat(loaded).Distinct().Select(p => MetadataReference.CreateFromFile(p));

        var compilation = CSharpCompilation.Create(
            "daemon_apps_test",
            trees,
            references,
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));

        using var pe = new MemoryStream();
        var result = compilation.Emit(pe);
        var errors = result.Diagnostics.Where(d => d.Severity == DiagnosticSeverity.Error).Select(d => d.ToString()).ToList();
        Assert.True(result.Success, string.Join(Environment.NewLine, errors));
    }

    [Fact]
    public void Netdaemon_folder_holds_only_automation_code()
    {
        // Anything with *.cs under netdaemon/ gets compiled in HA: no tests, no build output.
        var stray = Directory.EnumerateFiles(SourceFolder, "*", SearchOption.AllDirectories)
            .Select(f => Path.GetRelativePath(SourceFolder, f))
            .Where(f => f.Split(Path.DirectorySeparatorChar).Any(p => p is "bin" or "obj")
                        || f.Contains("Test", StringComparison.OrdinalIgnoreCase)
                        || f.EndsWith("proj", StringComparison.Ordinal))
            .ToList();
        Assert.Empty(stray);
    }

    [Fact]
    public void Yaml_config_key_matches_the_config_class()
    {
        var yaml = File.ReadAllLines(Path.Combine(SourceFolder, "Charging", "ChargingConfig.yaml"));
        var key = yaml.First(l => l.Length > 0 && !l.StartsWith('#') && !char.IsWhiteSpace(l[0]));
        Assert.Equal(typeof(global::Charging.ChargingConfig).FullName + ":", key.Trim());
    }
}
