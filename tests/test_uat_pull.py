"""Pulling journal entries (what you logged on the phone) from a copy of UAT's database into the local one."""
import sqlite3
from datetime import datetime, timezone

from conftest import order

AFTER_CLOSE = datetime(2026, 12, 3, 22, tzinfo=timezone.utc)

# UAT runs the first journal release: no broker columns or tables.
UAT_SCHEMA = """
CREATE TABLE day_plans (day TEXT PRIMARY KEY, bias TEXT, premarket_read TEXT, plan TEXT, updated_at TEXT NOT NULL);
CREATE TABLE setups (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, sort INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE trades (id INTEGER PRIMARY KEY, day TEXT NOT NULL, underlying TEXT NOT NULL DEFAULT 'SPY', right TEXT NOT NULL,
  strike REAL NOT NULL, expiry TEXT NOT NULL, setup TEXT, feeling_entry TEXT, feeling_exit TEXT, note TEXT, went_right TEXT,
  went_wrong TEXT, status TEXT NOT NULL DEFAULT 'open', source TEXT NOT NULL DEFAULT 'manual', spot_at_entry REAL,
  opened_at TEXT NOT NULL, closed_at TEXT);
CREATE TABLE legs (id INTEGER PRIMARY KEY, trade_id INTEGER NOT NULL, action TEXT NOT NULL, qty INTEGER NOT NULL, price REAL,
  at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'manual');
"""


def uat_db(tmp_path, trades=(), plans=(), setups=("Breakout", "Reversal")):
    p = tmp_path / "uat.db"
    c = sqlite3.connect(p)
    c.executescript(UAT_SCHEMA)
    c.executemany("INSERT INTO setups(name) VALUES (?)", [(s,) for s in setups])
    for d in plans:
        c.execute("INSERT INTO day_plans VALUES (:day,:bias,:premarket_read,:plan,:updated_at)", d)
    for t in trades:
        legs = t.pop("legs")
        tid = c.execute(f"INSERT INTO trades({','.join(t)}) VALUES ({','.join('?' * len(t))})", list(t.values())).lastrowid
        c.executemany("INSERT INTO legs(trade_id, action, qty, price, at) VALUES (?,?,?,?,?)", [(tid, *l) for l in legs])
    c.commit(); c.close()
    return p


def logged(**kw):
    t = {"day": "2026-12-03", "right": "P", "strike": 731.0, "expiry": "2026-12-03", "setup": "Reversal",
         "feeling_entry": "Calm", "opened_at": "2026-12-03T14:41:50+00:00", "status": "open", "source": "manual",
         "legs": [("BUY", 2, None, "2026-12-03T14:41:50+00:00")]}
    return t | kw


def pull(c, path):
    from app import uat_pull
    with c.db.db() as conn:
        return uat_pull.merge(conn, path, now=AFTER_CLOSE)


def tickets(c):
    return c.get("/api/tickets?range=custom&frm=2026-12-01&to=2026-12-03&show=all").json()["trades"]


def test_pull_brings_logged_trades_plans_and_setups(client, tmp_path):
    p = uat_db(tmp_path, trades=[logged(), logged(strike=732.0, opened_at="2026-12-03T14:55:57+00:00")],
               plans=[{"day": "2026-12-03", "bias": "bear", "premarket_read": "gap down", "plan": "fade pops",
                       "updated_at": "2026-12-03T13:00:43+00:00"}], setups=("Reversal", "Opening drive"))
    r = pull(client, p)
    assert r["trades_new"] == 2 and r["plans"] == 1
    ts = tickets(client)
    assert sorted(t["strike"] for t in ts) == [731.0, 732.0]
    assert all(t["source"] == "manual" and t["setup"] == "Reversal" and t["feeling_entry"] == "Calm" for t in ts)
    with client.db.db() as conn:
        assert conn.execute("SELECT plan FROM day_plans WHERE day='2026-12-03'").fetchone()[0] == "fade pops"
        assert conn.execute("SELECT COUNT(*) FROM setups WHERE name='Opening drive'").fetchone()[0] == 1


def test_pull_again_updates_instead_of_duplicating(client, tmp_path):
    pull(client, uat_db(tmp_path, trades=[logged()]))
    (tmp_path / "uat.db").unlink()
    r = pull(client, uat_db(tmp_path, trades=[logged(went_wrong="sold too early")]))
    assert r["trades_new"] == 0 and r["trades_updated"] == 1
    (t,) = tickets(client)
    assert t["went_wrong"] == "sold too early"


def test_uat_broker_trades_are_ignored(client, tmp_path):
    pull(client, uat_db(tmp_path, trades=[logged(source="webull")]))
    assert tickets(client) == []


def test_logged_trade_matches_local_webull_fills(client, tmp_path):
    # Webull data arrives locally first, so the position starts as a "not logged" ticket ...
    with client.db.db() as conn:
        client.sync.store_orders(conn, [order("w1", "BUY", 2, 1.10, "2026-12-03T14:42:05Z", 731, "PUT"),
                                        order("w2", "SELL", 2, 1.60, "2026-12-03T15:10:00Z", 731, "PUT")])
        client.sync.rebuild(conn, ["2026-12-03"], now=AFTER_CLOSE)
    (t,) = tickets(client)
    assert "unlogged" in t["needs"]
    # ... then the phone entry is pulled: it takes over that position with the real fills.
    pull(client, uat_db(tmp_path, trades=[logged(note="first red candle")]))
    (t,) = tickets(client)
    assert t["source"] == "manual" and t["broker_key"] == "w1" and t["note"] == "first red candle"
    assert t["status"] == "closed" and t["pnl"] == 100.0 and all(l["source"] == "webull" for l in t["legs"])


def test_answers_given_locally_on_a_not_logged_ticket_are_kept(client, tmp_path):
    with client.db.db() as conn:
        client.sync.store_orders(conn, [order("x1", "BUY", 1, 1.0, "2026-12-03T14:42:05Z", 731, "PUT"),
                                        order("x2", "SELL", 1, 1.2, "2026-12-03T15:10:00Z", 731, "PUT")])
        client.sync.rebuild(conn, ["2026-12-03"], now=AFTER_CLOSE)
        conn.execute("UPDATE trades SET went_right='patient'")
    pull(client, uat_db(tmp_path, trades=[logged()]))
    (t,) = tickets(client)
    assert t["went_right"] == "patient" and t["setup"] == "Reversal"
