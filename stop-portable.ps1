$ErrorActionPreference = 'Stop'
$runtimeRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'runtime')) + '\'
foreach ($name in @('console', 'worker', 'appium')) {
    $pidFile = Join-Path $PSScriptRoot "logs\$name.pid"
    if (Test-Path -LiteralPath $pidFile) {
        $ownedPid = [int](Get-Content -LiteralPath $pidFile)
        $ownedProcess = Get-Process -Id $ownedPid -ErrorAction SilentlyContinue
        if ($ownedProcess -and $ownedProcess.Path.StartsWith($runtimeRoot, [StringComparison]::OrdinalIgnoreCase)) {
            Stop-Process -Id $ownedPid
        }
        Remove-Item -LiteralPath $pidFile -Force
    }
}
