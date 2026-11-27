using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ProConnector;

internal static partial class ProTools
{
    private sealed record LockFile(string Name, string? Host, int? Pid, string? LockType, string ProcessStatus, string? ProcessName);
    private const RegexOptions LockNameOptions = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
    private static readonly Regex ThreadLockName = new(@"\A(?:.+\.)?(?<host>[^.]+)\.(?<pid>[0-9]+)\.[0-9]+\.(?<type>[a-z]+)\.lock\z", LockNameOptions);
    private static readonly Regex ProcessLockName = new(@"\A(?:.+\.)?(?<host>[^.]+)\.(?<pid>[0-9]+)\.(?<type>[a-z]+)\.lock\z", LockNameOptions);

    private static string? FileGeodatabase(string? datasetPath)
    {
        if (string.IsNullOrWhiteSpace(datasetPath) || !Path.IsPathFullyQualified(datasetPath) || datasetPath.StartsWith("\\\\")) return null;
        for (string? folder = Path.GetFullPath(datasetPath); folder != null; folder = Path.GetDirectoryName(folder)) {
            if (Path.GetExtension(folder).Equals(".gdb", StringComparison.OrdinalIgnoreCase)) return folder;
        }
        return null;
    }

    private static LockFile InspectLock(string path)
    {
        var filename = Path.GetFileName(path);
        var match = ThreadLockName.Match(filename);
        if (!match.Success) match = ProcessLockName.Match(filename);
        if (!match.Success || !int.TryParse(match.Groups["pid"].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var pid) || pid < 1)
            return new(filename, null, null, null, "unrecognized_name", null);
        var host = match.Groups["host"].Value;
        var type = match.Groups["type"].Value;
        if (!host.Equals(Environment.MachineName, StringComparison.OrdinalIgnoreCase) && !host.Equals("localhost", StringComparison.OrdinalIgnoreCase))
            return new(filename, host, pid, type, "remote_host", null);
        try {
            using var process = Process.GetProcessById(pid);
            var observed = File.GetCreationTimeUtc(path);
            if (!File.Exists(path)) return new(filename, host, pid, type, "lock_disappeared", null);
            if (process.StartTime.ToUniversalTime() > observed.AddSeconds(2)) return new(filename, host, pid, type, "pid_reused", null);
            return new(filename, host, pid, type, "running", process.ProcessName);
        } catch (ArgumentException) { return new(filename, host, pid, type, "not_running", null); }
        catch (InvalidOperationException) { return new(filename, host, pid, type, "not_running", null); }
        catch (Win32Exception) { return new(filename, host, pid, type, "process_status_unavailable", null); }
    }

    private static async Task<object> DiagnoseLocks(JsonElement request)
    {
        var dataset = Optional(request, "datasetPath");
        var layerUri = Optional(request, "layerUri");
        if ((dataset == null) == (layerUri == null)) throw new ArgumentException("INVALID_REQUEST: Supply exactly one datasetPath or layerUri");
        var observed = await QueuedTask.Run(() => {
            Guard(request);
            var maps = Project.Current.GetItems<MapProjectItem>().Select(item => item.GetMap()).ToArray();
            var layers = maps.SelectMany(map => map.GetLayersAsFlattenedList().Select(layer => (Map: map, Layer: layer))).ToArray();
            var path = dataset;
            if (layerUri != null) {
                var layer = layers.Select(pair => pair.Layer).SingleOrDefault(layer => layer.URI == layerUri)
                    ?? throw new ArgumentException("INVALID_REQUEST: Layer URI not found");
                var uri = layer.GetPath();
                path = uri?.IsFile == true ? uri.LocalPath : null;
            }
            var folder = FileGeodatabase(path) ?? throw new ArgumentException("INVALID_REQUEST: Provide a local file geodatabase dataset or layer source");
            var references = layers.Where(pair => {
                try {
                    var uri = pair.Layer.GetPath();
                    return uri?.IsFile == true && string.Equals(FileGeodatabase(uri.LocalPath), folder, StringComparison.OrdinalIgnoreCase);
                } catch (InvalidOperationException) { return false; }
            }).Select(pair => new { mapUri = pair.Map.URI, mapName = pair.Map.Name, layerUri = pair.Layer.URI, layerName = pair.Layer.Name }).ToArray();
            return (path, folder, references, Project.Current.HasEdits, Project.Current.IsEditingEnabled);
        });

        var inventory = Directory.EnumerateFiles(observed.folder, "*.lock").Take(501).ToArray();
        var locks = inventory.Take(500).Select(InspectLock).ToArray();
        var findings = new List<object>();
        if (observed.HasEdits) findings.Add(new { code = "PENDING_PROJECT_EDITS", suggestedAction = "Review pending Pro edits and decide whether to save or discard them explicitly." });
        if (observed.references.Length > 0) findings.Add(new { code = "PROJECT_LAYER_REFERENCES", suggestedAction = "Identify which open map references the target before scheduling an exclusive schema operation." });
        if (locks.Any(item => item.ProcessStatus == "running" && item.Pid != Environment.ProcessId))
            findings.Add(new { code = "OTHER_LOCAL_PROCESS", suggestedAction = "Ask the listed process owner to release the dataset before retrying." });
        if (locks.Any(item => item.ProcessStatus is "remote_host" or "unrecognized_name" or "process_status_unavailable"))
            findings.Add(new { code = "LOCK_OWNER_UNCONFIRMED", suggestedAction = "Check the listed hosts and sessions to confirm which process holds the lock." });
        if (locks.Any(item => item.ProcessStatus is "pid_reused" or "not_running"))
            findings.Add(new { code = "INACTIVE_LOCK_FILES", suggestedAction = "Leave these files for ArcGIS to reclaim during normal geodatabase maintenance." });
        return new { datasetPath = observed.path, geodatabasePath = observed.folder, locks, truncated = inventory.Length > 500,
            mapReferences = observed.references, hasEdits = observed.HasEdits, editingEnabled = observed.IsEditingEnabled,
            findings, scope = "File geodatabase inventory and project references. Each lock is evidence at the geodatabase level." };
    }
}
