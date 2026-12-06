# Imports an upstream branch into refs/clean/<name>, with prohibited attribution stripped
# from commit metadata and assistant files excluded from the imported tree. The rewrite is
# deterministic, so running it again later produces the same hashes for commits already
# imported and a normal `git merge clean/<name>` keeps working. The ref sits outside
# refs/remotes/, so Git clients do not list it as a branch.
#
#   pwsh tools/sync-upstream.ps1                  # upstream main (the default)
#   git merge clean/upstream-main
#
# -Path keeps only one folder of the upstream repo and -Prefix moves it; -Name picks the clean/
# ref when one branch is imported twice.
#
# Needs git-filter-repo: python -m pip install git-filter-repo
param(
    [string]$Remote = "upstream",
    [string]$Branch = "main",
    [string]$Path = "",
    [string]$Prefix = "",
    [string]$Name = ""
)
$ErrorActionPreference = "Stop"
$repo = (git rev-parse --show-toplevel).Trim()
$url = (git -C $repo remote get-url $Remote).Trim()
if (-not $Name) { $Name = "$Remote-$Branch" }
$work = Join-Path ([IO.Path]::GetTempPath()) "odysseyd-sync-$($Name -replace '/', '-')"

if (Test-Path $work) { Remove-Item -Recurse -Force $work }
git -c http.version=HTTP/1.1 clone --bare --single-branch --branch $Branch --no-tags $url $work
if ($LASTEXITCODE) { throw "clone failed" }

$env:ODYSSEY_PUBLIC_METADATA_CHECK = Join-Path $repo 'tools/check_public_metadata.py'
$nameCallback = @'
import os, runpy
mod = runpy.run_path(os.environ["ODYSSEY_PUBLIC_METADATA_CHECK"])
if mod["prohibited"](name.decode("utf-8", "replace")):
    return b"Upstream Contributor"
return name
'@
$emailCallback = @'
import os, runpy
mod = runpy.run_path(os.environ["ODYSSEY_PUBLIC_METADATA_CHECK"])
if mod["prohibited"](email.decode("utf-8", "replace")):
    return b"upstream@users.noreply.github.com"
return email
'@
$messageCallback = @'
import os, re, runpy
mod = runpy.run_path(os.environ["ODYSSEY_PUBLIC_METADATA_CHECK"])
prohibited = mod["prohibited"]
name_re = mod["NAME_PATTERN"]
ai_re = re.compile(r"(?<![a-zA-Z])AI(?![a-zA-Z])")
text = message.decode("utf-8", "replace")
kept = []
for line in text.splitlines(keepends=True):
    low = line.lstrip().lower()
    if low.startswith("co-authored-by:") and prohibited(line):
        continue
    if ("-session:" in low or "session_01" in low or "generated with" in low) and prohibited(line):
        continue
    if prohibited(line):
        line = re.sub(r"\b[A-Za-z0-9._-]+/(" + name_re.pattern + r")/", "upstream/", line, flags=re.IGNORECASE)
        line = re.sub(r"\b(" + name_re.pattern + r")\.md\b", "project-notes.md", line, flags=re.IGNORECASE)
        line = name_re.sub("upstream", line)
        line = ai_re.sub("automated", line)
    kept.append(line)
cleaned = "".join(kept).rstrip() + "\n"
return cleaned.encode("utf-8")
'@

$pathArgs = @(
    "--invert-paths",
    "--path", "CLAUDE.md",
    "--path", "AGENTS.md",
    "--path", "AI_USAGE.md",
    "--path", ".claude",
    "--path", ".agents",
    "--path", ".githooks"
)
if ($Path) {
    $pathArgs = @("--path", $Path)
    if ($Prefix) { $pathArgs += @("--path-rename", "${Path}:$Prefix") }
}
try {
    python -m git_filter_repo --source $work --target $work --force --quiet `
        --name-callback $nameCallback `
        --email-callback $emailCallback `
        --message-callback $messageCallback `
        @pathArgs
    if ($LASTEXITCODE) { throw "filter-repo failed" }
    Push-Location $work
    try {
        python $env:ODYSSEY_PUBLIC_METADATA_CHECK --history "refs/heads/$Branch"
        if ($LASTEXITCODE) { throw "upstream publication metadata check failed" }
    } finally {
        Pop-Location
    }
} finally {
    Remove-Item Env:ODYSSEY_PUBLIC_METADATA_CHECK
}

git -C $repo fetch --no-tags $work "+refs/heads/${Branch}:refs/clean/$Name"
if ($LASTEXITCODE) { throw "fetch failed" }
Remove-Item -Recurse -Force $work
Write-Host "Updated clean/$Name -> $((git -C $repo rev-parse --short "clean/$Name").Trim())"
