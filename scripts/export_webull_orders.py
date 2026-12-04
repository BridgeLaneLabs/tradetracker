"""Download one month of Webull orders to exports/ (raw JSON + a CSV of filled option orders).

Run from the repo folder on your PC (needs Python 3.10+):
    py -m pip install webull-openapi-python-sdk==3.1.2
    py scripts\\export_webull_orders.py 2026-11     (one month)
    py scripts\\export_webull_orders.py 2026        (whole year, up to today)

Reads WEBULL_APP_KEY / WEBULL_APP_SECRET from .env. The first run asks Webull for an
access token: open the Webull app -> Menu -> Messages -> OpenAPI Notifications ->
Authorize within 5 minutes. The token is kept in .webull/ (git-ignored) for next time.
Read-only: this script only lists accounts and orders. It never places anything.
"""
import csv
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
NY = ZoneInfo("America/New_York")


def load_env() -> dict:
    env = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def ts(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def history_page(trade, acct, start, end, key_):
    """One page of order history, paced for Webull's limit (2 calls per 2 seconds) with retry on 429."""
    from webull.core.exception.exceptions import ServerException
    for attempt in range(10):
        time.sleep(3)
        try:
            return trade.order_v3.list_order_history(acct, start_time=start, end_time=end, pagination_key=key_)
        except ServerException as e:
            if "TOO_MANY_REQUESTS" not in str(e) and "429" not in str(e):
                raise
            wait = min(15 * (attempt + 1), 90)
            print(f"  Webull says slow down; waiting {wait}s (try {attempt + 1} of 10)")
            time.sleep(wait)
    sys.exit("Webull kept rate-limiting. Wait a minute and run again.")


def main() -> None:
    month = sys.argv[1] if len(sys.argv) > 1 else (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    want_account = sys.argv[2] if len(sys.argv) > 2 else None
    if len(month) == 4:  # a whole year, e.g. 2026 (up to today)
        first = datetime(int(month), 1, 1, tzinfo=NY)
        after = min(datetime(int(month) + 1, 1, 1, tzinfo=NY), datetime.now(NY) + timedelta(days=1))
    else:                # one month, e.g. 2026-11
        first = datetime.strptime(month + "-01", "%Y-%m-%d").replace(tzinfo=NY)
        after = (first + timedelta(days=32)).replace(day=1)

    env = load_env()
    key, secret = env.get("WEBULL_APP_KEY"), env.get("WEBULL_APP_SECRET")
    if not key or not secret:
        sys.exit("Put WEBULL_APP_KEY and WEBULL_APP_SECRET in .env first.")

    from webull.core.client import ApiClient
    from webull.trade.trade_client import TradeClient

    api = ApiClient(key, secret, "us")
    token_dir = ROOT / ".webull"
    token_dir.mkdir(exist_ok=True)
    api.set_token_dir(str(token_dir))
    print("Connecting to Webull. If your phone buzzes, approve it in the Webull app")
    print("(Menu -> Messages -> OpenAPI Notifications -> Authorize).")
    trade = TradeClient(api)

    r = trade.account_v2.get_account_list()
    if r.status_code != 200:
        sys.exit(f"Account list failed ({r.status_code}): {r.text}")
    accounts = r.json()
    accounts = accounts.get("data", accounts) if isinstance(accounts, dict) else accounts
    for a in accounts:
        print(f"  account {a.get('account_id')}  {a.get('account_label') or a.get('account_class')}")
    if want_account:
        acct = want_account
    elif len(accounts) == 1:
        acct = accounts[0]["account_id"]
    else:
        sys.exit("More than one account. Run again with the account_id as the 2nd argument.")

    # Query a week at a time and follow pagination_key within each window.
    # Progress is saved after each week, so a re-run picks up where the last one stopped.
    (ROOT / "exports").mkdir(exist_ok=True)
    cache = ROOT / "exports" / f".progress_{month}.json"
    groups, start = [], first
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        groups = saved["groups"]
        start = datetime.fromisoformat(saved["next"].replace("Z", "+00:00")).astimezone(NY)
        print(f"  Resuming from {start:%b %d} ({len(groups)} order groups already saved)")
    while start < after:
        end = min(start + timedelta(days=7), after)
        key_ = None
        while True:
            r = history_page(trade, acct, ts(start), ts(end), key_)
            if r.status_code != 200:
                sys.exit(f"Order history failed ({r.status_code}) for {start:%Y-%m-%d}: {r.text}")
            body = r.json()
            page = body.get("data", []) if isinstance(body, dict) else body
            groups.extend(page)
            key_ = body.get("pagination_key") if isinstance(body, dict) else None
            if not key_:
                break
        cache.write_text(json.dumps({"next": ts(end), "groups": groups}), encoding="utf-8")
        print(f"  {start:%b %d} to {end:%b %d}: {len(groups)} order groups so far")
        start = end

    out = ROOT / "exports"
    out.mkdir(exist_ok=True)
    raw = out / f"webull_orders_{month}.json"
    raw.write_text(json.dumps(groups, indent=2), encoding="utf-8")

    rows, seen = [], set()
    for g in groups:
        for o in g.get("orders", [g]):
            if o.get("order_id") in seen:
                continue
            seen.add(o.get("order_id"))
            if o.get("instrument_type") != "OPTION" or o.get("status") not in ("FILLED", "PARTIAL_FILLED"):
                continue
            leg = (o.get("legs") or [{}])[0]
            filled = o.get("filled_time_at") or ""
            ny = datetime.fromisoformat(filled.replace("Z", "+00:00")).astimezone(NY) if filled else None
            rows.append({
                "filled_at_ny": ny.strftime("%Y-%m-%d %H:%M:%S") if ny else "",
                "symbol": leg.get("symbol") or o.get("symbol"),
                "right": (leg.get("option_type") or "")[:1],
                "strike": leg.get("strike_price"),
                "expiry": leg.get("option_expire_date"),
                "side": o.get("side"),
                "intent": o.get("position_intent"),
                "qty": o.get("filled_quantity"),
                "price": o.get("filled_price"),
                "status": o.get("status"),
                "order_id": o.get("order_id"),
            })
    rows.sort(key=lambda x: x["filled_at_ny"])
    csv_path = out / f"webull_option_fills_{month}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["filled_at_ny"])
        w.writeheader()
        w.writerows(rows)
    cache.unlink(missing_ok=True)
    print(f"\nDone: {len(rows)} filled option orders.\n  {csv_path}\n  {raw}")


if __name__ == "__main__":
    main()
