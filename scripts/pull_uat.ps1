# Pull what you logged on the phone (UAT) down to this PC. Read-only on the server; nothing is sent up.
#   1. Asks UAT's container for a copy of its database (sent back as text over SSH; nothing is written on the server)
#   2. Saves it as exports\uat-copy.db (git ignores exports\)
#   3. Backs up the local database, merges the journal entries in, fetches new price bars
# Needs: SSH access to bll-prod-01 (~/.ssh/config), Docker running, run from the project folder.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$server = "bll-prod-01"
$container = "tradetracker-web-1"
$copy = Join-Path (Get-Location) "exports\uat-copy.db"

$remote = @'
import base64, sqlite3, sys
src = sqlite3.connect("file:/data/tradetracker.db?mode=ro", uri=True)
mem = sqlite3.connect(":memory:")
src.backup(mem)
sys.stdout.write(base64.b64encode(mem.serialize()).decode())
'@

Write-Host "Copying UAT's database from $server ..."
$b64 = $remote | ssh -o BatchMode=yes $server "docker exec -i $container python -"
if ($LASTEXITCODE -ne 0 -or -not $b64) { throw "Could not copy UAT's database (ssh exit $LASTEXITCODE)" }
New-Item -ItemType Directory -Force (Split-Path $copy) | Out-Null
[IO.File]::WriteAllBytes($copy, [Convert]::FromBase64String(($b64 -join "")))
Write-Host ("Saved {0:N0} bytes to {1}" -f (Get-Item $copy).Length, $copy)

docker compose run --rm -v ./scripts:/srv/scripts:ro -v ./exports:/exports:ro web python scripts/pull_uat.py /exports/uat-copy.db
if ($LASTEXITCODE -ne 0) { throw "Merge failed (exit $LASTEXITCODE)" }
