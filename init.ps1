# Make this template your project. Run once, right after creating the repo from the template:
#   powershell -ExecutionPolicy Bypass -File .\init.ps1
# It asks four questions, fills them in everywhere, and shows what it changed.
# Review the changes in VS Code's Source Control tab, then delete init.ps1 and init.sh.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$name  = Read-Host 'Repo name, lowercase with dashes (e.g. dentlines-web)'
$title = Read-Host 'Product name as people see it (e.g. Dent Lines)'
$port  = Read-Host 'Local port, unused by other projects (see docs/WORKFLOW.md, e.g. 8101)'
$prod  = Read-Host 'Production address (e.g. https://dentlines.bridgelanelabs.com)'
if ($name -notmatch '^[a-z0-9][a-z0-9-]*$') { throw 'Repo name: lowercase letters, digits and dashes only.' }
if ($port -notmatch '^\d{4,5}$') { throw 'Port: a number like 8101.' }

$files = git ls-files | Where-Object { $_ -notmatch '^init\.(ps1|sh)$' }
foreach ($f in $files) {
  $text = [IO.File]::ReadAllText((Resolve-Path $f))
  $new = $text.Replace('https://project-template.bridgelanelabs.com', $prod.TrimEnd('/')).
               Replace('project-template', $name).
               Replace('Project Template', $title).
               Replace('8199', $port)
  if ($new -ne $text) { [IO.File]::WriteAllText((Resolve-Path $f), $new); "updated  $f" }
}
''
"Done. Next: docker compose up --build -d, then open http://localhost:$port"
'Then delete init.ps1 and init.sh and commit.'
