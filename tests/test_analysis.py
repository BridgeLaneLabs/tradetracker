"""The Analysis tab: only on a copy where LOCAL_ANALYSIS=1 (your PC), never on UAT or production."""
from datetime import datetime, timedelta, timezone

from conftest import order

OPT = "SPY261203C00685000"


def minutes(start, closes, highs=None, lows=None):
    t0 = datetime.fromisoformat(f"2026-12-03T{start}:00+00:00")
    out = []
    for i, c in enumerate(closes):
        h = highs[i] if highs else c
        l = lows[i] if lows else c
        out.append({"t": (t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": c, "h": h, "l": l, "c": c})
    return out


def seed(c):
    """One trade: bought 1 at $1.00 at 15:30, sold at $1.50 at 15:40. Option bars 15:00-16:20."""
    with c.db.db() as conn:
        c.sync.store_orders(conn, [order("a1", "BUY", 1, 1.00, "2026-12-03T15:30:00Z"),
                                   order("a2", "SELL", 1, 1.50, "2026-12-03T15:40:00Z")])
        c.sync.rebuild(conn, ["2026-12-03"], now=datetime(2026, 12, 3, 22, tzinfo=timezone.utc))
        closes = [0.80] * 30 + [1.00] * 10 + [1.50] * 15 + [2.00] * 26       # 15:00..16:20
        highs = list(closes); lows = list(closes)
        highs[35] = 1.80                                                      # 15:35 spike while held
        lows[32] = 0.90                                                       # 15:32 dip while held
        from app import bars
        data = {OPT: minutes("15:00", closes, highs, lows), "SPY": minutes("15:00", [600.0] * 81)}
        bars.fetch_missing(conn, lambda s, d: data.get(s, []), today="2026-12-04")


def test_off_by_default(client, monkeypatch):
    monkeypatch.delenv("LOCAL_ANALYSIS", raising=False)
    assert client.get("/api/config").json()["analysis"] is False
    assert client.get("/api/analysis?range=all").status_code == 404


def test_on_locally(client, monkeypatch):
    monkeypatch.setenv("LOCAL_ANALYSIS", "1")
    seed(client)
    assert client.get("/api/config").json()["analysis"] is True
    d = client.get("/api/analysis?range=custom&frm=2026-12-01&to=2026-12-03").json()
    (t,) = d["trades"]
    r = t["review"]
    assert r["high"] == 1.80 and r["low"] == 0.90
    assert r["max_up_pct"] == 80.0 and r["max_down_pct"] == -10.0          # vs your $1.00 entry
    assert r["runup_15_pct"] == 25.0                                       # $0.80 fifteen minutes before -> $1.00 fill
    assert r["after_15_pct"] == 0.0                                        # still $1.50 at 15:55
    assert r["after_30_pct"] == round((2.00 - 1.50) / 1.50 * 100, 1)       # $2.00 by 16:10
    assert r["left_on_table"] == 0.30                                      # high 1.80 - exit 1.50, per share
    assert t["prices"]["entry"]["0"]["spy"] == 600.0
    s = d["summary"]
    assert s["with_bars"] == 1 and s["trades"] == 1


def test_trade_without_bars_is_listed_but_not_summarized(client, monkeypatch):
    monkeypatch.setenv("LOCAL_ANALYSIS", "1")
    with client.db.db() as conn:
        client.sync.store_orders(conn, [order("b1", "BUY", 1, 1.0, "2026-12-03T15:30:00Z"),
                                        order("b2", "SELL", 1, 1.2, "2026-12-03T15:40:00Z")])
        client.sync.rebuild(conn, ["2026-12-03"], now=datetime(2026, 12, 3, 22, tzinfo=timezone.utc))
    d = client.get("/api/analysis?range=custom&frm=2026-12-01&to=2026-12-03").json()
    assert len(d["trades"]) == 1 and d["trades"][0]["review"]["high"] is None
    assert d["summary"]["with_bars"] == 0
