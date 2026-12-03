"""Current SPY price, used only to center the strike picker.

Webull market data needs a paid subscription Webull hasn't released yet, so
for now this uses Yahoo's public chart endpoint (unofficial, may be ~delayed).
If that fails, the app still works: the phone remembers the last center and
you can shift the strike grid by hand.
"""
import json
import time
import urllib.request

_cache: dict[str, tuple[float, float]] = {}
CACHE_SECONDS = 15


def spot(symbol: str = "SPY") -> float | None:
    hit = _cache.get(symbol)
    if hit and time.time() - hit[1] < CACHE_SECONDS:
        return hit[0]
    try:
        req = urllib.request.Request(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1m&range=1d",
            headers={"User-Agent": "Mozilla/5.0 (tradetracker)"},
        )
        with urllib.request.urlopen(req, timeout=4) as r:
            meta = json.load(r)["chart"]["result"][0]["meta"]
        price = float(meta["regularMarketPrice"])
    except Exception:
        return hit[0] if hit else None
    _cache[symbol] = (price, time.time())
    return price
