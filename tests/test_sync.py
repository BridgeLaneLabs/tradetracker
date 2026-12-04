"""Webull sync: parsing, grouping fills into positions, matching to the log."""
from datetime import datetime, timezone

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


# ---------------------------------------------------------------- expiry

AFTER_CLOSE = datetime(2026, 12, 3, 22, 0, tzinfo=timezone.utc)     # 5 PM ET on expiry day
MIDDAY = datetime(2026, 12, 3, 17, 0, tzinfo=timezone.utc)          # noon ET on expiry day


def run_at(c, orders, now):
    with c.db.db() as conn:
        c.sync.store_orders(conn, orders)
        return c.sync.rebuild(conn, DAY, now=now)


def test_expired_with_no_exit_closes_at_zero(client):
    run_at(client, [order("f1", "BUY", 2, 1.50, "2026-12-03T15:00:00Z"),
                    order("f2", "SELL", 1, 2.00, "2026-12-03T15:30:00Z")], AFTER_CLOSE)
    (t,) = tickets(client).values()
    assert t["status"] == "closed"
    last = t["legs"][-1]
    assert last["action"] == "SELL" and last["qty"] == 1 and last["price"] == 0 and last["source"] == "expired"
    assert t["closed_at"].startswith("2026-12-03T21:00:00")                       # 4 PM ET
    assert t["pnl"] == round((1 * 2.00 - 2 * 1.50) * 100, 2)                      # -$100
    assert "expired" in (t["note"] or "").lower()


def test_open_position_before_expiry_stays_open(client):
    run_at(client, [order("g1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z")], MIDDAY)
    (t,) = tickets(client).values()
    assert t["status"] == "open" and len(t["legs"]) == 1


def test_expiry_close_survives_resync(client):
    orders = [order("h1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z")]
    run_at(client, orders, AFTER_CLOSE)
    run_at(client, orders, AFTER_CLOSE)
    (t,) = tickets(client).values()
    assert t["status"] == "closed" and [l["source"] for l in t["legs"]] == ["webull", "expired"]


def test_flat_position_gets_no_expiry_leg(client):
    run_at(client, [order("i1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z"),
                    order("i2", "SELL", 1, 1.2, "2026-12-03T15:05:00Z")], AFTER_CLOSE)
    (t,) = tickets(client).values()
    assert all(l["source"] == "webull" for l in t["legs"])


# ---------------------------------------------------------------- every order, as Webull sent it

def test_every_order_is_kept_raw(client):
    stop = order("j1", "SELL", 1, 2.45, "2026-12-03T15:20:39.525Z") | {
        "order_type": "STOP_LOSS", "stop_price": "2.50", "time_in_force": "DAY", "total_quantity": "1",
        "place_time_at": "2026-12-03T15:06:22.121Z",
        "fees": [{"type": "SEC_FEE", "actual_value": "0.01"}, {"type": "CLEARING_FEE", "actual_value": "0.03"}]}
    cancelled = order("j2", "BUY", 0, "", "", status="CANCELLED") | {
        "order_type": "LIMIT", "limit_price": "1.10", "total_quantity": "2", "place_time_at": "2026-12-03T15:00:00Z"}
    cancelled.pop("filled_time_at")
    equity = {"order_id": "j3", "symbol": "AMC", "instrument_type": "EQUITY", "status": "FILLED", "side": "SELL",
              "order_type": "MARKET", "total_quantity": "5", "filled_quantity": "5", "filled_price": "3.10",
              "place_time_at": "2026-12-03T15:00:00Z", "filled_time_at": "2026-12-03T15:00:01Z"}
    no_intent = order("j4", "SELL", 1, 1.0, "2026-12-03T16:00:00Z")
    no_intent.pop("position_intent")
    run_at(client, [stop, cancelled, equity, no_intent], AFTER_CLOSE)

    with client.db.db() as conn:
        rows = {r["order_id"]: dict(r) for r in conn.execute("SELECT * FROM webull_orders")}
    assert set(rows) == {"j1", "j2", "j3", "j4"}
    s = rows["j1"]
    assert s["order_type"] == "STOP_LOSS" and s["stop_price"] == 2.50 and s["fees"] == 0.04
    assert s["placed_at"].startswith("2026-12-03T15:06:22") and s["filled_at"].startswith("2026-12-03T15:20:39")
    assert s["option_type"] == "C" and s["strike"] == 685.0 and s["expiry"] == "2026-12-03"
    c = rows["j2"]
    assert c["status"] == "CANCELLED" and c["limit_price"] == 1.10 and c["filled_at"] is None and c["total_qty"] == 2
    e = rows["j3"]
    assert e["symbol"] == "AMC" and e["instrument_type"] == "EQUITY" and e["option_type"] is None
    assert rows["j4"]["intent"] is None
    assert '"order_id": "j1"' in s["raw"]


def test_orders_from_export_flattens_combos(client):
    export = [{"combo_order_id": "x", "combo_type": "NORMAL", "orders": [order("k1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z")]},
              {"combo_order_id": "y", "combo_type": "NORMAL", "orders": [order("k2", "SELL", 1, 1.1, "2026-12-03T15:05:00Z")]}]
    assert [o["order_id"] for o in client.sync.orders_from_export(export)] == ["k1", "k2"]
