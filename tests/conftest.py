"""Each test gets a fresh, empty database in a temp folder."""
import importlib

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app import db
    importlib.reload(db)                       # pick up the new DATA_DIR
    from app import main, sync, stats          # noqa: F401
    importlib.reload(sync)
    importlib.reload(main)
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        c.db = db
        c.sync = sync
        yield c


def order(oid, side, qty, price, at, strike=685, right="CALL", expiry="2026-12-03", status="FILLED"):
    """A Webull order shaped like the order-history API returns it."""
    return {
        "order_id": oid, "instrument_type": "OPTION", "status": status, "side": side,
        "filled_quantity": str(qty), "filled_price": str(price), "filled_time_at": at,
        "position_intent": "BUY_TO_OPEN" if side == "BUY" else "SELL_TO_CLOSE",
        "legs": [{"symbol": "SPY", "option_type": right, "strike_price": str(strike), "option_expire_date": expiry}],
    }
