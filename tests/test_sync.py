"""Webull sync: parsing, grouping fills into positions, matching to the log."""
from conftest import order

DAY = ["2026-12-02", "2026-12-03"]


def logged(c, at, **kw):
    body = {"right": "C", "strike": 685, "expiry": "2026-12-03", "qty": 2, "setup": "Breakout", "feeling": "Calm"} | kw
    t = c.post("/api/trades", json=body).json()
    with c.db.db() as conn:
        conn.execute("UPDATE trades SET day='2026-12-03', opened_at=? WHERE id=?", (at, t["id"]))
    return t["id"]


def run(c, orders):
    with c.db.db() as conn:
        c.sync.store_orders(conn, orders)
        return c.sync.rebuild(conn, DAY)


def tickets(c):
    return {t["id"]: t for t in c.get("/api/tickets?range=custom&frm=2026-12-01&to=2026-12-03&show=all").json()["trades"]}


def test_parse_skips_non_options_and_unfilled(client):
    p = client.sync.parse_order
    assert p(order("x", "BUY", 1, 1, "2026-12-03T15:00:00.000Z")) is not None
    assert p(order("x", "BUY", 1, 1, "2026-12-03T15:00:00.000Z", status="CANCELLED")) is None
    assert p(order("x", "BUY", 0, 1, "2026-12-03T15:00:00.000Z")) is None
    assert p(order("x", "BUY", 1, 1, "2026-12-03T15:00:00.000Z") | {"instrument_type": "EQUITY"}) is None
    row = p(order("x", "SELL", 3, 1.25, "2026-12-03T15:00:00.000Z", right="PUT", strike=690))
    assert row["right"] == "P" and row["strike"] == 690.0 and row["side"] == "SELL" and row["qty"] == 3


def test_group_pyramid_is_one_position(client):
    rows = [client.sync.parse_order(o) for o in [
        order("1", "BUY", 2, 1.0, "2026-12-03T15:00:00Z"), order("2", "BUY", 2, 1.2, "2026-12-03T15:05:00Z"),
        order("3", "SELL", 2, 1.5, "2026-12-03T15:10:00Z"), order("4", "SELL", 2, 1.6, "2026-12-03T15:15:00Z"),
        order("5", "BUY", 1, 0.8, "2026-12-03T16:00:00Z"), order("6", "SELL", 1, 0.7, "2026-12-03T16:10:00Z")]]
    groups = client.sync.group_positions(rows)
    assert [len(g["fills"]) for g in groups] == [4, 2]
    assert all(g["open_qty"] == 0 for g in groups)


def test_sell_with_nothing_open_is_orphan(client):
    rows = [client.sync.parse_order(order("1", "SELL", 1, 1.0, "2026-12-03T15:00:00Z"))]
    (g,) = client.sync.group_positions(rows)
    assert g["orphan"]


def test_match_logged_trade_and_take_real_prices(client):
    tid = logged(client, "2026-12-03T15:01:00+00:00")
    r = run(client, [order("a1", "BUY", 2, 1.10, "2026-12-03T15:00:05Z"), order("a2", "BUY", 2, 1.30, "2026-12-03T15:10:00Z"),
                     order("a3", "SELL", 4, 1.80, "2026-12-03T15:25:00Z")])
    assert r == {"created": 0, "matched": 1}
    t = tickets(client)[tid]
    assert t["broker_key"] == "a1" and t["setup"] == "Breakout" and t["feeling_entry"] == "Calm"
    assert t["status"] == "closed" and t["bought_qty"] == 4
    assert t["pnl"] == round((4 * 1.80 - (2 * 1.10 + 2 * 1.30)) * 100, 2)    # $240
    assert all(l["source"] == "webull" for l in t["legs"])


def test_unlogged_position_becomes_a_ticket(client):
    r = run(client, [order("b1", "BUY", 3, 2.0, "2026-12-03T17:00:00Z", 690, "PUT"),
                     order("b2", "SELL", 3, 1.5, "2026-12-03T17:30:00Z", 690, "PUT")])
    assert r == {"created": 1, "matched": 0}
    (t,) = tickets(client).values()
    assert t["source"] == "webull" and "unlogged" in t["needs"] and t["pnl"] == -150.0


def test_logged_too_far_from_fill_does_not_match(client):
    tid = logged(client, "2026-12-03T19:00:00+00:00")      # 4 hours after the fill
    r = run(client, [order("c1", "BUY", 2, 1.0, "2026-12-03T15:00:00Z"), order("c2", "SELL", 2, 1.1, "2026-12-03T15:05:00Z")])
    assert r == {"created": 1, "matched": 0}
    assert tickets(client)[tid]["not_in_broker"]


def test_resync_is_idempotent(client):
    orders = [order("d1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z"), order("d2", "SELL", 1, 1.2, "2026-12-03T15:05:00Z")]
    assert run(client, orders) == {"created": 1, "matched": 0}
    assert run(client, orders) == {"created": 0, "matched": 0}
    assert len(tickets(client)) == 1


def test_trades_split_by_market_day_in_new_york(client):
    # 8:30 PM ET on Dec 2 is 01:30 UTC on Dec 3; it belongs to Dec 2.
    run(client, [order("e1", "BUY", 1, 1.0, "2026-12-03T01:30:00Z"), order("e2", "SELL", 1, 1.0, "2026-12-03T01:40:00Z")])
    (t,) = tickets(client).values()
    assert t["day"] == "2026-12-02"


def test_sync_without_keys_reports_error(client, monkeypatch):
    monkeypatch.delenv("WEBULL_APP_KEY", raising=False)
    assert client.get("/api/sync").json()["configured"] is False
