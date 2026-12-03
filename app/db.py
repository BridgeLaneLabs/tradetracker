"""SQLite storage. One file on a Docker volume (DATA_DIR, default /data).

Model:
  day_plans  one row per trading day: the premarket read and plan
  trades     one position, from first contract bought until flat again
  legs       each buy (entry or pyramid add) and sell (trim or exit) inside a trade
  setups     the tap-to-pick reasons shown on the entry screen
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "tradetracker.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS day_plans (
  day           TEXT PRIMARY KEY,          -- YYYY-MM-DD, market (New York) date
  bias          TEXT,                      -- bull / bear / chop
  premarket_read TEXT,
  plan          TEXT,
  updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS setups (
  id    INTEGER PRIMARY KEY,
  name  TEXT NOT NULL UNIQUE,
  sort  INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS trades (
  id            INTEGER PRIMARY KEY,
  day           TEXT NOT NULL,
  underlying    TEXT NOT NULL DEFAULT 'SPY',
  right         TEXT NOT NULL CHECK (right IN ('C','P')),
  strike        REAL NOT NULL,
  expiry        TEXT NOT NULL,             -- YYYY-MM-DD
  setup         TEXT,
  feeling_entry TEXT,
  feeling_exit  TEXT,
  note          TEXT,
  went_right    TEXT,
  went_wrong    TEXT,
  status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  source        TEXT NOT NULL DEFAULT 'manual',   -- manual / webull (unlogged, found by sync)
  spot_at_entry REAL,                      -- SPY price when logged
  opened_at     TEXT NOT NULL,
  closed_at     TEXT
);

CREATE TABLE IF NOT EXISTS legs (
  id        INTEGER PRIMARY KEY,
  trade_id  INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
  action    TEXT NOT NULL CHECK (action IN ('BUY','SELL')),
  qty       INTEGER NOT NULL CHECK (qty > 0),
  price     REAL,                          -- optional when logged by hand; the sync fills it in
  at        TEXT NOT NULL,                 -- ISO time, UTC
  source    TEXT NOT NULL DEFAULT 'manual'
);

-- Raw filled orders from Webull, one row per order (the broker's truth).
CREATE TABLE IF NOT EXISTS broker_orders (
  order_id    TEXT PRIMARY KEY,
  underlying  TEXT NOT NULL,
  right       TEXT NOT NULL,
  strike      REAL NOT NULL,
  expiry      TEXT NOT NULL,
  side        TEXT NOT NULL,             -- BUY / SELL
  intent      TEXT,                      -- BUY_TO_OPEN, SELL_TO_CLOSE, ...
  qty         INTEGER NOT NULL,
  price       REAL,
  filled_at   TEXT NOT NULL,             -- ISO UTC
  status      TEXT,
  raw         TEXT
);
CREATE INDEX IF NOT EXISTS broker_orders_contract ON broker_orders(underlying, right, strike, expiry, filled_at);

CREATE TABLE IF NOT EXISTS sync_runs (
  id          INTEGER PRIMARY KEY,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  range_from  TEXT, range_to TEXT,
  status      TEXT NOT NULL,             -- running / done / error
  message     TEXT,
  orders      INTEGER DEFAULT 0,
  new_trades  INTEGER DEFAULT 0,
  matched     INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS trades_day ON trades(day);
CREATE INDEX IF NOT EXISTS legs_trade ON legs(trade_id);
"""

DEFAULT_SETUPS = [
    "Breakout", "Pullback", "Reversal", "VWAP reclaim", "Trend continuation",
    "Level rejection", "Scalp", "Other",
]


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# Columns added after the first release. SQLite has no ADD COLUMN IF NOT EXISTS.
MIGRATIONS = {
    "trades": {
        "broker_key": "TEXT",          # order_id of the first broker fill; set once matched/imported
        "broker_checked": "INTEGER NOT NULL DEFAULT 0",  # 1 once a sync covered this trade's day
    },
}


def init() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col, decl in cols.items():
                if col not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS trades_broker_key ON trades(broker_key) WHERE broker_key IS NOT NULL")
        if conn.execute("SELECT COUNT(*) FROM setups").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO setups(name, sort) VALUES (?, ?)",
                [(n, i) for i, n in enumerate(DEFAULT_SETUPS)],
            )
