"""Analysis numbers."""
from app import stats


def trade(pnl, **kw):
    t = {"pnl": pnl, "day": "2026-12-03", "opened_at": "2026-12-03T15:00:00+00:00", "hold_min": 10.0,
         "setup": "Breakout", "feeling_entry": "Calm", "feeling_exit": None, "right": "C", "bought_qty": 2,
         "adds": 0, "source": "manual"}
    return t | kw


def test_overall():
    s = stats.summarize([trade(200), trade(100), trade(-150)])
    o = s["overall"]
    assert o["n"] == 3 and o["net"] == 150 and o["win_rate"] == 66.7
    assert o["avg_win"] == 150 and o["avg_loss"] == -150 and o["profit_factor"] == 2.0


def test_unscored_trades_are_left_out():
    s = stats.summarize([trade(100), trade(None)])
    assert s["count"] == 2 and s["scored"] == 1


def test_breakdowns():
    s = stats.summarize([trade(100, setup="Pullback"), trade(-50, setup=None, feeling_entry="FOMO", adds=2)])
    assert {r["key"] for r in s["setup"]} == {"Pullback", "No setup"}
    assert {r["key"]: r["net"] for r in s["pyramid"]} == {"Single entry": 100, "Pyramided": -50}
    assert s["hour"][0]["key"] == "10–11"          # 15:00 UTC = 10:00 AM New York


def test_daily_curve_is_cumulative():
    s = stats.summarize([trade(100, day="2026-12-01"), trade(-30, day="2026-12-02"), trade(50, day="2026-12-02")])
    assert [d["cum"] for d in s["daily"]] == [100, 120]


def test_enrich_pnl_from_legs():
    t = {"legs": [{"action": "BUY", "qty": 2, "price": 1.0}, {"action": "SELL", "qty": 2, "price": 1.5}],
         "bought_qty": 2, "status": "closed", "source": "webull", "opened_at": "2026-12-03T15:00:00+00:00",
         "closed_at": "2026-12-03T15:12:00+00:00"}
    t = stats.enrich(t)
    assert t["pnl"] == 100.0 and t["pnl_pct"] == 50.0 and t["hold_min"] == 12.0 and "unlogged" in t["needs"]
