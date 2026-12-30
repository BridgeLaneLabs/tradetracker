"""1-minute price bars from Alpaca: the option you traded and SPY, for the day(s) you held it.

Each (symbol, market day) is fetched once and kept in `bars`; `bar_fetches` remembers what was asked for,
even when Alpaca had nothing. Trades are then measured against the stored minutes:

  held   high and low of the option while you held it (bars that overlap the time you held it)
  entry / exit   option, SPY and underlying prices 30 and 15 minutes before, at, and 15 and 30 minutes after

"Price at T" is the close of the last bar that had finished by T, so it never peeks into the minute.
Bars only exist for minutes with trades; stale_min says how old that price was.
Needs ALPACA_API_KEY / ALPACA_API_SECRET (a free Alpaca account is enough; history goes back to early 2024).
"""
import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
OFFSETS = {"-30": -30, "-15": -15, "0": 0, "+15": 15, "+30": 30}
DATA_URL = "https://data.alpaca.markets"
STALE_AFTER_MIN = 2            # a point older than this is shown as stale


def occ_symbol(underlying: str, right: str, strike: float, expiry: str) -> str:
    """SPY, C, 746, 2026-06-09 -> SPY260609C00746000 (the OCC name Alpaca uses)."""
    d = datetime.fromisoformat(expiry)
    return f"{underlying.upper()}{d:%y%m%d}{right.upper()}{round(strike * 1000):08d}"


# ---------------------------------------------------------------- fetching

def _first_open_day() -> str:
    """The first market day whose bars may still be incomplete: today, until 5 PM New York."""
    now = datetime.now(NY)
    return (now.date() + timedelta(days=1 if now.hour >= 17 else 0)).isoformat()


def wanted(conn, today: str | None = None) -> list[tuple[str, str]]:
    """Every (symbol, day) the trades need: the option, SPY, and the underlying, each day it was held.

    Days from `today` on are left out: their bars aren't complete yet, and a fetched day is never fetched again.
    """
    today = today or _first_open_day()
    want = set()
    for t in conn.execute("SELECT underlying, right, strike, expiry, opened_at, closed_at FROM trades"):
        first = _ny(t["opened_at"]).date()
        last = _ny(t["closed_at"]).date() if t["closed_at"] else datetime.fromisoformat(t["expiry"]).date()
        d = first
        while d <= last and d.isoformat() < today:
            for s in {occ_symbol(t["underlying"], t["right"], t["strike"], t["expiry"]), "SPY", t["underlying"].upper()}:
                want.add((s, d.isoformat()))
            d += timedelta(days=1)
    have = {(r["symbol"], r["day"]) for r in conn.execute("SELECT symbol, day FROM bar_fetches")}
    return sorted(want - have)


def fetch_missing(conn, fetch=None, progress=None, today: str | None = None) -> int:
    """Fetch every finished (symbol, day) not fetched yet. Returns how many were fetched."""
    todo = wanted(conn, today)
    if not todo:
        return 0
    fetch = fetch or alpaca_fetcher()
    for i, (symbol, day) in enumerate(todo, 1):
        rows = fetch(symbol, day)
        conn.executemany(
            """INSERT OR REPLACE INTO bars(symbol, t, o, h, l, c, v, n, vw) VALUES (?,?,?,?,?,?,?,?,?)""",
            [(symbol, _iso(b["t"]), b["o"], b["h"], b["l"], b["c"], b.get("v"), b.get("n"), b.get("vw")) for b in rows])
        conn.execute("INSERT OR REPLACE INTO bar_fetches(symbol, day, bars, fetched_at) VALUES (?,?,?,?)",
                     (symbol, day, len(rows), datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
        if progress:
            progress(i, len(todo), symbol, day, len(rows))
    return len(todo)


def alpaca_fetcher():
    """A fetch(symbol, day) that asks Alpaca for that day's 1-minute bars, 9:00 AM to 4:30 PM New York."""
    import httpx
    key, secret = os.environ.get("ALPACA_API_KEY", "").strip(), os.environ.get("ALPACA_API_SECRET", "").strip()
    if not key or not secret:
        raise RuntimeError("ALPACA_API_KEY / ALPACA_API_SECRET are not set in .env")
    client = httpx.Client(base_url=DATA_URL, timeout=30,
                          headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})

    def fetch(symbol: str, day: str) -> list[dict]:
        d = datetime.fromisoformat(day)
        start = d.replace(hour=9, tzinfo=NY).astimezone(timezone.utc)
        end = d.replace(hour=16, minute=30, tzinfo=NY).astimezone(timezone.utc)
        is_option = len(symbol) > 10
        path = "/v1beta1/options/bars" if is_option else f"/v2/stocks/{symbol}/bars"
        params = {"timeframe": "1Min", "start": start.isoformat(), "end": end.isoformat(), "limit": 10000}
        if is_option:
            params["symbols"] = symbol
        else:
            params["feed"] = "sip"
        out, token = [], None
        while True:
            for attempt in range(6):
                time.sleep(0.35)                 # free plan: 200 calls a minute
                r = client.get(path, params=params | ({"page_token": token} if token else {}))
                if r.status_code != 429:
                    break
                time.sleep(10 * (attempt + 1))
            if r.status_code != 200:
                raise RuntimeError(f"Alpaca {symbol} {day}: {r.status_code} {r.text[:200]}")
            body = r.json()
            got = body.get("bars") or []
            out.extend(got.get(symbol, []) if isinstance(got, dict) else got)
            token = body.get("next_page_token")
            if not token:
                return out

    return fetch


# ---------------------------------------------------------------- measuring a trade

def trade_prices(conn, trade_id: int) -> dict | None:
    t = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if not t:
        return None
    opt = occ_symbol(t["underlying"], t["right"], t["strike"], t["expiry"])
    opened = _dt(t["opened_at"])
    closed = _dt(t["closed_at"]) if t["closed_at"] else None
    # Wide enough for a stale price far before entry; a trading day is shorter than this.
    lo, hi = opened - timedelta(hours=12), (closed or opened) + timedelta(minutes=31)
    series = {"option": _series(conn, opt, lo, hi), "spy": _series(conn, "SPY", lo, hi),
              "underlying": _series(conn, t["underlying"].upper(), lo, hi)}

    def points(at):
        return {k: _point(series, at + timedelta(minutes=m)) for k, m in OFFSETS.items()}

    return {
        "symbol": opt,
        "held": _held(series["option"], opened, closed or opened),
        "entry": points(opened),
        "exit": points(closed) if closed else None,
    }


def review(t: dict, p: dict | None) -> dict:
    """The headline numbers for one trade, from its enriched dict (avg_in/avg_out) and trade_prices().

    Percentages are of the option price: what it did before you bought, while you held, and after you sold.
    left_on_table is per share (x100 per contract): the high while held minus your average exit.
    """
    held = (p or {}).get("held") or {}
    hi, lo = held.get("high"), held.get("low")
    entry, exit_ = (p or {}).get("entry") or {}, (p or {}).get("exit") or {}
    a_in, a_out = t.get("avg_in"), t.get("avg_out")

    def chg(frm, to):
        return round((to - frm) / frm * 100, 1) if frm and to is not None else None

    def opt(points, k):
        return (points.get(k) or {}).get("option")

    return {
        "high": hi, "high_at": held.get("high_at"), "low": lo, "low_at": held.get("low_at"),
        "max_up_pct": chg(a_in, hi), "max_down_pct": chg(a_in, lo),
        "runup_30_pct": chg(opt(entry, "-30"), a_in), "runup_15_pct": chg(opt(entry, "-15"), a_in),
        "after_15_pct": chg(a_out, opt(exit_, "+15")), "after_30_pct": chg(a_out, opt(exit_, "+30")),
        "left_on_table": round(hi - a_out, 2) if hi is not None and a_out is not None else None,
    }


def summarize(rows: list[dict]) -> dict:
    """Averages over trades that have bars."""
    have = [r["review"] for r in rows if r["review"]["high"] is not None]

    def avg(k):
        v = [x[k] for x in have if x[k] is not None]
        return round(sum(v) / len(v), 1) if v else None

    def share(k, test):
        v = [x[k] for x in have if x[k] is not None]
        return round(sum(1 for x in v if test(x)) / len(v) * 100) if v else None

    return {
        "trades": len(rows), "with_bars": len(have),
        "avg_runup_15_pct": avg("runup_15_pct"), "avg_runup_30_pct": avg("runup_30_pct"),
        "avg_max_up_pct": avg("max_up_pct"), "avg_max_down_pct": avg("max_down_pct"),
        "avg_after_15_pct": avg("after_15_pct"), "avg_after_30_pct": avg("after_30_pct"),
        "kept_going_30_pct": share("after_30_pct", lambda x: x > 0),       # % of exits where it was higher 30 min later
        "chased_15_pct": share("runup_15_pct", lambda x: x >= 20),          # % of entries after a 20%+ run in 15 min
    }


def _held(bars, a, b):
    inside = [x for x in bars if x["t"] < b and x["t"] + timedelta(minutes=1) > a]
    if not inside:
        return {"high": None, "high_at": None, "low": None, "low_at": None, "bars": 0}
    hi = max(inside, key=lambda x: x["h"])
    lo = min(inside, key=lambda x: x["l"])
    return {"high": hi["h"], "high_at": _out(hi["t"]), "low": lo["l"], "low_at": _out(lo["t"]), "bars": len(inside)}


def _point(series, at):
    p = {"at": _out(at)}
    for name, bars in series.items():
        done = [x for x in bars if x["t"] + timedelta(minutes=1) <= at]
        last = done[-1] if done else None
        p[name] = last["c"] if last else None
        if name == "option":
            p["stale_min"] = int((at - last["t"] - timedelta(minutes=1)).total_seconds() // 60) if last else None
            p["stale"] = p["stale_min"] is not None and p["stale_min"] > STALE_AFTER_MIN
    return p


def _series(conn, symbol, lo: datetime, hi: datetime):
    """Bars for symbol between lo and hi. Times are stored as ISO UTC, so they compare as text."""
    return [{"t": _dt(r["t"]), "h": r["h"], "l": r["l"], "c": r["c"]}
            for r in conn.execute("SELECT t, h, l, c FROM bars WHERE symbol = ? AND t >= ? AND t <= ? ORDER BY t",
                                  (symbol, _out(lo), _out(hi)))]


# ---------------------------------------------------------------- helpers

def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _ny(s: str) -> datetime:
    return _dt(s).astimezone(NY)


def _iso(s: str) -> str:
    return _dt(s).astimezone(timezone.utc).isoformat(timespec="seconds")


def _out(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")
