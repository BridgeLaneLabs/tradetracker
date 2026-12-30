"""Bring what you logged on the phone (UAT) into the local database.

UAT is the mobile tool for capturing trades as they happen: morning plans, entries, setup, feelings, notes.
The local database holds the data (Webull orders, price bars). This copies only the journal side down:
  day_plans   replaced by UAT's
  setups      names UAT has that the PC doesn't
  trades      the ones you logged by hand (source 'manual'), keyed by their UAT id, with their legs
Anything UAT got from Webull is ignored. Nothing is ever sent back up.

Pulled trades are then matched to local Webull fills, for the days the PC has Webull data for.
A field filled in on the PC is not wiped by an empty field on UAT.
"""
import sqlite3
from datetime import datetime

from . import sync

FIELDS = ("setup", "feeling_entry", "feeling_exit", "note", "went_right", "went_wrong", "spot_at_entry")


def merge(conn, uat_path, now: datetime | None = None) -> dict:
    # immutable: the copy may sit on a read-only folder, and SQLite must not try to create WAL files next to it.
    uat = sqlite3.connect(f"file:{uat_path}?mode=ro&immutable=1", uri=True)
    uat.row_factory = sqlite3.Row
    try:
        plans = [dict(r) for r in uat.execute("SELECT day, bias, premarket_read, plan, updated_at FROM day_plans")]
        setups = [r["name"] for r in uat.execute("SELECT name FROM setups WHERE active = 1 ORDER BY sort, id")]
        trades = [dict(r) for r in uat.execute("SELECT * FROM trades WHERE source = 'manual' ORDER BY id")]
        legs = {}
        for r in uat.execute("SELECT trade_id, action, qty, price, at FROM legs ORDER BY at, id"):
            legs.setdefault(r["trade_id"], []).append(dict(r))
    finally:
        uat.close()

    conn.executemany("""INSERT INTO day_plans(day, bias, premarket_read, plan, updated_at)
                        VALUES (:day,:bias,:premarket_read,:plan,:updated_at)
                        ON CONFLICT(day) DO UPDATE SET bias=excluded.bias, premarket_read=excluded.premarket_read,
                        plan=excluded.plan, updated_at=excluded.updated_at""", plans)

    top = conn.execute("SELECT COALESCE(MAX(sort), 0) FROM setups").fetchone()[0]
    for i, name in enumerate(setups, 1):
        conn.execute("INSERT OR IGNORE INTO setups(name, sort) VALUES (?, ?)", (name, top + i))

    new = updated = 0
    days = set()
    for t in trades:
        days.add(t["day"])
        mine = conn.execute("SELECT id, broker_key FROM trades WHERE uat_id = ?", (t["id"],)).fetchone()
        if mine:
            updated += 1
            tid = mine["id"]
            sets = ", ".join(f"{f} = COALESCE(?, {f})" for f in FIELDS)
            conn.execute(f"UPDATE trades SET {sets} WHERE id = ?", (*[_blank_none(t.get(f)) for f in FIELDS], tid))
            if mine["broker_key"]:
                continue                      # already has the real fills; keep them
            conn.execute("UPDATE trades SET status=?, opened_at=?, closed_at=? WHERE id=?",
                         (t["status"], t["opened_at"], t["closed_at"], tid))
            conn.execute("DELETE FROM legs WHERE trade_id = ?", (tid,))
        else:
            new += 1
            tid = conn.execute(
                f"""INSERT INTO trades(day, underlying, right, strike, expiry, status, source, opened_at, closed_at, uat_id,
                    {', '.join(FIELDS)}) VALUES (?,?,?,?,?,?, 'manual', ?,?,?, {', '.join('?' * len(FIELDS))})""",
                (t["day"], t.get("underlying") or "SPY", t["right"], t["strike"], t["expiry"], t["status"],
                 t["opened_at"], t["closed_at"], t["id"], *[t.get(f) for f in FIELDS])).lastrowid
        conn.executemany("INSERT INTO legs(trade_id, action, qty, price, at, source) VALUES (?,?,?,?,?, 'manual')",
                         [(tid, l["action"], l["qty"], l["price"], l["at"]) for l in legs.get(t["id"], [])])

    # Match only on days the PC has Webull data for; otherwise trades would wrongly show "not in Webull".
    covered = [d for d in sorted(days) if _has_broker_data(conn, d)]
    matched = 0
    for d in covered:
        matched += sync.rebuild(conn, [d], now=now)["matched"]
    return {"plans": len(plans), "trades_new": new, "trades_updated": updated, "matched": matched,
            "days_waiting_for_webull": sorted(days - set(covered))}


def _has_broker_data(conn, day: str) -> bool:
    lo, hi = sync._utc_bounds(day, day)
    return conn.execute("SELECT 1 FROM broker_orders WHERE filled_at >= ? AND filled_at < ? LIMIT 1", (lo, hi)).fetchone() is not None


def _blank_none(v):
    return None if v in (None, "") else v
