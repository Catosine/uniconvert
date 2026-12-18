#Requires -Version 5.1
<#
.SYNOPSIS
    Build a frozen UniConvert Windows application with PyInstaller.

.DESCRIPTION
    Runs on Windows only. PyInstaller is not a cross-compiler: a Windows
    ``.exe`` must be produced on a Windows machine; this script cannot build
    Windows binaries from Linux or macOS.

    The script bootstraps a repository-local ``.venv``, installs the project
    with the ``ui`` extra, installs PyInstaller, and freezes the windowed
    desktop GUI. A missing GUI entry is a hard failure, not a silent CLI
    fallback; a console CLI bundle is produced only with the explicit
    ``-Cli`` switch.

    Reader/writer modules are lazy-loaded by the registry, so their hidden
    imports are listed explicitly below. LICENSE and NOTICE.md are bundled
    next to the executable.

    Paths containing spaces are handled throughout.

.PARAMETER OneFile
    Produce a single-file executable instead of the default onedir layout.
    Onefile is less convenient for code signing and support; onedir is the
    default.

.PARAMETER Cli
    Build a console CLI bundle instead of the windowed GUI.

.OUTPUTS
    ``dist\windows\UniConvert\`` (onedir) or ``dist\windows\UniConvert.exe``
    (onefile), under the repository root.

.NOTES
    No Windows executable has been produced or verified in the Linux build
    environment that authored this script. Run this script on a Windows host
    and smoke-test the result before distributing anything.
#>

[CmdletBinding()]
param(
    [switch]$OneFile,
    [switch]$Cli
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir '..\..')).Path
$Venv = Join-Path $Root '.venv'
$VenvPy = Join-Path $Venv 'Scripts\python.exe'
$DistDir = Join-Path $Root 'dist\windows'
$BuildDir = Join-Path $Root 'build\windows'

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

# --- 1. Interpreter and virtual environment -----------------------------------

$SystemPy = $null
foreach ($candidate in @('py', 'python')) {
    $resolved = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($null -ne $resolved) {
        $SystemPy = if ($candidate -eq 'py') { @('py', '-3') } else { @($resolved.Source) }
        break
    }
}
if ($null -eq $SystemPy) { Fail "Python 3.10+ was not found." }

if (-not (Test-Path $VenvPy)) {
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
    # --- 2. Dependencies ----------------------------------------------------

    try {
        Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '--upgrade', 'pip')
        try {
            Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '.[ui]')
        } catch {
            if ($Cli) {
                Write-Warning "``ui`` extra install failed; continuing core-only for -Cli build."
                Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', '.')
            } else {
                Fail "GUI dependency install failed. Run: python -m pip install '.[ui]'  (or use -Cli for a console CLI bundle)."
            }
        }
        Invoke-Native -FilePath $VenvPy -Arguments @('-m', 'pip', 'install', 'pyinstaller>=6.0,<7')
    } catch {
        Fail $_.Exception.Message
    }

    # --- 3. Detect the GUI entry point -------------------------------------

    $GuiAvailable = $false
    & $VenvPy -c 'import uniconvert.ui.app' 2>$null
    if ($LASTEXITCODE -eq 0) { $GuiAvailable = $true }

    $BuildGui = -not $Cli
    if (-not $Cli -and -not $GuiAvailable) {
        Fail "Desktop GUI entry point is unavailable. Run: python -m pip install '.[ui]'  (or use -Cli for a console CLI bundle)."
    }

    # --- 4. Assemble the PyInstaller argument list --------------------------

    $HiddenImports = @(
        'uniconvert.readers.chemstation_ms',
        'uniconvert.readers.masshunter_openaraw',
        'uniconvert.readers.masshunter_rainbow',
        'uniconvert.readers.auxiliary',
        'uniconvert.writers.mzml',
        'uniconvert.writers.text',
        'uniconvert.writers.abf'
    )
    # UI siblings are imported lazily/inline (e.g. ``from .tasks import ...``
    # inside methods); list the full set explicitly so PyInstaller does not
    # miss a view when the frozen GUI activates. Keep in step with
    # ``packaging/UniConvert.spec`` ``UI_MODULES`` and ``src/uniconvert/ui/``.
    if ($BuildGui) {
        $HiddenImports += @(
            'uniconvert.ui.app',
            'uniconvert.ui.theme',
            'uniconvert.ui.main_window',
            'uniconvert.ui.widgets',
            'uniconvert.ui.tasks',
            'uniconvert.ui.worker',
            'uniconvert.ui.feedback',
            'uniconvert.ui.feedback_dialog'
        )
    }

    # Optional backend extensions are lazy-imported; collect only what this
    # environment actually installed so a missing backend stays a clean
    # DependencyError at runtime instead of a frozen-package import failure.
    foreach ($backend in @('openaraw', 'rainbow', 'lzf')) {
        & $VenvPy -c "import $backend" 2>$null
        if ($LASTEXITCODE -eq 0) { $HiddenImports += $backend }
    }

    $PyInstallerArgs = @(
        '-m', 'PyInstaller',
        '--noconfirm', '--clean',
        '--name', 'UniConvert',
        '--paths', 'src',
        '--distpath', $DistDir,
        '--workpath', $BuildDir,
        '--specpath', $ScriptDir,
        '--add-data', 'LICENSE;.',
        '--add-data', 'NOTICE.md;.'
    )
    foreach ($module in $HiddenImports) { $PyInstallerArgs += @('--hidden-import', $module) }

    if ($BuildGui) {
        $PyInstallerArgs += '--windowed'
        $Entry = Join-Path $ScriptDir 'launcher_gui.py'
    } else {
        $PyInstallerArgs += '--console'
        $Entry = Join-Path $Root 'src\uniconvert\__main__.py'
    }
    if ($OneFile) { $PyInstallerArgs += '--onefile' } else { $PyInstallerArgs += '--onedir' }
    $PyInstallerArgs += $Entry

    # --- 5. Freeze ----------------------------------------------------------

    Write-Host "Building UniConvert ($(if ($BuildGui) { 'windowed GUI' } else { 'console CLI' })) ..."
    try {
        Invoke-Native -FilePath $VenvPy -Arguments $PyInstallerArgs
    } catch {
        Fail $_.Exception.Message
    }

    Write-Host ""
    Write-Host "Build finished. Output under: $DistDir" -ForegroundColor Green
    Write-Host "This artifact has not been launched or verified on Windows from this environment." -ForegroundColor Yellow
    Write-Host "Run ``UniConvert.exe`` on a Windows host and confirm import, formats, and a sample conversion before sharing it."
} finally {
    Pop-Location
}
