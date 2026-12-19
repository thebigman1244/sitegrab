# Create the GitHub repository for this project and push to it (Windows).
param(
    [string]$Name = "sitegrab",
    [string]$Visibility = "public",
    [string]$Message = "Initial commit"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    Write-Error "gh is required: https://cli.github.com"
}
gh auth status 2>$null
if ($LASTEXITCODE -ne 0) { Write-Error "run: gh auth login" }

$root = (Get-Location).Path
if (-not (Test-Path (Join-Path $root ".git"))) {
    git init -b main
}

if (-not (git config user.email)) {
    Write-Error 'set a git identity: git config --global user.email "you@example.com"'
}

$existing = git remote get-url origin 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "origin already set: $existing"
} else {
    $owner = gh api user --jq .login
    if ($Visibility -notin @("public", "private", "internal")) {
        Write-Error "visibility must be public, private or internal"
    }
    gh repo create "$owner/$Name" "--$Visibility" --source . --remote origin
    gh repo edit --add-topic web-archiver --add-topic website-downloader --add-topic warc --add-topic playwright --add-topic offline
}

git add -A
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { git commit -m $Message }
git branch -M main
git push -u origin main
Write-Host "published: $(git remote get-url origin)"
