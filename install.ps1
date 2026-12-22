param(
    [string]$Target = "all",
    [ValidateSet("global")][string]$Scope = "global",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

$argList = @(
    (Join-Path $root "scripts\install.py"),
    "--target", $Target,
    "--scope", $Scope,
    "--tools-dir", $root
)
if ($Remove) { $argList += "--remove" }

& $python @argList
exit $LASTEXITCODE
