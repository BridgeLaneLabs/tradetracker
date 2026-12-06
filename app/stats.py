"""Numbers for the Analysis page, computed from closed trades that have prices on every leg."""
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
MULT = 100          # option contract multiplier


def enrich(t: dict) -> dict:
    """Add P&L, hold time and the 'needs answers' flags to a trade dict that already has legs."""
    legs = t["legs"]
    priced = legs and all(l["price"] is not None for l in legs)
    buys = [l for l in legs if l["action"] == "BUY"]
    sells = [l for l in legs if l["action"] == "SELL"]
    cost = sum(l["qty"] * (l["price"] or 0) for l in buys)
    proceeds = sum(l["qty"] * (l["price"] or 0) for l in sells)
    t["avg_in"] = round(cost / t["bought_qty"], 2) if priced and t["bought_qty"] else None
    sold = sum(l["qty"] for l in sells)
    t["avg_out"] = round(proceeds / sold, 2) if priced and sold else None
    t["pnl"] = round((proceeds - cost) * MULT, 2) if priced and t["status"] == "closed" else None
    t["pnl_pct"] = round((proceeds - cost) / cost * 100, 1) if t["pnl"] is not None and cost else None
    t["hold_min"] = None
    if t.get("closed_at") and t.get("opened_at"):
        t["hold_min"] = round((_dt(t["closed_at"]) - _dt(t["opened_at"])).total_seconds() / 60, 1)
    t["adds"] = max(len(buys) - 1, 0)
    t["needs"] = [k for k, ok in (
        ("unlogged", t["source"] != "webull"),
        ("setup", bool(t.get("setup"))),
        ("feeling", bool(t.get("feeling_entry"))),
        ("review", t["status"] != "closed" or bool(t.get("went_right") or t.get("went_wrong"))),
    ) if not ok]
    t["not_in_broker"] = bool(t.get("broker_checked")) and not t.get("broker_key")
    return t


def summarize(trades: list[dict]) -> dict:
    done = [t for t in trades if t["pnl"] is not None]
    out = {"count": len(trades), "scored": len(done), "overall": _bucket(done)}

    def by(label, keyfn, order=None):
        groups = defaultdict(list)
        for t in done:
            groups[keyfn(t)].append(t)
        rows = [{"key": k, **_bucket(v)} for k, v in groups.items()]
        if order:
            rows.sort(key=lambda r: order.index(r["key"]) if r["key"] in order else 99)
        else:
            rows.sort(key=lambda r: -r["n"])
        out[label] = rows

    by("setup", lambda t: t.get("setup") or "No setup")
    by("feeling", lambda t: t.get("feeling_entry") or "Not logged")
    by("exit_feeling", lambda t: t.get("feeling_exit") or "Not logged")
    hours = ["9:30–10", "10–11", "11–12", "12–1", "1–2", "2–3", "3–4", "Other"]
    by("hour", lambda t: _hour_bucket(t["opened_at"]), hours)
    days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
    by("weekday", lambda t: _dt(t["opened_at"]).astimezone(NY).strftime("%a"), days)
    holds = ["< 5 min", "5–15 min", "15–30 min", "30–60 min", "1 hr +"]
    by("hold", lambda t: _hold_bucket(t["hold_min"]), holds)
    by("size", lambda t: _size_bucket(t["bought_qty"]), ["1", "2", "3–4", "5–9", "10+"])
    by("pyramid", lambda t: "Pyramided" if t["adds"] else "Single entry", ["Single entry", "Pyramided"])
    by("right", lambda t: "Calls" if t["right"] == "C" else "Puts", ["Calls", "Puts"])
    by("logged", lambda t: "Logged live" if t["source"] != "webull" else "Not logged", ["Logged live", "Not logged"])

    # Breakdowns that need no typing: they work on the whole Webull backfill.
    by("underlying", lambda t: t.get("underlying") or "SPY")
    by("dte", _dte_bucket, ["0DTE", "1DTE", "2–5 DTE", "6+ DTE", "Unknown"])
    by("exit", lambda t: "Rode to expiry" if any(l.get("source") == "expired" for l in t.get("legs") or []) else "Sold",
       ["Sold", "Rode to expiry"])
    nth, after = _day_order(done)
    by("nth", lambda t: nth[id(t)], ["1st", "2nd", "3rd", "4th +"])
    by("after", lambda t: after[id(t)], ["First of the day", "After a win", "After a loss"])

    # Daily P&L curve
    daily = defaultdict(float)
    for t in done:
        daily[t["day"]] += t["pnl"]
    run, curve = 0.0, []
    for d in sorted(daily):
        run += daily[d]
        curve.append({"day": d, "pnl": round(daily[d], 2), "cum": round(run, 2)})
    out["daily"] = curve
    return out


def _bucket(ts: list[dict]) -> dict:
    wins = [t["pnl"] for t in ts if t["pnl"] > 0]
    losses = [t["pnl"] for t in ts if t["pnl"] <= 0]
    gross_loss = -sum(losses)
    return {
        "n": len(ts),
        "net": round(sum(t["pnl"] for t in ts), 2),
        "win_rate": round(len(wins) / len(ts) * 100, 1) if ts else None,
        "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(sum(wins) / gross_loss, 2) if gross_loss else None,
        "avg_hold": round(sum(t["hold_min"] or 0 for t in ts) / len(ts), 1) if ts else None,
    }


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _dte_bucket(t: dict) -> str:
    """Calendar days from the trade's day to the contract's expiry."""
    if not t.get("expiry") or not t.get("day"):
        return "Unknown"
    n = (datetime.fromisoformat(t["expiry"]).date() - datetime.fromisoformat(t["day"]).date()).days
    return "0DTE" if n <= 0 else "1DTE" if n == 1 else "2–5 DTE" if n <= 5 else "6+ DTE"


def _day_order(ts: list[dict]) -> tuple[dict, dict]:
    """For each trade: its number within the day, and whether the trade before it that day won or lost."""
    by_day = defaultdict(list)
    for t in ts:
        by_day[t["day"]].append(t)
    nth, after = {}, {}
    for day in by_day.values():
        day.sort(key=lambda t: t["opened_at"])
        for i, t in enumerate(day):
            nth[id(t)] = ("1st", "2nd", "3rd")[i] if i < 3 else "4th +"
            after[id(t)] = "First of the day" if i == 0 else "After a win" if day[i - 1]["pnl"] > 0 else "After a loss"
    return nth, after


def _hour_bucket(iso: str) -> str:
    d = _dt(iso).astimezone(NY)
    m = d.hour * 60 + d.minute
    for lo, hi, name in ((570, 600, "9:30–10"), (600, 660, "10–11"), (660, 720, "11–12"), (720, 780, "12–1"),
                         (780, 840, "1–2"), (840, 900, "2–3"), (900, 960, "3–4")):
        if lo <= m < hi:
            return name
    return "Other"


def _hold_bucket(m) -> str:
    if m is None:
        return "1 hr +"
    return "< 5 min" if m < 5 else "5–15 min" if m < 15 else "15–30 min" if m < 30 else "30–60 min" if m < 60 else "1 hr +"


def _size_bucket(q: int) -> str:
    return "1" if q <= 1 else "2" if q == 2 else "3–4" if q <= 4 else "5–9" if q <= 9 else "10+"
