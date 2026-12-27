# Kerniq installer for Windows.
# Finds Python 3.11+ and hands off to scripts/install_core.py.
# Does not install into the system interpreter unless -SystemPython is not used;
# install_core.py creates .venv. Do not assign to $PID (it is read-only).
$ErrorActionPreference = "Stop"
# PowerShell 7 turns a native program's stderr into a terminating error unless this is off.
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Invoke-KerniqNative {
    param(
        [Parameter(Mandatory = $true)][string]$File,
        [string[]]$ArgumentList
    )
    # Windows PowerShell 5.1 makes py.exe's "No suitable Python runtime found"
    # a fatal error when ErrorActionPreference is Stop. A missing candidate
    # must fall through to the next one.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "SilentlyContinue"
    $code = 1
    $lines = @()
    try {
        $output = & $File @ArgumentList 2>&1
        if ($null -ne $LASTEXITCODE) { $code = [int]$LASTEXITCODE }
        foreach ($row in @($output)) {
            if ($row -is [System.Management.Automation.ErrorRecord]) { continue }
            $lines += [string]$row
        }
    } catch {
        $code = 1
    } finally {
        $ErrorActionPreference = $previous
    }
    return @{ Code = $code; Text = (($lines -join "`n").Trim()) }
}

function Test-KerniqPython {
    param([string]$Exe)
    if (-not $Exe) { return $false }
    if ($Exe -like "*\WindowsApps\*") { return $false }
    if (-not (Test-Path -LiteralPath $Exe)) {
        $cmd = Get-Command $Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { return $false }
        $Exe = $cmd.Source
    }
    if ($Exe -like "*\WindowsApps\*") { return $false }
    $probe = Invoke-KerniqNative -File $Exe -ArgumentList @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)")
    return $probe.Code -eq 0
}

function Resolve-KerniqPython {
    if ($env:KERNIQ_PYTHON) {
        if (Test-KerniqPython $env:KERNIQ_PYTHON) { return $env:KERNIQ_PYTHON }
        Write-Error "KERNIQ_PYTHON is set but is not Python 3.11+: $($env:KERNIQ_PYTHON)"
        exit 1
    }
    $candidates = @(
        (Join-Path $Root ".venv\Scripts\python.exe"),
        (Join-Path $Root ".kerniq\runtime\python\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-KerniqPython $candidate) { return $candidate }
    }
    # py -3.11 asks only for 3.11 and fails when the installed release is 3.14 or later.
    # Take the newest registered interpreter that is 3.11 or newer. No upper bound.
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $listed = Invoke-KerniqNative -File $pyLauncher.Source -ArgumentList @("-0p")
        $best = $null
        $bestKey = -1
        foreach ($row in @($listed.Text -split "`r?`n")) {
            if ($row -notmatch '^\s*-V:(\d+)\.(\d+)') { continue }
            $major = [int]$Matches[1]
            $minor = [int]$Matches[2]
            if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 11)) { continue }
            $tail = ($row -replace '^\s*-V:\S+\s+\*?\s*', '').Trim()
            if ($tail -notmatch '(?i)python\.exe$') { continue }
            $key = ($major * 1000) + $minor
            if ($key -gt $bestKey) {
                $bestKey = $key
                $best = $tail
            }
        }
        if ($best -and (Test-KerniqPython $best)) { return $best }
        $probe = Invoke-KerniqNative -File $pyLauncher.Source -ArgumentList @("-3", "-c", "import sys; print(sys.executable); raise SystemExit(0 if sys.version_info >= (3, 11) else 1)")
        if ($probe.Code -eq 0 -and $probe.Text) {
            $resolved = ($probe.Text -split "`r?`n" | Select-Object -Last 1).Trim()
            if (Test-KerniqPython $resolved) { return $resolved }
        }
    }
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and (Test-KerniqPython $cmd.Source)) { return $cmd.Source }
    }
    return $null
}

$python = Resolve-KerniqPython
if (-not $python) {
    Write-Host "kerniq install: Python 3.11 or newer was not found."
    Write-Host "The message 'No suitable Python runtime found' comes from py.exe, not from Kerniq."
    Write-Host "Install Python 3.11+ from https://www.python.org/downloads/ and check 'Add python.exe to PATH', then run this script again."
    Write-Host "This installer does not request administrator rights and does not download Python."
    exit 1
}

$core = Join-Path $Root "scripts\install_core.py"
if (-not (Test-Path -LiteralPath $core)) {
    Write-Host "kerniq install: scripts\install_core.py is missing. This tree is incomplete."
    exit 1
}

$ErrorActionPreference = "Continue"
& $python $core @args
if ($null -eq $LASTEXITCODE) { exit 0 }
exit $LASTEXITCODE
