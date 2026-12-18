#Requires -Version 5.1
<#
.SYNOPSIS
    Launch UniConvert on Windows from a source checkout, bootstrapping a local
    virtual environment automatically.

.DESCRIPTION
    This script is the one-step "run without reading the source" entry point on
    Windows. It:
      1. locates a Python 3.10+ interpreter (``py -3`` or ``python``);
      2. creates/reuses the repository-local ``.venv`` virtual environment;
      3. installs the project with the ``ui`` extra;
      4. starts the desktop GUI.

    A GUI/UI failure is reported loudly with a ``pip install '.[ui]'`` repair
    hint; the script does NOT silently drop to the command line. The CLI is
    available only via the explicit ``-Cli`` switch.

    Every path is quoted so checkout locations containing spaces work.

.PARAMETER Cli
    Skip the GUI and run the command-line interface directly. Remaining
    arguments are forwarded to ``uniconvert``.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\packaging\windows\run.ps1 -Cli formats
#>

[CmdletBinding()]
param(
    [switch]$Cli,
    [Parameter(ValueFromRemainingArguments)]
    [string[]]$Rest
)

$Rest = @($Rest)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
    # Non-console hosts (e.g. double-click launch) have no stdout encoding.
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir '..\..')).Path
$Venv = Join-Path $Root '.venv'
$VenvPy = Join-Path $Venv 'Scripts\python.exe'
$VenvScripts = Join-Path $Venv 'Scripts'

function Fail([string]$Message) {
    Write-Host "error: $Message" -ForegroundColor Red
    exit 1
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "command failed (exit $LASTEXITCODE): $FilePath $($Arguments -join ' ')"
    }
}

# --- 1. Locate a Python 3.10+ interpreter -----------------------------------

$SystemPy = $null
foreach ($candidate in @('py', 'python')) {
    $resolved = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($null -ne $resolved) {
        if ($candidate -eq 'py') {
            $SystemPy = @('py', '-3')
        } else {
            $SystemPy = @($resolved.Source)
        }
        break
    }
}
if ($null -eq $SystemPy) {
    Fail "Python 3.10+ was not found. Install Python from python.org, then re-run this script."
}

# --- 2. Create/reuse the virtual environment --------------------------------

if (-not (Test-Path $VenvPy)) {
    Write-Host "Creating virtual environment at ``$Venv`` ..."
    $VenvArgs = @('-m', 'venv', $Venv)
    if ($SystemPy.Count -gt 1) { $VenvArgs = $SystemPy[1..($SystemPy.Count - 1)] + $VenvArgs }
    try {
        Invoke-Native -FilePath $SystemPy[0] -Arguments $VenvArgs
    } catch {
        Fail $_.Exception.Message
    }
}
if (-not (Test-Path $VenvPy)) {
    Fail "virtual environment python not found at ``$VenvPy``"
}

Push-Location $Root
try {
    # --- 3. Install the project ---------------------------------------------

    Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip')

    try {
        Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '.[ui]')
    } catch {
        if ($Cli) {
            Write-Warning "``ui`` extra install failed; continuing core-only for -Cli mode."
            Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '.')
        } else {
            Fail "GUI dependency install failed. Run: python -m pip install '.[ui]'  (or use -Cli for the command line)."
        }
    }

    # --- 4. Launch ----------------------------------------------------------

    if ($Cli) {
        Invoke-Native -FilePath $VenvPy -Arguments (@('-m', 'uniconvert') + $Rest)
        exit 0
    }

    # GUI path: the entry point must be available. No silent CLI fallback.
    $GuiScript = Join-Path $VenvScripts 'uniconvert-ui.exe'
    $ModuleAvailable = $false
    & $VenvPy -c 'import uniconvert.ui.app' 2>$null
    if ($LASTEXITCODE -eq 0) { $ModuleAvailable = $true }

    if (-not $ModuleAvailable) {
        Fail "Desktop GUI entry point is unavailable. Run: python -m pip install '.[ui]'  (or use -Cli for the command line)."
    }

    if (Test-Path $GuiScript) {
        Invoke-Native -FilePath $GuiScript -Arguments $Rest
    } else {
        Invoke-Native -FilePath $VenvPy -Arguments (@('-m', 'uniconvert.ui.app') + $Rest)
    }
} catch {
    Fail $_.Exception.Message
} finally {
    Pop-Location
}
