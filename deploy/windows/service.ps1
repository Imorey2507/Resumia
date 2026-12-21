param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Install', 'Start', 'Stop', 'Uninstall')]
    [string]$Action
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ServiceName = 'Resumia'
$Root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$Wrapper = Join-Path $PSScriptRoot 'ResumiaService.exe'
$Config = Join-Path $PSScriptRoot 'ResumiaService.xml'
$Python = Join-Path $Root 'runtime\venv\Scripts\python.exe'

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed (exit $LASTEXITCODE)."
    }
}

function Assert-ServiceLocation {
    # Refuse to control a service belonging to a different extracted installation.
    $Registered = Get-CimInstance Win32_Service -Filter "Name='$ServiceName'"
    if ($null -ne $Registered) {
        $RegisteredPath = [string]$Registered.PathName
        if ($RegisteredPath.Trim('"') -ine $Wrapper) {
            throw "Service belongs to another directory: $RegisteredPath. Use that installation to uninstall it first."
        }
    }
}

function Test-Package {
    $Manifest = Join-Path $Root 'SHA256SUMS.txt'
    if (-not (Test-Path -LiteralPath $Manifest)) {
        throw 'SHA256SUMS.txt is missing. Extract the release ZIP before installing.'
    }
    foreach ($Line in Get-Content -LiteralPath $Manifest) {
        if ($Line -notmatch '^([0-9a-f]{64})  (.+)$') {
            throw "Invalid manifest entry: $Line"
        }
        $Expected = $Matches[1]
        $Relative = $Matches[2]
        # The service XML is deliberately editable; all other release files must match.
        if ($Relative -eq 'deploy/windows/ResumiaService.xml') {
            continue
        }
        $Target = [IO.Path]::GetFullPath((Join-Path $Root $Relative))
        if (-not $Target.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Manifest path is outside the installation directory.'
        }
        if (-not (Test-Path -LiteralPath $Target -PathType Leaf)) {
            throw "Package file is missing: $Relative"
        }
        $Actual = (Get-FileHash -LiteralPath $Target -Algorithm SHA256).Hash
        if ($Actual -ine $Expected) {
            throw "Package file changed or is corrupt: $Relative. Extract a clean release ZIP."
        }
    }
}

function Set-InstallationPermissions {
    # Restrict this dedicated installation to administrators, SYSTEM and LocalService.
    # Numeric SIDs also work on non-English Windows installations.
    Invoke-Checked 'icacls.exe' @(
        $Root, '/inheritance:r', '/grant:r',
        '*S-1-5-32-544:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F',
        '*S-1-5-19:(OI)(CI)RX', '/T', '/Q'
    )
    foreach ($Relative in @('data', 'logs', 'runtime\temp')) {
        $Directory = Join-Path $Root $Relative
        Invoke-Checked 'icacls.exe' @(
            $Directory, '/grant:r', '*S-1-5-19:(OI)(CI)M', '/T', '/Q'
        )
    }
}

function Wait-Application {
    [xml]$Settings = Get-Content -LiteralPath $Config -Raw
    $Port = '8000'
    $Address = '127.0.0.1'
    foreach ($Variable in $Settings.service.env) {
        if ($Variable.name -eq 'AFI_PORT') { $Port = [string]$Variable.value }
        if ($Variable.name -eq 'AFI_HOST') { $Address = [string]$Variable.value }
    }
    if ($Address -eq '0.0.0.0') { $Address = '127.0.0.1' }
    $Url = 'http://{0}:{1}/api/v1/auth/status' -f $Address, $Port
    $Deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $Deadline) {
        $Service = Get-Service -Name $ServiceName
        if ($Service.Status -eq 'Stopped') {
            throw "Service stopped during startup. Read $Root\logs."
        }
        try {
            $Status = Invoke-RestMethod -Uri $Url -TimeoutSec 2 -UseBasicParsing
            if ($Status.data.setup_required -is [bool]) {
                Write-Host "Service and web application are ready: http://${Address}:$Port"
                return
            }
        } catch {
            # SCM running state precedes application/database initialization.
        }
        Start-Sleep -Seconds 1
    }
    throw "Application did not become ready within 90 seconds. Read $Root\logs."
}

try {
    if (-not [Environment]::Is64BitOperatingSystem -or -not [Environment]::Is64BitProcess) {
        throw 'Use 64-bit Windows and 64-bit Windows PowerShell.'
    }
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Principal = New-Object Security.Principal.WindowsPrincipal($Identity)
    if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Run this command or BAT file as administrator.'
    }
    Set-Location -LiteralPath $Root
    Assert-ServiceLocation
    $Existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue

    if ($Action -eq 'Install') {
        if ($null -ne $Existing) {
            throw 'Service is already installed. Stop and uninstall it before reinstalling; data is retained.'
        }
        Test-Package
        if (-not (Test-Path -LiteralPath (Join-Path $Root '.env'))) {
            Copy-Item -LiteralPath (Join-Path $Root '.env.example') -Destination (Join-Path $Root '.env')
        }
        # Custom DATA_DIR needs matching ACLs; keep this installer on one dedicated tree.
        $DataSettings = Select-String -LiteralPath (Join-Path $Root '.env') -Pattern '^\s*DATA_DIR\s*='
        foreach ($Setting in $DataSettings) {
            if ($Setting.Line -notmatch '^\s*DATA_DIR\s*=\s*(\./data|\.\\data|data)\s*$') {
                throw 'This installer requires DATA_DIR=./data in .env. Move existing data into the data directory first.'
            }
        }
        foreach ($Relative in @('data', 'logs', 'runtime\temp', 'runtime\browsers')) {
            New-Item -ItemType Directory -Path (Join-Path $Root $Relative) -Force | Out-Null
        }
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $Root 'runtime\python'
        $env:UV_PYTHON_BIN_DIR = Join-Path $Root 'runtime\bin'
        $env:UV_PROJECT_ENVIRONMENT = Join-Path $Root 'runtime\venv'
        $env:UV_CACHE_DIR = Join-Path $Root 'runtime\cache'
        $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Root 'runtime\browsers'
        $env:PYTHONUTF8 = '1'
        $env:TEMP = Join-Path $Root 'runtime\temp'
        $env:TMP = $env:TEMP
        $Uv = Join-Path $PSScriptRoot 'tools\uv.exe'
        Write-Host 'Installing Python 3.12 and locked production dependencies (internet required)...'
        Invoke-Checked $Uv @('sync', '--project', (Join-Path $Root 'backend'), '--frozen', '--no-dev', '--python', '3.12', '--managed-python', '--no-build')
        Invoke-Checked $Python @('-m', 'playwright', 'install', 'chromium')
        Invoke-Checked $Python @((Join-Path $PSScriptRoot 'check_runtime.py'))
        Set-InstallationPermissions
        Invoke-Checked $Wrapper @('install')
        Write-Host 'Installed. Run start_service.bat as administrator, then create the first administrator account locally.'
    } elseif ($Action -eq 'Uninstall') {
        if ($null -eq $Existing) {
            Write-Host 'Service is already uninstalled.'
        } else {
            if ($Existing.Status -ne 'Stopped') {
                Invoke-Checked $Wrapper @('stop')
            }
            Invoke-Checked $Wrapper @('uninstall')
            Write-Host 'Service uninstalled. Data, settings, logs and runtime files were retained.'
        }
    } elseif ($null -eq $Existing) {
        throw 'Service is not installed. Run service.ps1 -Action Install first.'
    } elseif ($Action -eq 'Start') {
        if ($Existing.Status -eq 'Stopped') {
            [xml]$Settings = Get-Content -LiteralPath $Config -Raw
            $Port = 8000
            foreach ($Variable in $Settings.service.env) {
                if ($Variable.name -eq 'AFI_PORT') { $Port = [int]$Variable.value }
            }
            if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) {
                throw "Port $Port is already in use. Stop the conflicting application first."
            }
            Invoke-Checked $Wrapper @('start')
        }
        Wait-Application
    } elseif ($Action -eq 'Stop') {
        if ($Existing.Status -ne 'Stopped') {
            Invoke-Checked $Wrapper @('stop')
        }
        $Stopped = Get-Service -Name $ServiceName
        $Stopped.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(75))
        Write-Host 'Service stopped.'
    }
    exit 0
} catch {
    Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
