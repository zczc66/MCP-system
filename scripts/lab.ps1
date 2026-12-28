param(
    [ValidateSet('setup','demo','test','show','export','all','console')]
    [string]$Action = 'demo',
    [string]$RunId
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $python = Join-Path $PWD '.venv\Scripts\python.exe'
    function Invoke-LabPython {
        & $python -X utf8 @args
        if ($LASTEXITCODE -ne 0) { throw "Python exited with code $LASTEXITCODE" }
    }
    if (!(Test-Path $python)) {
        & python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 required' }
        $install = $true
    } else { $install = $false }
    if ($install -or $Action -in 'setup','all') {
        Invoke-LabPython -m pip install --disable-pip-version-check -r requirements.txt
        Invoke-LabPython -m pip check
    }
    if ($Action -eq 'console') { Invoke-LabPython -m p2_mcp.console }
    if ($Action -in 'demo','all') { Invoke-LabPython run.py demo --target baseline }
    if ($Action -in 'test','all') { Invoke-LabPython -m unittest discover -v }
    if ($Action -in 'show','export') {
        $options = @()
        if ($RunId) { $options += @('--run', $RunId) }
        if ($Action -eq 'export') { $options += '--export' }
        Invoke-LabPython -m p2_mcp.records @options
    }
} finally { Pop-Location }
