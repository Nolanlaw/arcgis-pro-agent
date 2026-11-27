using System.Windows;
using System.Windows.Input;
using System.Windows.Threading;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Contracts;

namespace ProConnector;

internal sealed class AgentCompanionDockPaneViewModel : DockPane
{
    private const string Id = "LocalProConnector_AgentCompanionDockPane";
    private int refreshQueued;

    private AgentCompanionDockPaneViewModel()
    {
        TogglePause = new RelayCommand(() => AgentCompanionState.SetPaused(!AgentCompanionState.Snapshot.IsPaused));
        CancelActive = new RelayCommand(() => AgentCompanionState.CancelActive(), () => !ProTools.Cancellations.IsEmpty);
    }

    public ICommand TogglePause { get; }
    public ICommand CancelActive { get; }
    public string PauseLabel => AgentCompanionState.Snapshot.IsPaused ? "Resume agent writes" : "Pause agent writes";
    public string Status => AgentCompanionState.Snapshot.PauseReason ?? "Agent writes enabled";
    public string Plan => AgentCompanionState.Snapshot.PlanSummary ?? "No plan published";
    public string[] Active => AgentCompanionState.Snapshot.ActiveOperations.Values.OrderBy(value => value.StartedUtc)
        .Select(value => $"{value.ToolName ?? value.Action}   {value.Phase}{(value.Progress is double p ? $" {p:0}%" : "")}\n{value.ResourceUri ?? value.OperationKey}\n{value.Message}".TrimEnd()).ToArray();
    public string[] Recent => AgentCompanionState.Snapshot.RecentEvents.Reverse().Select(EntryText).ToArray();
    public string[] Conflicts => AgentCompanionState.Snapshot.Conflicts.Reverse().Select(EntryText).ToArray();
    public string[] Unknown => AgentCompanionState.Snapshot.UnknownOutcomes.Values.OrderByDescending(value => value.AtUtc)
        .Select(EntryText).ToArray();

    private static string EntryText(AgentCompanionState.Entry entry) =>
        $"{entry.AtUtc.ToLocalTime():HH:mm:ss}  {entry.Kind}  {entry.Detail}\n{entry.ResourceUri} {entry.Pointer} {entry.OperationKey}".TrimEnd();

    internal static void SetVisibility(bool visible)
    {
        var pane = FrameworkApplication.DockPaneManager.Find(Id) ?? throw new InvalidOperationException("Agent Companion is unavailable");
        if (visible) pane.Activate(); else pane.Hide();
    }

    protected override void OnShow(bool isVisible)
    {
        AgentCompanionState.Changed -= ScheduleRefresh;
        AgentCompanionState.SetVisible(isVisible);
        if (isVisible) {
            AgentCompanionState.Changed += ScheduleRefresh;
            Refresh();
        }
        base.OnShow(isVisible);
    }

    private void ScheduleRefresh()
    {
        var dispatcher = Application.Current?.Dispatcher;
        if (dispatcher == null || dispatcher.HasShutdownStarted) return;
        if (Interlocked.Exchange(ref refreshQueued, 1) != 0) return;
        _ = dispatcher.BeginInvoke(DispatcherPriority.Background, new Action(() => {
            Interlocked.Exchange(ref refreshQueued, 0);
            Refresh();
        }));
    }

    private void Refresh()
    {
        foreach (var name in new[] { nameof(PauseLabel), nameof(Status), nameof(Plan), nameof(Active), nameof(Recent), nameof(Conflicts), nameof(Unknown) })
            NotifyPropertyChanged(name);
        CommandManager.InvalidateRequerySuggested();
    }
}
