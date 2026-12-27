# Web installer for Windows. The MSI runs the same steps.
# Clones DimV3rs3/Kerniq into a folder you choose, then runs scripts\install.bat.
$ErrorActionPreference = "Stop"
$Repo = if ($env:KERNIQ_REPO) { $env:KERNIQ_REPO } else { "https://github.com/DimV3rs3/Kerniq.git" }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Git for Windows is required. Install it from https://git-scm.com/download/win and run this again."
    exit 1
}

Write-Host "Kerniq setup"
Write-Host "This downloads the repository into a folder you choose."
Write-Host "The installer then asks about the four base plugins. You can refuse them."
Write-Host "A settings database is optional. Pressing Enter keeps JSON files."
Write-Host ""

$dest = $env:KERNIQ_DEST
if (-not $dest) {
    $dest = Join-Path $env:USERPROFILE "Kerniq"
    $entered = Read-Host "Install folder [$dest]"
    if ($entered) { $dest = $entered }
}

if (Test-Path (Join-Path $dest ".git")) {
    Write-Host "Updating the existing clone in $dest"
    git -C $dest pull --ff-only
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif (Test-Path $dest) {
    $items = @(Get-ChildItem -Force -LiteralPath $dest)
    if ($items.Count -gt 0) {
        Write-Host "$dest is not empty. Choose another folder."
        exit 1
    }
    Remove-Item -LiteralPath $dest
    git clone --depth 1 $Repo $dest
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    $parent = Split-Path -Parent $dest
    if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
    git clone --depth 1 $Repo $dest
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$installer = Join-Path $dest "scripts\install.bat"
if (-not (Test-Path $installer)) {
    Write-Host "The clone has no scripts\install.bat."
    exit 1
}
& cmd.exe /c "cd /d `"$dest`" && scripts\install.bat"
exit $LASTEXITCODE
