using ArcGIS.Desktop.Framework.Contracts;

namespace ProConnector;

internal sealed class ShowAgentCompanionButton : Button
{
    protected override void OnClick() => AgentCompanionDockPaneViewModel.SetVisibility(true);
}
