$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$candidates = @()
foreach ($hive in @([Microsoft.Win32.Registry]::CurrentUser,[Microsoft.Win32.Registry]::LocalMachine)) {
    $key = $hive.OpenSubKey('SOFTWARE\ESRI\ArcGISPro')
    if ($key) {
        $installation = [string]$key.GetValue('InstallDir')
        if ($installation) { $candidates += [ordered]@{root=$installation;source=($hive.Name + '\SOFTWARE\ESRI\ArcGISPro')} }
        $key.Dispose()
    }
}
$proProcesses = @(Get-CimInstance Win32_Process -Filter "Name='ArcGISPro.exe'" | ForEach-Object {
    if ($_.ExecutablePath) { $candidates += [ordered]@{root=[IO.Path]::GetDirectoryName([IO.Path]::GetDirectoryName($_.ExecutablePath));source='running_pro'} }
    [ordered]@{processId=$_.ProcessId;executable=$_.ExecutablePath}
})
foreach ($programFiles in @($env:ProgramFiles,${env:ProgramFiles(x86)})) {
    if ($programFiles) { $candidates += [ordered]@{root=(Join-Path $programFiles 'ArcGIS\Pro');source='standard_location'} }
}
$codex = @()
foreach ($candidate in @((Join-Path $env:LOCALAPPDATA 'Programs\OpenAI\Codex\bin\codex.exe'),(Join-Path $env:LOCALAPPDATA 'OpenAI\Codex\bin\codex.exe'))) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { $codex += $candidate }
}
Get-CimInstance Win32_Process -Filter "Name='codex.exe'" | ForEach-Object {
    if ($_.ExecutablePath -and $_.ExecutablePath -match '\\(?:OpenAI\\Codex\\bin|resources)\\.*codex\.exe$') { $codex += $_.ExecutablePath }
}
$fromPath = Get-Command codex.exe -ErrorAction SilentlyContinue
if ($fromPath -and $fromPath.Source) { $codex += $fromPath.Source }
[ordered]@{platform='win32';architecture=([Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant());documents=[Environment]::GetFolderPath('MyDocuments');proCandidates=@($candidates);proProcesses=@($proProcesses);codexCandidates=@($codex | Select-Object -Unique)} | ConvertTo-Json -Depth 6 -Compress
