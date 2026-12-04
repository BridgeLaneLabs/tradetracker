"""Webull sync: pull filled option orders, group them into trades, match them to what was logged.

A trade is one contract (underlying, call/put, strike, expiry) from the first buy while flat
until the position is flat again. Pyramid adds and partial sells are legs of that trade.

Runs in a background thread so the page can show progress. The first run asks Webull for an
access token, which you approve in the Webull app (Menu > Messages > OpenAPI Notifications).
Webull only answers from the whitelisted server IPs, so this works on the servers, not on a PC.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import db

NY = ZoneInfo("America/New_York")
MATCH_WINDOW_MIN = 90          # a logged entry this close to the first fill counts as the same trade
EXPIRED_NOTE = "Expired with no exit; closed at $0 (check Webull in case it was exercised)."

_lock = threading.Lock()
_state = {"running": False, "message": "", "run_id": None}
_client = None


def status() -> dict:
    with db.db() as conn:
        last = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"running": _state["running"], "message": _state["message"],
            "configured": bool(os.environ.get("WEBULL_APP_KEY") and os.environ.get("WEBULL_APP_SECRET")),
            "last": dict(last) if last else None}


def start(range_from: datetime, range_to: datetime) -> dict:
    with _lock:
        if _state["running"]:
            return {"started": False, "message": "A sync is already running"}
        _state.update(running=True, message="Starting…")
    with db.db() as conn:
        rid = conn.execute(
            "INSERT INTO sync_runs(started_at, range_from, range_to, status) VALUES (?,?,?, 'running')",
            (_now(), range_from.isoformat(), range_to.isoformat())).lastrowid
    _state["run_id"] = rid
    threading.Thread(target=_run, args=(rid, range_from, range_to), daemon=True).start()
    return {"started": True, "run_id": rid}


# ---------------------------------------------------------------- the job

def _run(rid: int, range_from: datetime, range_to: datetime) -> None:
    try:
        orders = fetch_orders(range_from, range_to)
        with db.db() as conn:
            n = store_orders(conn, orders)
            days = _days(range_from, range_to)
            result = rebuild(conn, days)
            conn.execute("UPDATE sync_runs SET finished_at=?, status='done', orders=?, new_trades=?, matched=?, message=? WHERE id=?",
                         (_now(), n, result["created"], result["matched"], "ok", rid))
        _state["message"] = (f"Done: {n} filled option orders, {result['matched']} matched to your log, "
                             f"{result['created']} new to answer for.")
    except Exception as e:  # noqa: BLE001 - surface anything to the page
        msg = str(e).splitlines()[0][:300]
        with db.db() as conn:
            conn.execute("UPDATE sync_runs SET finished_at=?, status='error', message=? WHERE id=?", (_now(), msg, rid))
        _state["message"] = "Error: " + msg
    finally:
        _state["running"] = False


def _trade_client():
    """Create the SDK client once. The first time, this blocks until the token is approved in the app."""
    global _client
    if _client is not None:
        return _client
    key, secret = os.environ.get("WEBULL_APP_KEY"), os.environ.get("WEBULL_APP_SECRET")
    if not key or not secret:
        raise RuntimeError("WEBULL_APP_KEY / WEBULL_APP_SECRET are not set in the server's .env")
    from webull.core.client import ApiClient
    from webull.trade.trade_client import TradeClient
    api = ApiClient(key, secret, "us")
    token_dir = db.DATA_DIR / ".webull"
    token_dir.mkdir(parents=True, exist_ok=True)
    api.set_token_dir(str(token_dir))
    _state["message"] = "Connecting to Webull… if your phone buzzes, approve it in the Webull app (Messages → OpenAPI Notifications)."
    _client = TradeClient(api)
    return _client


def fetch_orders(range_from: datetime, range_to: datetime) -> list[dict]:
    trade = _trade_client()
    r = trade.account_v2.get_account_list()
    if r.status_code != 200:
        raise RuntimeError(f"Account list failed ({r.status_code}): {r.text[:200]}")
    accounts = r.json()
    accounts = accounts.get("data", accounts) if isinstance(accounts, dict) else accounts
    acct = os.environ.get("WEBULL_ACCOUNT_ID") or accounts[0]["account_id"]

    out, start = [], range_from
    while start < range_to:
        end = min(start + timedelta(days=7), range_to)
        key = None
        while True:
            body = _page(trade, acct, _ts(start), _ts(end), key)
            page = body.get("data", []) if isinstance(body, dict) else body
            for g in page:
                out.extend(g.get("orders", [g]))
            key = body.get("pagination_key") if isinstance(body, dict) else None
            if not key:
                break
        _state["message"] = f"Downloading… through {end.astimezone(NY):%b %d} ({len(out)} orders)"
        start = end
    return out


def _page(trade, acct, start, end, key):
    from webull.core.exception.exceptions import ServerException
    for attempt in range(10):
        time.sleep(3)                       # Webull allows about 2 calls per 2 seconds; stay well under
        try:
            r = trade.order_v3.list_order_history(acct, start_time=start, end_time=end, pagination_key=key)
        except ServerException as e:
            if "TOO_MANY_REQUESTS" not in str(e) and "429" not in str(e):
                raise
            wait = min(15 * (attempt + 1), 90)
            _state["message"] = f"Webull asked us to slow down; waiting {wait}s"
            time.sleep(wait)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Order history failed ({r.status_code}): {r.text[:200]}")
        return r.json()
    raise RuntimeError("Webull kept rate-limiting; try again in a minute")


# ---------------------------------------------------------------- storing

def parse_order(o: dict) -> dict | None:
    """A Webull order -> a broker_orders row, or None if it isn't a filled single-leg option order."""
    if o.get("instrument_type") != "OPTION" or o.get("status") not in ("FILLED", "PARTIAL_FILLED"):
        return None
    qty = int(float(o.get("filled_quantity") or 0))
    if qty <= 0 or not o.get("filled_time_at"):
        return None
    leg = (o.get("legs") or [{}])[0]
    right = (leg.get("option_type") or "")[:1].upper()
    if right not in ("C", "P") or not leg.get("strike_price") or not leg.get("option_expire_date"):
        return None
    side = (o.get("side") or leg.get("side") or "").upper()
    side = "SELL" if side in ("SELL", "SHORT") else "BUY"
    price = o.get("filled_price")
    return {
        "order_id": str(o.get("order_id") or o.get("client_order_id")),
        "underlying": (leg.get("symbol") or o.get("symbol") or "SPY").upper(),
        "right": right,
        "strike": float(leg["strike_price"]),
        "expiry": leg["option_expire_date"],
        "side": side,
        "intent": o.get("position_intent"),
        "qty": qty,
        "price": float(price) if price not in (None, "") else None,
        "filled_at": _iso_utc(o["filled_time_at"]),
        "status": o.get("status"),
        "raw": json.dumps(o),
    }


def raw_row(o: dict) -> dict:
    """Any Webull order -> a webull_orders row. Keeps whatever is there; missing fields stay NULL."""
    leg = (o.get("legs") or [{}])[0]
    right = (leg.get("option_type") or "")[:1].upper() or None
    return {
        "order_id": str(o.get("order_id") or o.get("client_order_id")),
        "client_order_id": o.get("client_order_id"),
        "symbol": (leg.get("symbol") or o.get("symbol") or "").upper() or None,
        "instrument_type": o.get("instrument_type"),
        "option_type": right if right in ("C", "P") else None,
        "strike": _num(leg.get("strike_price")),
        "expiry": leg.get("option_expire_date"),
        "side": o.get("side"),
        "intent": o.get("position_intent"),
        "status": o.get("status"),
        "order_type": o.get("order_type"),
        "time_in_force": o.get("time_in_force"),
        "total_qty": _int(o.get("total_quantity")),
        "filled_qty": _int(o.get("filled_quantity")),
        "filled_price": _num(o.get("filled_price")),
        "limit_price": _num(o.get("limit_price")),
        "stop_price": _num(o.get("stop_price")),
        "trailing_type": o.get("trailing_type"),
        "trailing_step": _num(o.get("trailing_stop_step")),
        "fees": round(sum(_num(f.get("actual_value")) or 0 for f in o.get("fees") or []), 4) if o.get("fees") else None,
        "placed_at": _iso_utc(o["place_time_at"]) if o.get("place_time_at") else None,
        "filled_at": _iso_utc(o["filled_time_at"]) if o.get("filled_time_at") else None,
        "raw": json.dumps(o),
    }


_RAW_COLS = ["order_id", "client_order_id", "symbol", "instrument_type", "option_type", "strike", "expiry", "side",
             "intent", "status", "order_type", "time_in_force", "total_qty", "filled_qty", "filled_price", "limit_price",
             "stop_price", "trailing_type", "trailing_step", "fees", "placed_at", "filled_at", "raw"]
_RAW_SQL = (f"INSERT INTO webull_orders({','.join(_RAW_COLS)}) VALUES ({','.join(':' + c for c in _RAW_COLS)}) "
            f"ON CONFLICT(order_id) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in _RAW_COLS if c != 'order_id')}")


def orders_from_export(data) -> list[dict]:
    """The export file (a list of combo orders, each with "orders") -> a flat list of orders, like fetch_orders."""
    out = []
    for g in data if isinstance(data, list) else data.get("data", []):
        out.extend(g.get("orders", [g]))
    return out


def store_orders(conn, orders: list[dict]) -> int:
    """Keep every order raw; put the filled option orders into broker_orders for grouping. Returns that count."""
    n = 0
    for o in orders:
        if o.get("order_id") or o.get("client_order_id"):
            conn.execute(_RAW_SQL, raw_row(o))
        row = parse_order(o)
        if not row:
            continue
        conn.execute(
            """INSERT INTO broker_orders(order_id, underlying, right, strike, expiry, side, intent, qty, price, filled_at, status, raw)
               VALUES (:order_id,:underlying,:right,:strike,:expiry,:side,:intent,:qty,:price,:filled_at,:status,:raw)
               ON CONFLICT(order_id) DO UPDATE SET qty=excluded.qty, price=excluded.price,
               filled_at=excluded.filled_at, status=excluded.status, raw=excluded.raw""", row)
        n += 1
    return n


# ---------------------------------------------------------------- grouping + matching

def group_positions(fills: list[dict]) -> list[dict]:
    """Fills of one contract, oldest first -> positions (first buy while flat until flat again)."""
    groups, cur, pos = [], None, 0
    for f in fills:
        if f["side"] == "BUY":
            if pos == 0:
                cur = {"fills": [], "orphan": False}
                groups.append(cur)
            pos += f["qty"]
            cur["fills"].append(f)
        else:
            if pos == 0:                 # a sell with nothing open (opened before the synced range)
                groups.append({"fills": [f], "orphan": True})
                continue
            cur["fills"].append(f)
            pos = max(pos - f["qty"], 0)
    for g in groups:
        g["key"] = g["fills"][0]["order_id"]
        g["open_qty"] = sum(f["qty"] if f["side"] == "BUY" else -f["qty"] for f in g["fills"])
    return groups


def rebuild(conn, days: list[str], now: datetime | None = None) -> dict:
    """Group broker fills on these market days into trades and attach them to the journal.

    A position still open after its contract expired gets a $0 SELL leg at 4 PM ET on the expiry day
    (source 'expired'): Webull sends no order when an option expires, so without it the loss never closes.
    """
    now = now or datetime.now(timezone.utc)
    lo, hi = _utc_bounds(days[0], days[-1])
    contracts = conn.execute(
        "SELECT DISTINCT underlying, right, strike, expiry FROM broker_orders WHERE filled_at >= ? AND filled_at < ?",
        (lo, hi)).fetchall()
    created = matched = 0
    for c in contracts:
        fills = [dict(r) for r in conn.execute(
            "SELECT * FROM broker_orders WHERE underlying=? AND right=? AND strike=? AND expiry=? ORDER BY filled_at, order_id",
            tuple(c))]
        for g in group_positions(fills):
            first = g["fills"][0]
            if not (lo <= first["filled_at"] < hi):
                continue
            existing = conn.execute("SELECT id, source FROM trades WHERE broker_key = ?", (g["key"],)).fetchone()
            logged = _find_logged(conn, first) if existing and existing["source"] == "webull" else None
            if logged:
                # The position came in as "not logged", and now the logged entry has arrived (e.g. pulled
                # from the phone). The logged trade takes it over; answers given on the placeholder are kept.
                _take_over(conn, existing["id"], logged, g["key"])
                matched += 1
                tid = logged
            elif existing:
                tid = existing["id"]
            else:
                tid = _find_logged(conn, first)
                if tid:
                    matched += 1
                    conn.execute("UPDATE trades SET broker_key=? WHERE id=?", (g["key"], tid))
                else:
                    created += 1
                    tid = conn.execute(
                        """INSERT INTO trades(day, underlying, right, strike, expiry, source, opened_at, broker_key, note)
                           VALUES (?,?,?,?,?, 'webull', ?, ?, ?)""",
                        (_ny_day(first["filled_at"]), first["underlying"], first["right"], first["strike"],
                         first["expiry"], first["filled_at"], g["key"],
                         "Position was opened before the synced range." if g["orphan"] else None)).lastrowid
            # Broker legs replace hand-logged ones: they carry the real times and prices.
            conn.execute("DELETE FROM legs WHERE trade_id = ?", (tid,))
            conn.executemany("INSERT INTO legs(trade_id, action, qty, price, at, source) VALUES (?,?,?,?,?, 'webull')",
                             [(tid, f["side"], f["qty"], f["price"], f["filled_at"]) for f in g["fills"]])
            closed_at = g["fills"][-1]["filled_at"] if g["open_qty"] <= 0 else None
            expires = _expiry_close(first["expiry"])
            if g["open_qty"] > 0 and now >= _dt(expires):
                conn.execute("INSERT INTO legs(trade_id, action, qty, price, at, source) VALUES (?, 'SELL', ?, 0, ?, 'expired')",
                             (tid, g["open_qty"], expires))
                conn.execute("UPDATE trades SET note = COALESCE(note || ' ', '') || ? WHERE id=? AND COALESCE(note, '') NOT LIKE ?",
                             (EXPIRED_NOTE, tid, f"%{EXPIRED_NOTE}%"))
                closed_at = expires
            conn.execute("UPDATE trades SET opened_at=?, status=?, closed_at=?, broker_checked=1 WHERE id=?",
                         (first["filled_at"], "closed" if closed_at else "open", closed_at, tid))
    conn.execute(f"UPDATE trades SET broker_checked=1 WHERE day IN ({','.join('?' * len(days))})", days)
    return {"created": created, "matched": matched}


JOURNAL_FIELDS = ("setup", "feeling_entry", "feeling_exit", "note", "went_right", "went_wrong")


def _take_over(conn, placeholder: int, logged: int, key: str) -> None:
    old = conn.execute("SELECT * FROM trades WHERE id = ?", (placeholder,)).fetchone()
    conn.execute("DELETE FROM trades WHERE id = ?", (placeholder,))
    sets = ", ".join(f"{f} = COALESCE(NULLIF({f}, ''), ?)" for f in JOURNAL_FIELDS)
    conn.execute(f"UPDATE trades SET broker_key = ?, {sets} WHERE id = ?",
                 (key, *[old[f] for f in JOURNAL_FIELDS], logged))


def _find_logged(conn, first: dict) -> int | None:
    rows = conn.execute(
        """SELECT id, opened_at FROM trades WHERE broker_key IS NULL AND source='manual'
           AND underlying=? AND right=? AND strike=? AND expiry=? AND day=?""",
        (first["underlying"], first["right"], first["strike"], first["expiry"], _ny_day(first["filled_at"]))).fetchall()
    t0 = _dt(first["filled_at"])
    best = None
    for r in rows:
        gap = abs((_dt(r["opened_at"]) - t0).total_seconds()) / 60
        if gap <= MATCH_WINDOW_MIN and (best is None or gap < best[0]):
            best = (gap, r["id"])
    return best[1] if best else None


# ---------------------------------------------------------------- helpers

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ts(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _iso_utc(s: str) -> str:
    return _dt(s).astimezone(timezone.utc).isoformat(timespec="seconds")


def _expiry_close(expiry: str) -> str:
    """4 PM New York on the expiry date, as ISO UTC."""
    t = datetime.fromisoformat(expiry).replace(hour=16, tzinfo=NY)
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _num(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _int(v) -> int | None:
    n = _num(v)
    return int(n) if n is not None else None


def _ny_day(iso: str) -> str:
    return _dt(iso).astimezone(NY).date().isoformat()


def _days(a: datetime, b: datetime) -> list[str]:
    d, out = a.astimezone(NY).date(), []
    last = (b - timedelta(seconds=1)).astimezone(NY).date()
    while d <= last:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _utc_bounds(first_day: str, last_day: str) -> tuple[str, str]:
    lo = datetime.fromisoformat(first_day).replace(tzinfo=NY)
    hi = datetime.fromisoformat(last_day).replace(tzinfo=NY) + timedelta(days=1)
    return (lo.astimezone(timezone.utc).isoformat(timespec="seconds"),
            hi.astimezone(timezone.utc).isoformat(timespec="seconds"))
