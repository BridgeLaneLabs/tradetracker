"""Price bars: fetch each contract-day once, then measure each trade against the stored minutes."""
from datetime import datetime, timedelta, timezone

from conftest import order

DAY = ["2026-12-03"]
OPT = "SPY261203C00685000"


def bar(t, c, h=None, l=None):
    return {"t": t, "o": c, "h": h if h is not None else c, "l": l if l is not None else c, "c": c, "v": 10, "n": 1, "vw": c}


def minutes(start, closes):
    """Bars every minute from start (UTC 'HH:MM'), closes given in order."""
    t0 = datetime.fromisoformat(f"2026-12-03T{start}:00+00:00")
    return [bar((t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), c) for i, c in enumerate(closes)]


class FakeFetcher:
    def __init__(self, data):
        self.data, self.calls = data, []

    def __call__(self, symbol, day):
        self.calls.append((symbol, day))
        return self.data.get(symbol, [])


def setup_trade(c, orders):
    with c.db.db() as conn:
        c.sync.store_orders(conn, orders)
        c.sync.rebuild(conn, DAY, now=datetime(2026, 12, 3, 22, tzinfo=timezone.utc))


def load(c, data):
    from app import bars
    f = FakeFetcher(data)
    with c.db.db() as conn:
        n = bars.fetch_missing(conn, f, today="2026-12-04")
    return bars, f, n


def prices(c):
    from app import bars
    with c.db.db() as conn:
        (tid,) = [r["id"] for r in conn.execute("SELECT id FROM trades")]
        return bars.trade_prices(conn, tid)


def test_occ_symbol():
    from app import bars
    assert bars.occ_symbol("SPY", "C", 746.0, "2026-06-09") == "SPY260609C00746000"
    assert bars.occ_symbol("QQQ", "P", 512.5, "2026-11-20") == "QQQ261120P00512500"


def test_each_contract_day_fetched_once(client):
    # Two separate trades in the same contract on the same day.
    setup_trade(client, [order("a1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z"), order("a2", "SELL", 1, 1.2, "2026-12-03T15:05:00Z"),
                         order("a3", "BUY", 1, 1.1, "2026-12-03T16:00:00Z"), order("a4", "SELL", 1, 1.3, "2026-12-03T16:05:00Z")])
    _, f, _ = load(client, {OPT: minutes("15:00", [1.0] * 10), "SPY": minutes("15:00", [685.0] * 10)})
    assert sorted(f.calls) == [("SPY", "2026-12-03"), (OPT, "2026-12-03")]
    _, f2, _ = load(client, {})                         # second run: nothing new to fetch
    assert f2.calls == []


def test_today_is_not_fetched_until_it_is_over(client):
    setup_trade(client, [order("t1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z"), order("t2", "SELL", 1, 1.2, "2026-12-03T15:05:00Z")])
    from app import bars
    with client.db.db() as conn:
        assert bars.wanted(conn, today="2026-12-03") == []
        assert len(bars.wanted(conn, today="2026-12-04")) == 2


def test_empty_day_is_remembered(client):
    setup_trade(client, [order("b1", "BUY", 1, 1.0, "2026-12-03T15:00:00Z"), order("b2", "SELL", 1, 1.2, "2026-12-03T15:05:00Z")])
    load(client, {})                                     # Alpaca had nothing
    _, f, _ = load(client, {})
    assert f.calls == []


def test_high_and_low_while_held(client):
    # Bought 15:00:30, sold 15:04:10. Bars 15:00..15:04 count as held; 15:05 is after.
    setup_trade(client, [order("c1", "BUY", 1, 1.00, "2026-12-03T15:00:30Z"), order("c2", "SELL", 1, 1.50, "2026-12-03T15:04:10Z")])
    opt = minutes("14:59", [0.5]) + [bar("2026-12-03T15:00:00Z", 1.0, 1.05, 0.95), bar("2026-12-03T15:01:00Z", 0.9, 0.92, 0.80),
                                     bar("2026-12-03T15:02:00Z", 1.4, 1.90, 1.30), bar("2026-12-03T15:04:00Z", 1.5, 1.55, 1.45),
                                     bar("2026-12-03T15:05:00Z", 3.0, 3.00, 0.10)]
    load(client, {OPT: opt, "SPY": []})
    held = prices(client)["held"]
    assert held["high"] == 1.90 and held["high_at"].startswith("2026-12-03T15:02")
    assert held["low"] == 0.80 and held["low_at"].startswith("2026-12-03T15:01")


def test_prices_around_entry_and_exit(client):
    # Entry 15:30:20, exit 15:45:00. Option bars every minute 14:50..16:30, close = minutes since 14:50 / 100.
    setup_trade(client, [order("d1", "BUY", 1, 0.40, "2026-12-03T15:30:20Z"), order("d2", "SELL", 1, 0.55, "2026-12-03T15:45:00Z")])
    opt = minutes("14:50", [i / 100 for i in range(101)])
    spy = minutes("14:50", [600 + i for i in range(101)])
    load(client, {OPT: opt, "SPY": spy})
    p = prices(client)
    # Price at T = close of the last bar that finished by T (no peeking into the minute).
    # entry-30 = 15:00:20 -> last finished bar 14:59 -> 9 min after 14:50
    assert p["entry"]["-30"]["option"] == 0.09 and p["entry"]["-30"]["spy"] == 609
    assert p["entry"]["-15"]["option"] == 0.24
    assert p["entry"]["0"]["spy"] == 639                 # spot when you bought (15:29 bar)
    assert p["exit"]["0"]["option"] == 0.54              # 15:44 bar
    assert p["exit"]["+15"]["option"] == 0.69 and p["exit"]["+30"]["option"] == 0.84
    assert p["entry"]["+15"]["option"] == 0.54 and p["exit"]["-15"]["option"] == 0.39
    assert p["entry"]["-30"]["stale_min"] == 0


def test_stale_and_missing_points(client):
    setup_trade(client, [order("e1", "BUY", 1, 1.0, "2026-12-03T15:30:00Z"), order("e2", "SELL", 1, 1.2, "2026-12-03T15:40:00Z")])
    opt = [bar("2026-12-03T15:20:00Z", 0.7)]            # nothing trades again after 15:20
    load(client, {OPT: opt, "SPY": []})
    p = prices(client)
    assert p["entry"]["-30"]["option"] is None           # 15:00, before any bar
    assert p["entry"]["0"]["option"] == 0.7 and p["entry"]["0"]["stale_min"] == 9
    assert p["exit"]["+30"]["stale_min"] == 49


def test_expired_trade_held_until_close(client):
    setup_trade(client, [order("f1", "BUY", 1, 1.0, "2026-12-03T20:30:00Z")])     # 3:30 PM ET, never sold
    load(client, {OPT: minutes("20:30", [1.0, 0.5, 2.0] + [0.01] * 27), "SPY": []})
    held = prices(client)["held"]
    assert held["high"] == 2.0 and held["low"] == 0.01
