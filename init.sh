#!/usr/bin/env bash
# Make this template your project (Linux/macOS twin of init.ps1). Run once: ./init.sh
set -euo pipefail
cd "$(dirname "$0")"
read -rp "Repo name, lowercase with dashes (e.g. dentlines-web): " NAME
read -rp "Product name as people see it (e.g. Dent Lines): " TITLE
read -rp "Local port, unused by other projects (e.g. 8101): " PORT
read -rp "Production address (e.g. https://dentlines.bridgelanelabs.com): " PROD
[[ "$NAME" =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "Repo name: lowercase letters, digits and dashes only."; exit 1; }
[[ "$PORT" =~ ^[0-9]{4,5}$ ]] || { echo "Port: a number like 8101."; exit 1; }
PROD="${PROD%/}"
git ls-files | grep -Ev '^init\.(ps1|sh)$' | while read -r f; do
  before=$(md5sum "$f")
  python3 - "$f" "$NAME" "$TITLE" "$PORT" "$PROD" <<'PY'
import sys
f, name, title, port, prod = sys.argv[1:]
t = open(f, encoding="utf-8").read()
n = (t.replace("https://project-template.bridgelanelabs.com", prod)
      .replace("project-template", name).replace("Project Template", title).replace("8199", port))
if n != t: open(f, "w", encoding="utf-8").write(n)
PY
  [ "$before" = "$(md5sum "$f")" ] || echo "updated  $f"
done
echo; echo "Done. Next: docker compose up --build -d, then open http://localhost:$PORT"
echo "Then delete init.ps1 and init.sh and commit."
