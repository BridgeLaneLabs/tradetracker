"""The trade journal API: open, add, trim, close, undo, edit, plan the day.

Each test gets its own empty database in a temporary folder, so tests never
touch real trades and never affect each other. The SPY price lookup is replaced
with a fake so the tests never depend on Yahoo or the internet.
"""
import pytest
from fastapi.testclient import TestClient

from app import db, main, quotes


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    with TestClient(main.app) as c:  # "with" runs startup, which creates the tables
        yield c


def open_trade(client, **over):
    body = {"right": "C", "strike": 600, "expiry": "2026-12-19", "qty": 2, "price": 1.25,
            "setup": "Breakout", "feeling": "Calm", "spot": 599.5, **over}
    r = client.post("/api/trades", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_health_is_ok(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_app_page_loads(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<html" in r.text.lower()


def test_new_database_has_default_setups_and_no_trades(client):
    s = client.get("/api/state").json()
    assert s["setups"][0] == "Breakout"
    assert "Other" in s["setups"]
    assert s["trades"] == []
    assert s["plan"] is None
    assert "FOMO" in s["feelings"]


def test_opening_a_trade(client):
    t = open_trade(client)
    assert t["status"] == "open"
    assert t["open_qty"] == 2 and t["bought_qty"] == 2
    assert [l["action"] for l in t["legs"]] == ["BUY"]
    assert client.get("/api/state").json()["trades"][0]["id"] == t["id"]


def test_add_then_trim_then_close(client):
    t = open_trade(client, qty=2)
    t = client.post(f"/api/trades/{t['id']}/add", json={"qty": 3, "price": 1.1}).json()
    assert t["open_qty"] == 5 and t["bought_qty"] == 5

    t = client.post(f"/api/trades/{t['id']}/sell", json={"qty": 2, "price": 1.6}).json()
    assert t["open_qty"] == 3 and t["status"] == "open"

    t = client.post(f"/api/trades/{t['id']}/sell", json={"price": 1.8, "feeling": "Confident"}).json()
    assert t["open_qty"] == 0
    assert t["status"] == "closed" and t["closed_at"]
    assert t["feeling_exit"] == "Confident"


def test_selling_more_than_open_only_sells_whats_open(client):
    t = open_trade(client, qty=2)
    t = client.post(f"/api/trades/{t['id']}/sell", json={"qty": 10}).json()
    assert t["legs"][-1]["qty"] == 2
    assert t["status"] == "closed"


def test_cannot_sell_or_add_to_a_closed_trade(client):
    t = open_trade(client)
    client.post(f"/api/trades/{t['id']}/sell", json={})
    assert client.post(f"/api/trades/{t['id']}/sell", json={}).status_code == 409
    assert client.post(f"/api/trades/{t['id']}/add", json={"qty": 1}).status_code == 409


def test_add_needs_a_quantity(client):
    t = open_trade(client)
    assert client.post(f"/api/trades/{t['id']}/add", json={}).status_code == 422


def test_undoing_the_closing_sell_reopens_the_trade(client):
    t = open_trade(client, qty=2)
    t = client.post(f"/api/trades/{t['id']}/sell", json={}).json()
    assert t["status"] == "closed"
    t = client.delete(f"/api/legs/{t['legs'][-1]['id']}").json()
    assert t["status"] == "open" and t["closed_at"] is None
    assert t["open_qty"] == 2


def test_cannot_undo_the_entry_leg(client):
    t = open_trade(client)
    assert client.delete(f"/api/legs/{t['legs'][0]['id']}").status_code == 409


def test_deleting_a_trade_removes_it_and_its_legs(client):
    t = open_trade(client)
    assert client.delete(f"/api/trades/{t['id']}").json() == {"ok": True}
    assert client.get("/api/state").json()["trades"] == []
    assert client.delete(f"/api/legs/{t['legs'][0]['id']}").status_code == 404


def test_editing_notes(client):
    t = open_trade(client)
    t = client.patch(f"/api/trades/{t['id']}", json={"note": "chased it", "went_wrong": "entry late"}).json()
    assert t["note"] == "chased it" and t["went_wrong"] == "entry late"
    assert t["setup"] == "Breakout"  # fields not sent are left alone


@pytest.mark.parametrize("path, method", [
    ("/api/trades/999/sell", "post"), ("/api/trades/999/add", "post"),
    ("/api/trades/999", "patch"), ("/api/trades/999", "delete"), ("/api/legs/999", "delete"),
])
def test_missing_trade_is_404(client, path, method):
    body = {"qty": 1} if method in ("post", "patch") else None
    r = client.request(method.upper(), path, json=body)
    assert r.status_code == 404


@pytest.mark.parametrize("bad", [
    {"right": "X"}, {"strike": 0}, {"qty": 0}, {"qty": 501}, {"price": -1}, {"expiry": "not-a-date"},
])
def test_bad_trade_input_is_rejected(client, bad):
    body = {"right": "C", "strike": 600, "expiry": "2026-12-19", "qty": 1, **bad}
    assert client.post("/api/trades", json=body).status_code == 422


def test_day_plan_save_and_update(client):
    day = "2026-12-04"
    assert client.put(f"/api/day/{day}", json={"bias": "bull", "plan": "buy dips"}).json() == {"ok": True}
    client.put(f"/api/day/{day}", json={"bias": "chop", "plan": "sit on hands"})
    plan = client.get("/api/state", params={"day": day}).json()["plan"]
    assert plan["bias"] == "chop" and plan["plan"] == "sit on hands"


def test_day_plan_rejects_unknown_bias(client):
    assert client.put("/api/day/2026-12-04", json={"bias": "moon"}).status_code == 422


def test_spot_uses_the_quote_lookup(client, monkeypatch):
    monkeypatch.setattr(quotes, "spot", lambda symbol="SPY": 612.34)
    assert client.get("/api/spot").json() == {"symbol": "SPY", "price": 612.34}
