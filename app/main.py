"""Trade Tracker: a fast phone journal for SPY option trades.

Serves the site/ folder (the app itself), a small JSON API under /api, and /health.
No login in the app: in UAT and production, Cloudflare Access sits in front.
"""
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import bars, db, quotes, stats, sync

SITE_DIR = Path(__file__).resolve().parent.parent / "site"
NY = ZoneInfo("America/New_York")
FEELINGS = ["Calm", "Confident", "Patient", "FOMO", "Anxious", "Greedy", "Revenge", "Bored", "Tilted"]

@asynccontextmanager
async def lifespan(_app):
    db.init()
    yield


app = FastAPI(title="Trade Tracker", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def market_day() -> str:
    return datetime.now(NY).date().isoformat()


@app.get("/health")
def health() -> dict:
    """Used by Docker, CI and the servers to confirm the app is up."""
    return {"status": "ok"}


# ---------- reading ----------

def _trade_dict(conn, row) -> dict:
    t = dict(row)
    legs = [dict(l) for l in conn.execute(
        "SELECT id, action, qty, price, at, source FROM legs WHERE trade_id = ? ORDER BY at, id", (t["id"],))]
    t["legs"] = legs
    t["open_qty"] = sum(l["qty"] if l["action"] == "BUY" else -l["qty"] for l in legs)
    t["bought_qty"] = sum(l["qty"] for l in legs if l["action"] == "BUY")
    return stats.enrich(t)


def _range(rng: str | None, frm: date | None, to: date | None) -> tuple[date, date]:
    """'today', '7', '30', '90', 'ytd', 'all' or 'custom' (with frm/to) -> inclusive market days."""
    today = datetime.now(NY).date()
    if rng == "custom" and frm:
        return frm, to or today
    if rng == "ytd":
        return date(today.year, 1, 1), today
    if rng == "all":
        return date(2018, 5, 21), today
    if rng and rng.isdigit():
        return today - timedelta(days=int(rng) - 1), today
    return today, today


@app.get("/api/state")
def state(day: str | None = None) -> dict:
    day = day or market_day()
    with db.db() as conn:
        plan = conn.execute("SELECT * FROM day_plans WHERE day = ?", (day,)).fetchone()
        setups = [r["name"] for r in conn.execute(
            "SELECT name FROM setups WHERE active = 1 ORDER BY sort, name")]
        trades = [_trade_dict(conn, r) for r in conn.execute(
            "SELECT * FROM trades WHERE day = ? ORDER BY opened_at DESC, id DESC", (day,))]
    return {
        "day": day,
        "today": market_day(),
        "plan": dict(plan) if plan else None,
        "setups": setups,
        "feelings": FEELINGS,
        "trades": trades,
    }


@app.get("/api/spot")
def spot() -> dict:
    return {"symbol": "SPY", "price": quotes.spot("SPY")}


# ---------- premarket ----------

class DayPlan(BaseModel):
    bias: Literal["bull", "bear", "chop"] | None = None
    premarket_read: str | None = None
    plan: str | None = None


@app.put("/api/day/{day}")
def save_plan(day: date, body: DayPlan) -> dict:
    with db.db() as conn:
        conn.execute(
            """INSERT INTO day_plans(day, bias, premarket_read, plan, updated_at) VALUES (?,?,?,?,?)
               ON CONFLICT(day) DO UPDATE SET bias=excluded.bias, premarket_read=excluded.premarket_read,
               plan=excluded.plan, updated_at=excluded.updated_at""",
            (day.isoformat(), body.bias, body.premarket_read, body.plan, now_utc()),
        )
    return {"ok": True}


# ---------- trades ----------

class NewTrade(BaseModel):
    right: Literal["C", "P"]
    strike: float = Field(gt=0)
    expiry: date
    qty: int = Field(gt=0, le=500)
    setup: str | None = None
    feeling: str | None = None
    price: float | None = Field(default=None, ge=0)
    spot: float | None = None


class Leg(BaseModel):
    qty: int | None = Field(default=None, gt=0, le=500)   # sell: None means close everything
    price: float | None = Field(default=None, ge=0)
    feeling: str | None = None


class TradeEdit(BaseModel):
    setup: str | None = None
    right: Literal["C", "P"] | None = None
    feeling_entry: str | None = None
    feeling_exit: str | None = None
    note: str | None = None
    went_right: str | None = None
    went_wrong: str | None = None


def _get(conn, trade_id: int):
    row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No such trade")
    return row


@app.post("/api/trades")
def open_trade(body: NewTrade) -> dict:
    at = now_utc()
    with db.db() as conn:
        cur = conn.execute(
            """INSERT INTO trades(day, right, strike, expiry, setup, feeling_entry, spot_at_entry, opened_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (market_day(), body.right, body.strike, body.expiry.isoformat(), body.setup, body.feeling, body.spot, at),
        )
        tid = cur.lastrowid
        conn.execute("INSERT INTO legs(trade_id, action, qty, price, at) VALUES (?,?,?,?,?)",
                     (tid, "BUY", body.qty, body.price, at))
        return _trade_dict(conn, _get(conn, tid))


@app.post("/api/trades/{trade_id}/add")
def add_to_trade(trade_id: int, body: Leg) -> dict:
    """Pyramid: buy more of the same contract."""
    if not body.qty:
        raise HTTPException(422, "qty required")
    with db.db() as conn:
        t = _trade_dict(conn, _get(conn, trade_id))
        if t["status"] != "open":
            raise HTTPException(409, "Trade is closed")
        conn.execute("INSERT INTO legs(trade_id, action, qty, price, at) VALUES (?,?,?,?,?)",
                     (trade_id, "BUY", body.qty, body.price, now_utc()))
        return _trade_dict(conn, _get(conn, trade_id))


@app.post("/api/trades/{trade_id}/sell")
def sell(trade_id: int, body: Leg) -> dict:
    """Trim or exit. No qty = sell everything still open, which closes the trade."""
    at = now_utc()
    with db.db() as conn:
        t = _trade_dict(conn, _get(conn, trade_id))
        if t["status"] != "open" or t["open_qty"] <= 0:
            raise HTTPException(409, "Nothing open to sell")
        qty = min(body.qty or t["open_qty"], t["open_qty"])
        conn.execute("INSERT INTO legs(trade_id, action, qty, price, at) VALUES (?,?,?,?,?)",
                     (trade_id, "SELL", qty, body.price, at))
        if qty == t["open_qty"]:
            conn.execute("UPDATE trades SET status='closed', closed_at=?, feeling_exit=COALESCE(?, feeling_exit) WHERE id=?",
                         (at, body.feeling, trade_id))
        return _trade_dict(conn, _get(conn, trade_id))


@app.patch("/api/trades/{trade_id}")
def edit_trade(trade_id: int, body: TradeEdit) -> dict:
    fields = body.model_dump(exclude_unset=True)
    with db.db() as conn:
        _get(conn, trade_id)
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE trades SET {sets} WHERE id = ?", (*fields.values(), trade_id))
        return _trade_dict(conn, _get(conn, trade_id))


@app.delete("/api/trades/{trade_id}")
def delete_trade(trade_id: int) -> dict:
    """Undo a mis-tap."""
    with db.db() as conn:
        _get(conn, trade_id)
        conn.execute("DELETE FROM trades WHERE id = ?", (trade_id,))
    return {"ok": True}


@app.delete("/api/legs/{leg_id}")
def delete_leg(leg_id: int) -> dict:
    """Undo the last add or sell. Reopens the trade if it was closed."""
    with db.db() as conn:
        leg = conn.execute("SELECT * FROM legs WHERE id = ?", (leg_id,)).fetchone()
        if not leg:
            raise HTTPException(404, "No such leg")
        n = conn.execute("SELECT COUNT(*) FROM legs WHERE trade_id = ?", (leg["trade_id"],)).fetchone()[0]
        if n == 1:
            raise HTTPException(409, "That's the entry; delete the trade instead")
        conn.execute("DELETE FROM legs WHERE id = ?", (leg_id,))
        t = _trade_dict(conn, _get(conn, leg["trade_id"]))
        if t["open_qty"] > 0 and t["status"] == "closed":
            conn.execute("UPDATE trades SET status='open', closed_at=NULL WHERE id = ?", (t["id"],))
        elif t["open_qty"] <= 0 and t["status"] == "open":
            conn.execute("UPDATE trades SET status='closed', closed_at=? WHERE id = ?", (now_utc(), t["id"]))
        return _trade_dict(conn, _get(conn, leg["trade_id"]))


# ---------- tickets (every trade, for answering and editing) ----------

@app.get("/api/tickets")
def tickets(range: str = "30", frm: date | None = None, to: date | None = None, show: str = "needs") -> dict:
    a, b = _range(range, frm, to)
    with db.db() as conn:
        rows = [_trade_dict(conn, r) for r in conn.execute(
            "SELECT * FROM trades WHERE day BETWEEN ? AND ? ORDER BY opened_at DESC, id DESC", (a.isoformat(), b.isoformat()))]
        setups = [r["name"] for r in conn.execute("SELECT name FROM setups WHERE active = 1 ORDER BY sort, name")]
    counts = {"all": len(rows), "needs": sum(1 for t in rows if t["needs"]),
              "unlogged": sum(1 for t in rows if "unlogged" in t["needs"]),
              "missing": sum(1 for t in rows if t["not_in_broker"])}
    if show == "needs":
        rows = [t for t in rows if t["needs"]]
    elif show == "unlogged":
        rows = [t for t in rows if "unlogged" in t["needs"]]
    elif show == "missing":
        rows = [t for t in rows if t["not_in_broker"]]
    return {"from": a.isoformat(), "to": b.isoformat(), "counts": counts, "trades": rows,
            "setups": setups, "feelings": FEELINGS}


# ---------- analysis ----------

@app.get("/api/stats")
def get_stats(range: str = "30", frm: date | None = None, to: date | None = None) -> dict:
    a, b = _range(range, frm, to)
    with db.db() as conn:
        rows = [_trade_dict(conn, r) for r in conn.execute(
            "SELECT * FROM trades WHERE day BETWEEN ? AND ? ORDER BY opened_at", (a.isoformat(), b.isoformat()))]
    return {"from": a.isoformat(), "to": b.isoformat(), **stats.summarize(rows)}


# ---------- local-only analysis (option and SPY price bars) ----------
# Switched on by LOCAL_ANALYSIS=1 in the .env of the copy running on Derek's PC. UAT and production
# never set it: there the tab stays hidden and the endpoint answers 404.

def _analysis_on() -> bool:
    return os.environ.get("LOCAL_ANALYSIS", "").strip() == "1"


@app.get("/api/config")
def get_config() -> dict:
    return {"analysis": _analysis_on()}


@app.get("/api/analysis")
def get_analysis(range: str = "30", frm: date | None = None, to: date | None = None) -> dict:
    if not _analysis_on():
        raise HTTPException(404, "Not found")
    a, b = _range(range, frm, to)
    with db.db() as conn:
        rows = []
        for r in conn.execute("SELECT * FROM trades WHERE day BETWEEN ? AND ? ORDER BY opened_at DESC, id DESC",
                              (a.isoformat(), b.isoformat())).fetchall():
            t = _trade_dict(conn, r)
            t["prices"] = bars.trade_prices(conn, t["id"])
            t["review"] = bars.review(t, t["prices"])
            rows.append(t)
    return {"from": a.isoformat(), "to": b.isoformat(), "summary": bars.summarize(rows), "trades": rows}


# ---------- Webull sync ----------

class SyncRequest(BaseModel):
    range: str = "today"
    frm: date | None = None
    to: date | None = None


@app.get("/api/sync")
def sync_status() -> dict:
    return sync.status()


@app.post("/api/sync")
def sync_start(body: SyncRequest) -> dict:
    a, b = _range(body.range, body.frm, body.to)
    start = datetime(a.year, a.month, a.day, tzinfo=NY)
    end = datetime(b.year, b.month, b.day, tzinfo=NY) + timedelta(days=1)
    return sync.start(start, min(end, datetime.now(NY) + timedelta(minutes=1)))


# Everything else is the static site. Add API routes above this line.
app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
