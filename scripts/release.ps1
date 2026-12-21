# Builds MLLauncher.exe and publishes a GitHub release.
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\scripts\release.ps1 -Version 2.0.0 -Token github_pat_xxx -Notes "What's new"
# The token is embedded into the exe so the launcher can read releases of a
# private repository. It is stored only in launcher\_build_secrets.py, which
# is excluded from git.

param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$Repo = "",
    [string]$Token = "",
    [string]$Notes = "",
    [switch]$SkipBuild,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
Set-Location -Path (Join-Path $PSScriptRoot "..")

Write-Host "[1/4] Checking version..."
$init = Get-Content -LiteralPath "launcher\__init__.py" -Raw -Encoding UTF8
if ($init -notmatch '__version__\s*=\s*"([^"]+)"') {
    throw "Cannot read __version__ from launcher/__init__.py"
}
$current = $Matches[1]
if ($current -ne $Version) {
    throw "launcher/__init__.py has version $current, expected $Version. Bump it first."
}

Write-Host "[2/4] Preparing embedded update settings..."
if (-not $Repo) {
    $Repo = (gh repo view --json nameWithOwner -q .nameWithOwner)
    if ($LASTEXITCODE -ne 0 -or -not $Repo) {
        throw "Pass -Repo owner/name (gh cannot detect the repository)."
    }
}
if (-not $Token -and (Test-Path -LiteralPath "launcher\_build_secrets.py")) {
    $existing = Get-Content -LiteralPath "launcher\_build_secrets.py" -Raw -Encoding UTF8
    if ($existing -match 'TOKEN\s*=\s*"([^"]*)"') { $Token = $Matches[1] }
}
if (-not $Token) {
    Write-Warning "No -Token: the built exe will not be able to read a private repository."
}
$secrets = @"
REPO = "$Repo"
TOKEN = "$Token"
"@
Set-Content -LiteralPath "launcher\_build_secrets.py" -Value $secrets -Encoding utf8
Write-Host "    repo: $Repo"

if (-not $SkipBuild) {
    Write-Host "[3/4] Building..."
    powershell -ExecutionPolicy Bypass -File .\build.ps1
    if ($LASTEXITCODE -ne 0) { throw "build.ps1 failed" }
} else {
    Write-Host "[3/4] Build skipped"
}

$exe = Join-Path (Get-Location) "dist\MLLauncher.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "Not found: $exe" }
$hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLower()
Write-Host "    sha256: $hash"
Write-Host "    size:   $((Get-Item -LiteralPath $exe).Length) bytes"

Write-Host "[4/4] Publishing release..."
$tag = "v$Version"
$title = "ML Launcher $Version"

Write-Host ""
Write-Host "Release summary"
Write-Host "  tag:    $tag"
Write-Host "  repo:   $Repo"
Write-Host "  asset:  $exe"
Write-Host "  sha256: $hash"
Write-Host "  size:   $((Get-Item -LiteralPath $exe).Length) bytes"

# Публикация в GitHub всегда требует подтверждения. -Yes нужен только для
# осознанной автоматизации (CI или заранее согласованный релиз).
if (-not $Yes) {
    $answer = Read-Host "Publish this release to GitHub? [y/N]"
    if ($answer -notmatch '^(y|yes|д|да)$') {
        Write-Host "Cancelled: nothing was published. The exe stays in dist\MLLauncher.exe."
        exit 0
    }
}

$notesFile = ""
if ($Notes -and (Test-Path -LiteralPath $Notes -PathType Leaf)) {
    $notesFile = (Resolve-Path -LiteralPath $Notes).Path
}
if ($notesFile) {
    gh release create $tag $exe --repo $Repo --title $title --notes-file $notesFile --latest
} elseif ($Notes) {
    gh release create $tag $exe --repo $Repo --title $title --notes $Notes --latest
} else {
    gh release create $tag $exe --repo $Repo --title $title --generate-notes --latest
}
if ($LASTEXITCODE -ne 0) { throw "gh release create failed" }

Write-Host "Done: $tag ($Repo)"
Write-Host "Asset: MLLauncher.exe ($hash)"
