"""Fetch 1-minute bars from Alpaca for every trade in the database that doesn't have them yet.

Each option contract and each day of SPY is fetched once; running it again only fetches what's new.
Needs ALPACA_API_KEY / ALPACA_API_SECRET in .env (the app container reads .env).

  docker compose run --rm -v ./scripts:/srv/scripts:ro web python scripts/fetch_bars.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bars, db  # noqa: E402


def main() -> None:
    db.init()
    with db.db() as conn:
        todo = len(bars.wanted(conn))
        print(f"{todo} symbol-days to fetch")

        def progress(i, n, symbol, day, count):
            if i % 25 == 0 or i == n or count == 0:
                print(f"  {i}/{n}  {day}  {symbol}: {count} bars")

        bars.fetch_missing(conn, progress=progress)
        empty = conn.execute("SELECT COUNT(*) FROM bar_fetches WHERE bars = 0").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0]
    print(f"Done. {total} bars stored; {empty} symbol-days came back empty.")


if __name__ == "__main__":
    main()
