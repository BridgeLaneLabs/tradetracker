"""Load a Webull order export (from export_webull_orders.py) into the app's database, as a sync would.

Every order goes into webull_orders as-is; filled option orders are grouped into trades
(expired positions closed at $0). Safe to run again: orders are keyed by order_id.

Run it against the local Docker database:
  docker compose run --rm -v ./scripts:/srv/scripts:ro -v ./exports:/exports:ro web \
      python scripts/import_webull_json.py /exports/webull_orders_2026.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, sync  # noqa: E402


def main(path: str) -> None:
    orders = sync.orders_from_export(json.loads(Path(path).read_text(encoding="utf-8")))
    days = sorted({sync._ny_day(sync._iso_utc(o[k])) for o in orders
                   for k in ("place_time_at", "filled_time_at") if o.get(k)})
    if not days:
        print("No orders with times in", path)
        return
    db.init()
    with db.db() as conn:
        n = sync.store_orders(conn, orders)
        result = sync.rebuild(conn, sync._days(*_bounds(days)))
        total = conn.execute("SELECT COUNT(*) FROM webull_orders").fetchone()[0]
    print(f"{len(orders)} orders read, {total} now in webull_orders, {n} filled option orders, "
          f"{result['created']} new trades, {result['matched']} matched to your log ({days[0]} to {days[-1]})")


def _bounds(days):
    from datetime import datetime, timedelta
    a = datetime.fromisoformat(days[0]).replace(tzinfo=sync.NY)
    b = datetime.fromisoformat(days[-1]).replace(tzinfo=sync.NY) + timedelta(days=1)
    return a, b


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
