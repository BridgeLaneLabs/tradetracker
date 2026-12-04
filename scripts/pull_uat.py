"""Merge a copy of UAT's database (what you logged on the phone) into the local one, then fetch any new price bars.

Run by pull_uat.ps1, inside the app container:
  docker compose run --rm -v ./scripts:/srv/scripts:ro -v ./exports:/exports:ro web python scripts/pull_uat.py /exports/uat-copy.db

Before merging, the local database is backed up to /data/backups/ (on the Docker volume).
"""
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bars, db, uat_pull  # noqa: E402


def main(path: str) -> None:
    db.init()
    backups = db.DATA_DIR / "backups"
    backups.mkdir(exist_ok=True)
    dest = backups / f"before-pull-{datetime.now():%Y%m%d-%H%M%S}.db"
    with db.db() as conn, sqlite3.connect(dest) as out:
        conn.backup(out)
    print(f"Backed up the local database to {dest}")

    with db.db() as conn:
        r = uat_pull.merge(conn, path)
    print(f"From UAT: {r['plans']} morning plans, {r['trades_new']} new logged trades, "
          f"{r['trades_updated']} updated, {r['matched']} matched to Webull fills.")
    if r["days_waiting_for_webull"]:
        print("No local Webull data yet for: " + ", ".join(r["days_waiting_for_webull"]) +
              ". Import a newer export to match those trades.")

    if os.environ.get("ALPACA_API_KEY"):
        with db.db() as conn:
            n = bars.fetch_missing(conn)
        print(f"Fetched price bars for {n} new symbol-days.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
