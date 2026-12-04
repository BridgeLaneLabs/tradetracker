"""The SPY price lookup: caches for a few seconds and never crashes the app.

The real lookup calls Yahoo over the internet. Here urlopen is replaced with
fakes, so the tests are fast and work offline.
"""
import io
import json

import pytest

from app import quotes


@pytest.fixture(autouse=True)
def empty_cache():
    quotes._cache.clear()
    yield
    quotes._cache.clear()


def fake_yahoo(price):
    body = json.dumps({"chart": {"result": [{"meta": {"regularMarketPrice": price}}]}}).encode()
    return lambda req, timeout=None: io.BytesIO(body)


def broken(req, timeout=None):
    raise OSError("no internet")


def test_reads_the_price(monkeypatch):
    monkeypatch.setattr(quotes.urllib.request, "urlopen", fake_yahoo(601.5))
    assert quotes.spot("SPY") == 601.5


def test_uses_the_cache_for_a_few_seconds(monkeypatch):
    monkeypatch.setattr(quotes.urllib.request, "urlopen", fake_yahoo(601.5))
    quotes.spot("SPY")
    monkeypatch.setattr(quotes.urllib.request, "urlopen", fake_yahoo(999.0))
    assert quotes.spot("SPY") == 601.5


def test_no_internet_and_no_cache_gives_none(monkeypatch):
    monkeypatch.setattr(quotes.urllib.request, "urlopen", broken)
    assert quotes.spot("SPY") is None


def test_no_internet_falls_back_to_last_price(monkeypatch):
    quotes._cache["SPY"] = (598.0, 0)  # old enough to be stale
    monkeypatch.setattr(quotes.urllib.request, "urlopen", broken)
    assert quotes.spot("SPY") == 598.0
