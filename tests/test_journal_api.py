"""The in-session flow: log, pyramid, trim, close, undo, plan, edit."""


def new(c, **kw):
    body = {"right": "C", "strike": 685, "expiry": "2026-12-03", "qty": 2} | kw
    r = c.post("/api/trades", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_log_pyramid_trim_close(client):
    t = new(client, feeling="Calm", setup="Breakout")
    assert t["open_qty"] == 2 and t["status"] == "open"
    t = client.post(f"/api/trades/{t['id']}/add", json={"qty": 1}).json()
    assert t["open_qty"] == 3 and t["adds"] == 1
    t = client.post(f"/api/trades/{t['id']}/sell", json={"qty": 1}).json()
    assert t["open_qty"] == 2 and t["status"] == "open"
    t = client.post(f"/api/trades/{t['id']}/sell", json={"feeling": "FOMO"}).json()
    assert t["open_qty"] == 0 and t["status"] == "closed" and t["feeling_exit"] == "FOMO"


def test_cannot_sell_more_than_open(client):
    t = new(client, qty=2)
    t = client.post(f"/api/trades/{t['id']}/sell", json={"qty": 5}).json()
    assert t["status"] == "closed" and t["open_qty"] == 0
    assert client.post(f"/api/trades/{t['id']}/sell", json={}).status_code == 409


def test_undo_last_fill_reopens(client):
    t = new(client)
    t = client.post(f"/api/trades/{t['id']}/sell", json={}).json()
    t = client.delete(f"/api/legs/{t['legs'][-1]['id']}").json()
    assert t["status"] == "open" and t["open_qty"] == 2


def test_cannot_delete_the_entry_leg(client):
    t = new(client)
    assert client.delete(f"/api/legs/{t['legs'][0]['id']}").status_code == 409


def test_bad_input_rejected(client):
    assert client.post("/api/trades", json={"right": "X", "strike": 685, "expiry": "2026-12-03", "qty": 1}).status_code == 422
    assert client.post("/api/trades", json={"right": "C", "strike": 685, "expiry": "2026-12-03", "qty": 0}).status_code == 422


def test_plan_and_edit(client):
    assert client.put("/api/day/2026-12-03", json={"bias": "bull", "plan": "calls on dips"}).status_code == 200
    s = client.get("/api/state?day=2026-12-03").json()
    assert s["plan"]["bias"] == "bull"
    t = new(client)
    t = client.patch(f"/api/trades/{t['id']}", json={"went_wrong": "sold early"}).json()
    assert t["went_wrong"] == "sold early"


def test_unpriced_trade_has_no_pnl_and_needs_answers(client):
    t = new(client)
    t = client.post(f"/api/trades/{t['id']}/sell", json={}).json()
    assert t["pnl"] is None
    assert set(t["needs"]) == {"setup", "feeling", "review"}


def test_green_screen_theme_is_loaded_and_served(client):
    # The shared Bridge Lane Labs look: site/bll-theme.css is a copy of the handbook's brand/theme.css.
    assert "bll-theme.css" in client.get("/").text
    assert "--bll-phosphor" in client.get("/bll-theme.css").text
