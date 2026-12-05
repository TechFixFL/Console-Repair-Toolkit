# One-command GitHub repository & Release publisher for Console Repair Toolkit
# Prerequisites (one-time):
#   winget install --id Git.Git -e
#   winget install --id GitHub.cli -e
#   gh auth login
param(
    [string]$RepoName = "Console-Repair-Toolkit",
    [string]$Tag = "v1.0.0",
    [string]$CommitMessage = "Initial release: Console Repair Toolkit (PS5, Xbox, Switch, DMM & IC Reference) v1.0.0",
    [switch]$Private
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Refresh User PATH in case git / gh were just installed in this session
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath) {
    $env:Path = "$env:Path;$userPath"
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is not installed or not on PATH. Install with: winget install --id Git.Git -e"
}
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI (gh) is not installed or not on PATH. Install with: winget install --id GitHub.cli -e"
}

# Verify GitHub authentication
gh auth status | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Not logged in to GitHub CLI. Run 'gh auth login' first."
}

# Wire GitHub CLI as Git's credential helper & auto-populate Git author if unset
gh auth setup-git | Out-Null
if (-not (git config user.name)) {
    $ghName = (gh api user --jq '.name // .login').Trim()
    if ($ghName) { git config --global user.name $ghName }
}
if (-not (git config user.email)) {
    $ghId = (gh api user --jq '.id').Trim()
    $ghLogin = (gh api user --jq '.login').Trim()
    if ($ghId -and $ghLogin) {
        git config --global user.email "$ghId+$ghLogin@users.noreply.github.com"
    }
}

# Initialize Git repo if needed
if (-not (Test-Path ".git")) {
    git init -b main
}

# Stage & commit source files (respecting .gitignore)
git add -A
$status = git status --porcelain
if ($status) {
    Write-Host "Files to be committed:"
    git status --short
    git commit -m $CommitMessage
} else {
    Write-Host "Working tree clean — no new source changes to commit."
}

# Create remote repo on GitHub if origin does not exist yet
$hasOrigin = (git remote) -contains "origin"
if (-not $hasOrigin) {
    $visibility = if ($Private) { "--private" } else { "--public" }
    Write-Host "Creating GitHub repository '$RepoName' ($visibility) and pushing main..."
    gh repo create $RepoName $visibility --source . --remote origin --push --description "[Active Development — expect bugs & missing features] All-in-one Windows console repair toolkit for PS5, Xbox One/Series X|S, Nintendo Switch, Bench DMM (OWON XDM1041), and IC Reference."
} else {
    Write-Host "Pushing commits to origin/main..."
    git push -u origin main
}

# Attach compiled executable to GitHub Release
$exePath = Join-Path $PSScriptRoot "dist\Console_Repair_Toolkit.exe"
$notesPath = Join-Path $PSScriptRoot "RELEASE_NOTES.md"
if (-not (Test-Path $exePath)) {
    throw "Compiled executable not found at $exePath. Run .\build_exe.ps1 first."
}

# Generate a fresh SHA256SUMS.txt next to the exe for release verification
$shaFile = Join-Path $PSScriptRoot "dist\SHA256SUMS.txt"
$hash = (Get-FileHash $exePath -Algorithm SHA256).Hash
"$hash  Console_Repair_Toolkit.exe" | Set-Content -Encoding ascii $shaFile

$releaseExists = $false
gh release view $Tag 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) {
    $releaseExists = $true
}

if ($releaseExists) {
    Write-Host "Updating existing GitHub Release $Tag..."
    gh release upload $Tag $exePath $shaFile --clobber
    if (Test-Path $notesPath) {
        gh release edit $Tag --notes-file $notesPath
    }
} else {
    Write-Host "Creating GitHub Release $Tag and uploading Console_Repair_Toolkit.exe..."
    if (Test-Path $notesPath) {
        gh release create $Tag $exePath $shaFile --title "Console Repair Toolkit $Tag" --notes-file $notesPath
    } else {
        gh release create $Tag $exePath $shaFile --title "Console Repair Toolkit $Tag" --generate-notes
    }
}

Write-Host ""
Write-Host "Published successfully! View your repository:"
gh repo view --web
