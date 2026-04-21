"""
database.py — SQLite persistence layer for the crypto agent.

Single file: agent_system/data/crypto_agent.db

Tables:
  trades       — every executed buy/sell with full details and final status
  orders       — open/pending/cancelled orders (tracks lifecycle)
  scans        — one row per scan cycle (timestamp, tokens checked, signals found)
  opportunities — every arb opportunity found, whether executed or missed
  signals      — every momentum signal detected
  positions    — running cost basis per token per exchange (upserted on every buy/sell)
  daily_snapshots — start-of-day USDT balance snapshot for loss limit calculations

All writes are atomic. All reads return plain dicts or lists of dicts.
"""

import sqlite3
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent.parent / "data" / "crypto_agent.db"


# ── Connection ──────────────────────────────────────────────────────────────────

def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")   # safe for concurrent reads
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ── Schema bootstrap ────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT    NOT NULL,
    finished_at   TEXT,
    tokens_checked INTEGER DEFAULT 0,
    signals_found  INTEGER DEFAULT 0,
    arb_found      INTEGER DEFAULT 0,
    trades_executed INTEGER DEFAULT 0,
    notes         TEXT
);

CREATE TABLE IF NOT EXISTS signals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id     INTEGER REFERENCES scans(id),
    detected_at TEXT    NOT NULL,
    token       TEXT    NOT NULL,
    price_now   REAL    NOT NULL,
    price_6h    REAL,
    price_12h   REAL,
    price_24h   REAL,
    change_pct  REAL    NOT NULL,
    hours_ref   INTEGER NOT NULL,
    threshold   REAL    NOT NULL,
    direction   TEXT    NOT NULL,   -- 'up' | 'down'
    acted_on    INTEGER DEFAULT 0   -- 0=alert only, 1=trade executed
);

CREATE TABLE IF NOT EXISTS orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL,
    exchange        TEXT    NOT NULL,   -- 'binance' | 'poloniex'
    strategy        TEXT    NOT NULL,   -- 'momentum' | 'arbitrage'
    side            TEXT    NOT NULL,   -- 'buy' | 'sell'
    token           TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    requested_qty   REAL,
    requested_usdt  REAL,
    status          TEXT    NOT NULL DEFAULT 'pending',
    -- status: pending | open | filled | partially_filled | cancelled | failed
    exchange_order_id TEXT,
    fill_price      REAL,
    filled_qty      REAL,
    filled_usdt     REAL,
    fee_usdt        REAL,
    error_message   TEXT,
    raw_response    TEXT    -- JSON blob of the exchange response
);

CREATE TABLE IF NOT EXISTS trades (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    executed_at     TEXT    NOT NULL,
    exchange        TEXT    NOT NULL,
    strategy        TEXT    NOT NULL,
    action          TEXT    NOT NULL,   -- 'buy' | 'sell' | 'arb_buy' | 'arb_sell'
    token           TEXT    NOT NULL,
    symbol          TEXT    NOT NULL,
    qty             REAL    NOT NULL,
    price           REAL    NOT NULL,
    usdt_value      REAL    NOT NULL,
    fee_usdt        REAL    DEFAULT 0,
    net_usdt        REAL,               -- usdt_value - fee_usdt
    status          TEXT    NOT NULL,   -- 'success' | 'failed'
    order_id        INTEGER REFERENCES orders(id),
    arb_pair_id     INTEGER,            -- links buy leg to sell leg for arb trades
    signal_id       INTEGER REFERENCES signals(id),
    detail          TEXT,
    raw_response    TEXT
);

CREATE TABLE IF NOT EXISTS opportunities (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    found_at        TEXT    NOT NULL,
    scan_id         INTEGER REFERENCES scans(id),
    strategy        TEXT    NOT NULL,   -- 'momentum' | 'arbitrage'
    token           TEXT    NOT NULL,
    buy_exchange    TEXT,
    sell_exchange   TEXT,
    buy_price       REAL,
    sell_price      REAL,
    spread_pct      REAL,
    net_spread_pct  REAL,
    usdt_available  REAL,
    token_qty       REAL,
    executed        INTEGER DEFAULT 0,  -- 0=missed, 1=executed
    skip_reason     TEXT                -- why it was skipped if not executed
);

CREATE TABLE IF NOT EXISTS positions (
    -- Running cost basis per (exchange, token). One row per pair.
    -- Updated on every successful buy/sell via upsert.
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange        TEXT    NOT NULL,
    token           TEXT    NOT NULL,
    qty             REAL    NOT NULL DEFAULT 0,     -- current quantity held
    avg_cost_usdt   REAL    NOT NULL DEFAULT 0,     -- weighted average buy price
    total_invested  REAL    NOT NULL DEFAULT 0,     -- total USDT spent buying
    realized_pnl    REAL    NOT NULL DEFAULT 0,     -- USDT gained/lost on sells
    updated_at      TEXT    NOT NULL,
    UNIQUE(exchange, token)
);

CREATE TABLE IF NOT EXISTS daily_snapshots (
    -- One row per UTC date. Records USDT balance at start of day
    -- so we can calculate intraday loss vs the opening balance.
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT    NOT NULL UNIQUE,   -- YYYY-MM-DD
    bnb_usdt    REAL    NOT NULL DEFAULT 0,
    polo_usdt   REAL    NOT NULL DEFAULT 0,
    total_usdt  REAL    NOT NULL DEFAULT 0,
    recorded_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    -- Full portfolio valuation recorded every 6 hours and on agent startup.
    -- Tracks the equity curve across time (not just opening USDT like daily_snapshots).
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at     TEXT    NOT NULL,           -- ISO-8601 UTC timestamp
    trigger         TEXT    NOT NULL,           -- 'startup' | 'scheduled' | 'manual'
    bnb_usdt        REAL    NOT NULL DEFAULT 0, -- Binance liquid USDT
    polo_usdt       REAL    NOT NULL DEFAULT 0, -- Poloniex liquid USDT
    bnb_tokens_usdt REAL    NOT NULL DEFAULT 0, -- Binance token holdings valued in USDT
    polo_tokens_usdt REAL   NOT NULL DEFAULT 0, -- Poloniex token holdings valued in USDT
    total_usdt      REAL    NOT NULL DEFAULT 0, -- Grand total (all exchanges, all assets)
    token_breakdown TEXT                        -- JSON: {exchange: {token: {qty, price, value}}}
);

CREATE TABLE IF NOT EXISTS tradable_tokens (
    -- Explicit whitelist of tokens this agent is allowed to monitor and trade.
    -- All monitoring and trade execution is restricted to tokens in this table.
    -- Managed via add_tradable_token() / remove_tradable_token() helpers.
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    token      TEXT    NOT NULL UNIQUE,   -- e.g. 'BTC', 'ADA'
    active     INTEGER NOT NULL DEFAULT 1, -- 1=active, 0=disabled (soft delete)
    added_at   TEXT    NOT NULL,
    notes      TEXT
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_trades_token        ON trades(token);
CREATE INDEX IF NOT EXISTS idx_trades_status       ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_executed     ON trades(executed_at);
CREATE INDEX IF NOT EXISTS idx_orders_status       ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_token        ON orders(token);
CREATE INDEX IF NOT EXISTS idx_signals_token       ON signals(token);
CREATE INDEX IF NOT EXISTS idx_opps_executed       ON opportunities(executed);
CREATE INDEX IF NOT EXISTS idx_positions_token     ON positions(token);
CREATE INDEX IF NOT EXISTS idx_portfolio_recorded  ON portfolio_snapshots(recorded_at);
CREATE INDEX IF NOT EXISTS idx_tradable_active     ON tradable_tokens(active);
"""


DEFAULT_TRADABLE_TOKENS = ["ADA", "BCH", "BTC", "DOGE", "MANA", "UNI"]


def init_db():
    """
    Create all tables if they don't exist. Safe to call on every startup.
    Seeds the tradable_tokens table with DEFAULT_TRADABLE_TOKENS on first run.
    """
    conn = _connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
        # Seed default tokens if the table is empty
        count = conn.execute("SELECT COUNT(*) FROM tradable_tokens").fetchone()[0]
        if count == 0:
            now = _now()
            conn.executemany(
                "INSERT OR IGNORE INTO tradable_tokens (token, active, added_at, notes) VALUES (?,1,?,?)",
                [(t, now, "default seed") for t in DEFAULT_TRADABLE_TOKENS],
            )
            conn.commit()
            logger.info(f"Seeded tradable_tokens with: {DEFAULT_TRADABLE_TOKENS}")
        logger.info(f"Database ready at {DB_PATH}")
    finally:
        conn.close()


# ── Tradable tokens whitelist ─────────────────────────────────────────────────────

def get_tradable_tokens() -> list:
    """Return the list of currently active tradable token symbols (e.g. ['BTC', 'ADA'])."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT token FROM tradable_tokens WHERE active=1 ORDER BY token"
        ).fetchall()
        return [r["token"] for r in rows]
    finally:
        conn.close()


def add_tradable_token(token: str, notes: str = "") -> bool:
    """
    Add a token to the tradable whitelist (or reactivate if soft-deleted).
    Returns True if inserted/updated, False if already active.
    """
    token = token.upper().strip()
    conn  = _connect()
    try:
        existing = conn.execute(
            "SELECT id, active FROM tradable_tokens WHERE token=?", (token,)
        ).fetchone()
        if existing:
            if existing["active"] == 1:
                return False   # already active
            conn.execute(
                "UPDATE tradable_tokens SET active=1, added_at=?, notes=? WHERE token=?",
                (_now(), notes or "re-activated", token),
            )
        else:
            conn.execute(
                "INSERT INTO tradable_tokens (token, active, added_at, notes) VALUES (?,1,?,?)",
                (token, _now(), notes or "manually added"),
            )
        conn.commit()
        logger.info(f"Tradable token added/reactivated: {token}")
        return True
    finally:
        conn.close()


def remove_tradable_token(token: str) -> bool:
    """
    Soft-delete a token from the whitelist (sets active=0).
    Returns True if deactivated, False if not found or already inactive.
    """
    token = token.upper().strip()
    conn  = _connect()
    try:
        existing = conn.execute(
            "SELECT id, active FROM tradable_tokens WHERE token=?", (token,)
        ).fetchone()
        if not existing or existing["active"] == 0:
            return False
        conn.execute(
            "UPDATE tradable_tokens SET active=0 WHERE token=?", (token,)
        )
        conn.commit()
        logger.info(f"Tradable token deactivated: {token}")
        return True
    finally:
        conn.close()


def report_tradable_tokens() -> str:
    """Formatted list of all tokens in the whitelist for Telegram."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT token, active, added_at, notes FROM tradable_tokens ORDER BY token"
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return "📭 No tokens in the tradable whitelist."

    active   = [r for r in rows if r["active"] == 1]
    inactive = [r for r in rows if r["active"] == 0]

    lines = [f"📋 *Tradable Tokens Whitelist* ({len(active)} active)\n"]
    for r in active:
        lines.append(f"  ✅ `{r['token']}` — added {r['added_at'][:10]}")
    if inactive:
        lines.append("\n*Inactive (soft-deleted):*")
        for r in inactive:
            lines.append(f"  ❌ `{r['token']}`")

    return "\n".join(lines)


# ── Helpers ─────────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _row_to_dict(row) -> dict:
    return dict(row) if row else {}

def _rows_to_list(rows) -> list:
    return [dict(r) for r in rows]


# ── Scans ────────────────────────────────────────────────────────────────────────

def scan_start() -> int:
    """Insert a new scan row and return its id."""
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO scans (started_at) VALUES (?)", (_now(),)
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def scan_finish(
    scan_id: int,
    tokens_checked: int = 0,
    signals_found:  int = 0,
    arb_found:      int = 0,
    trades_executed:int = 0,
    notes: str = "",
):
    conn = _connect()
    try:
        conn.execute(
            """UPDATE scans
               SET finished_at=?, tokens_checked=?, signals_found=?,
                   arb_found=?, trades_executed=?, notes=?
               WHERE id=?""",
            (_now(), tokens_checked, signals_found,
             arb_found, trades_executed, notes, scan_id),
        )
        conn.commit()
    finally:
        conn.close()


# ── Signals ──────────────────────────────────────────────────────────────────────

def signal_insert(
    scan_id:    int,
    token:      str,
    price_now:  float,
    change_pct: float,
    hours_ref:  int,
    threshold:  float,
    price_6h:   Optional[float] = None,
    price_12h:  Optional[float] = None,
    price_24h:  Optional[float] = None,
) -> int:
    direction = "up" if change_pct > 0 else "down"
    conn = _connect()
    try:
        cur = conn.execute(
            """INSERT INTO signals
               (scan_id, detected_at, token, price_now, price_6h, price_12h,
                price_24h, change_pct, hours_ref, threshold, direction)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (scan_id, _now(), token, price_now,
             price_6h, price_12h, price_24h,
             change_pct, hours_ref, threshold, direction),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def signal_mark_acted(signal_id: int):
    conn = _connect()
    try:
        conn.execute("UPDATE signals SET acted_on=1 WHERE id=?", (signal_id,))
        conn.commit()
    finally:
        conn.close()


# ── Orders ───────────────────────────────────────────────────────────────────────

def order_create(
    exchange:       str,
    strategy:       str,
    side:           str,
    token:          str,
    symbol:         str,
    requested_qty:  Optional[float] = None,
    requested_usdt: Optional[float] = None,
) -> int:
    conn = _connect()
    try:
        now = _now()
        cur = conn.execute(
            """INSERT INTO orders
               (created_at, updated_at, exchange, strategy, side,
                token, symbol, requested_qty, requested_usdt, status)
               VALUES (?,?,?,?,?,?,?,?,?,'pending')""",
            (now, now, exchange, strategy, side,
             token, symbol, requested_qty, requested_usdt),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def order_update(
    order_id:          int,
    status:            str,
    exchange_order_id: Optional[str]   = None,
    fill_price:        Optional[float] = None,
    filled_qty:        Optional[float] = None,
    filled_usdt:       Optional[float] = None,
    fee_usdt:          Optional[float] = None,
    error_message:     Optional[str]   = None,
    raw_response:      Optional[dict]  = None,
):
    conn = _connect()
    try:
        conn.execute(
            """UPDATE orders
               SET updated_at=?, status=?, exchange_order_id=?,
                   fill_price=?, filled_qty=?, filled_usdt=?,
                   fee_usdt=?, error_message=?, raw_response=?
               WHERE id=?""",
            (
                _now(), status, exchange_order_id,
                fill_price, filled_qty, filled_usdt,
                fee_usdt, error_message,
                json.dumps(raw_response) if raw_response else None,
                order_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def orders_get_open() -> list:
    """All orders that are not in a terminal state."""
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT * FROM orders
               WHERE status NOT IN ('filled','cancelled','failed')
               ORDER BY created_at DESC""",
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


def orders_get_all(limit: int = 50) -> list:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


# ── Trades ───────────────────────────────────────────────────────────────────────

def trade_insert(
    exchange:     str,
    strategy:     str,
    action:       str,
    token:        str,
    symbol:       str,
    qty:          float,
    price:        float,
    usdt_value:   float,
    status:       str,
    fee_usdt:     float        = 0.0,
    order_id:     Optional[int]   = None,
    arb_pair_id:  Optional[int]   = None,
    signal_id:    Optional[int]   = None,
    detail:       str          = "",
    raw_response: Optional[dict]  = None,
) -> int:
    net_usdt = usdt_value - fee_usdt
    conn = _connect()
    try:
        cur = conn.execute(
            """INSERT INTO trades
               (executed_at, exchange, strategy, action, token, symbol,
                qty, price, usdt_value, fee_usdt, net_usdt, status,
                order_id, arb_pair_id, signal_id, detail, raw_response)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _now(), exchange, strategy, action, token, symbol,
                qty, price, usdt_value, fee_usdt, net_usdt, status,
                order_id, arb_pair_id, signal_id, detail,
                json.dumps(raw_response) if raw_response else None,
            ),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def trades_get_recent(limit: int = 20) -> list:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM trades ORDER BY executed_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


def trades_get_by_token(token: str, limit: int = 20) -> list:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM trades WHERE token=? ORDER BY executed_at DESC LIMIT ?",
            (token.upper(), limit),
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


def trades_daily_summary(date_str: Optional[str] = None) -> dict:
    """Returns aggregate stats for a given UTC date (default: today)."""
    if not date_str:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn = _connect()
    try:
        row = conn.execute(
            """SELECT
                COUNT(*)                                    AS total,
                SUM(CASE WHEN status='success' THEN 1 END) AS successful,
                SUM(CASE WHEN status='failed'  THEN 1 END) AS failed,
                SUM(CASE WHEN status='success' THEN usdt_value END) AS volume_usdt,
                SUM(CASE WHEN status='success' THEN fee_usdt   END) AS total_fees,
                SUM(CASE WHEN status='success' THEN net_usdt   END) AS net_usdt
               FROM trades
               WHERE DATE(executed_at) = ?""",
            (date_str,),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


# ── Opportunities ────────────────────────────────────────────────────────────────

def opportunity_insert(
    scan_id:        int,
    strategy:       str,
    token:          str,
    executed:       bool,
    skip_reason:    str = "",
    buy_exchange:   Optional[str]   = None,
    sell_exchange:  Optional[str]   = None,
    buy_price:      Optional[float] = None,
    sell_price:     Optional[float] = None,
    spread_pct:     Optional[float] = None,
    net_spread_pct: Optional[float] = None,
    usdt_available: Optional[float] = None,
    token_qty:      Optional[float] = None,
) -> int:
    conn = _connect()
    try:
        cur = conn.execute(
            """INSERT INTO opportunities
               (found_at, scan_id, strategy, token, buy_exchange, sell_exchange,
                buy_price, sell_price, spread_pct, net_spread_pct,
                usdt_available, token_qty, executed, skip_reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                _now(), scan_id, strategy, token,
                buy_exchange, sell_exchange,
                buy_price, sell_price, spread_pct, net_spread_pct,
                usdt_available, token_qty,
                1 if executed else 0, skip_reason,
            ),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def opportunities_missed(limit: int = 10) -> list:
    """Recent opportunities that were found but not executed."""
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT * FROM opportunities
               WHERE executed=0
               ORDER BY found_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


# ── Positions (cost basis) ───────────────────────────────────────────────────────

def position_update_buy(exchange: str, token: str, qty: float, price: float):
    """
    Record a buy. Updates weighted average cost and total invested.
    Creates the row if it doesn't exist yet.
    """
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT qty, avg_cost_usdt, total_invested FROM positions WHERE exchange=? AND token=?",
            (exchange, token),
        ).fetchone()

        usdt_spent = qty * price
        if row:
            new_qty         = row["qty"] + qty
            new_invested    = row["total_invested"] + usdt_spent
            new_avg         = new_invested / new_qty if new_qty > 0 else price
            conn.execute(
                """UPDATE positions
                   SET qty=?, avg_cost_usdt=?, total_invested=?, updated_at=?
                   WHERE exchange=? AND token=?""",
                (new_qty, new_avg, new_invested, _now(), exchange, token),
            )
        else:
            conn.execute(
                """INSERT INTO positions
                   (exchange, token, qty, avg_cost_usdt, total_invested, realized_pnl, updated_at)
                   VALUES (?,?,?,?,?,0,?)""",
                (exchange, token, qty, price, usdt_spent, _now()),
            )
        conn.commit()
    finally:
        conn.close()


def position_update_sell(exchange: str, token: str, qty: float, price: float):
    """
    Record a sell. Reduces qty, calculates realized P&L vs avg cost.
    """
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT qty, avg_cost_usdt, total_invested, realized_pnl FROM positions WHERE exchange=? AND token=?",
            (exchange, token),
        ).fetchone()

        if not row or row["qty"] <= 0:
            logger.warning(f"position_update_sell: no position found for {exchange}/{token}")
            return

        sell_qty      = min(qty, row["qty"])   # can't sell more than held
        cost_basis    = sell_qty * row["avg_cost_usdt"]
        proceeds      = sell_qty * price
        pnl           = proceeds - cost_basis

        new_qty       = row["qty"] - sell_qty
        new_invested  = row["total_invested"] - cost_basis
        new_avg       = row["avg_cost_usdt"] if new_qty > 0 else 0
        new_pnl       = row["realized_pnl"] + pnl

        conn.execute(
            """UPDATE positions
               SET qty=?, avg_cost_usdt=?, total_invested=?, realized_pnl=?, updated_at=?
               WHERE exchange=? AND token=?""",
            (new_qty, new_avg, max(new_invested, 0), new_pnl, _now(), exchange, token),
        )
        conn.commit()
    finally:
        conn.close()


def position_get(exchange: str, token: str) -> Optional[dict]:
    """Returns the current position for (exchange, token), or None."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM positions WHERE exchange=? AND token=?",
            (exchange, token),
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def positions_get_all() -> list:
    """All positions with qty > 0."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM positions WHERE qty > 0 ORDER BY exchange, token"
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


def positions_realized_pnl_today() -> float:
    """Sum of realized P&L from sells executed today (UTC)."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn  = _connect()
    try:
        # Approximate: sum sell proceeds minus cost basis from trades table
        row = conn.execute(
            """SELECT
                SUM(CASE WHEN action IN ('sell','arb_sell') THEN net_usdt ELSE 0 END) -
                SUM(CASE WHEN action IN ('buy','arb_buy')  THEN usdt_value ELSE 0 END) AS pnl
               FROM trades
               WHERE status='success' AND DATE(executed_at)=?""",
            (today,),
        ).fetchone()
        return float(row["pnl"] or 0)
    finally:
        conn.close()


# ── Daily snapshots (loss limit baseline) ────────────────────────────────────────

def snapshot_record_today(bnb_usdt: float, polo_usdt: float):
    """
    Save today's opening USDT balance if not yet recorded.
    Called once at the start of each trading day.
    """
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn  = _connect()
    try:
        existing = conn.execute(
            "SELECT id FROM daily_snapshots WHERE date=?", (today,)
        ).fetchone()
        if not existing:
            conn.execute(
                """INSERT INTO daily_snapshots (date, bnb_usdt, polo_usdt, total_usdt, recorded_at)
                   VALUES (?,?,?,?,?)""",
                (today, bnb_usdt, polo_usdt, bnb_usdt + polo_usdt, _now()),
            )
            conn.commit()
    finally:
        conn.close()


def snapshot_get_today() -> Optional[dict]:
    """Returns today's opening snapshot, or None if not yet recorded."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn  = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM daily_snapshots WHERE date=?", (today,)
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


# ── Portfolio snapshots (equity curve) ──────────────────────────────────────────

def portfolio_snapshot_insert(
    trigger:          str,
    bnb_usdt:         float,
    polo_usdt:        float,
    bnb_tokens_usdt:  float,
    polo_tokens_usdt: float,
    token_breakdown:  Optional[dict] = None,
) -> int:
    """
    Record a full portfolio valuation.
    trigger: 'startup' | 'scheduled' | 'manual'
    token_breakdown: {exchange: {token: {qty, price, value}}}
    """
    total = bnb_usdt + polo_usdt + bnb_tokens_usdt + polo_tokens_usdt
    conn  = _connect()
    try:
        cur = conn.execute(
            """INSERT INTO portfolio_snapshots
               (recorded_at, trigger, bnb_usdt, polo_usdt,
                bnb_tokens_usdt, polo_tokens_usdt, total_usdt, token_breakdown)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                _now(), trigger, bnb_usdt, polo_usdt,
                bnb_tokens_usdt, polo_tokens_usdt, total,
                json.dumps(token_breakdown) if token_breakdown else None,
            ),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def portfolio_snapshots_recent(limit: int = 10) -> list:
    """Returns the most recent portfolio snapshots."""
    conn = _connect()
    try:
        rows = conn.execute(
            """SELECT id, recorded_at, trigger, bnb_usdt, polo_usdt,
                      bnb_tokens_usdt, polo_tokens_usdt, total_usdt
               FROM portfolio_snapshots
               ORDER BY recorded_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return _rows_to_list(rows)
    finally:
        conn.close()


def portfolio_snapshot_first() -> Optional[dict]:
    """Returns the oldest snapshot (baseline for all-time P&L)."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM portfolio_snapshots ORDER BY recorded_at ASC LIMIT 1"
        ).fetchone()
        return _row_to_dict(row)
    finally:
        conn.close()


def report_portfolio_history(limit: int = 10) -> str:
    """Formatted equity-curve table for Telegram."""
    rows = portfolio_snapshots_recent(limit)
    if not rows:
        return "📭 No portfolio snapshots recorded yet."

    first = portfolio_snapshot_first()
    baseline = first["total_usdt"] if first else None

    lines = [f"📈 *Portfolio Equity History (last {len(rows)} snapshots)*\n"]
    for r in reversed(rows):   # chronological order
        ts    = r["recorded_at"][:16].replace("T", " ")
        total = r["total_usdt"]
        delta = f" ({(total - baseline):+.2f} vs start)" if baseline else ""
        lines.append(
            f"  `{ts}` — `${total:,.2f}`{delta} _(trig: {r['trigger']})_"
        )

    if baseline:
        latest = rows[0]["total_usdt"]
        pct    = (latest - baseline) / baseline * 100 if baseline > 0 else 0
        lines.append(f"\n  All-time P&L vs first snapshot: `${latest - baseline:+.2f}` ({pct:+.2f}%)")

    return "\n".join(lines)


# ── Reporting queries ────────────────────────────────────────────────────────────

def report_open_orders() -> str:
    """Formatted string of all open/pending orders for Telegram."""
    orders = orders_get_open()
    if not orders:
        return "✅ No open or pending orders."

    lines = [f"📋 *Open Orders ({len(orders)})*\n"]
    for o in orders:
        lines.append(
            f"  #{o['id']} `{o['side'].upper()}` `{o['token']}` "
            f"on {o['exchange'].upper()}\n"
            f"    Strategy: `{o['strategy']}` | Status: `{o['status']}`\n"
            f"    Requested: `{o.get('requested_qty') or '—'} {o['token']}` "
            f"/ `${o.get('requested_usdt') or '—'} USDT`\n"
            f"    Created: `{o['created_at'][:19]}`\n"
        )
    return "\n".join(lines)


def report_trade_history(limit: int = 10) -> str:
    """Formatted string of recent trades for Telegram."""
    trades = trades_get_recent(limit)
    if not trades:
        return "📭 No trades recorded yet."

    lines = [f"📜 *Last {len(trades)} Trades*\n"]
    for t in trades:
        icon = "✅" if t["status"] == "success" else "❌"
        lines.append(
            f"  {icon} `{t['action'].upper()}` `{t['token']}` "
            f"on {t['exchange'].upper()}\n"
            f"    `{t['qty']:.6f}` @ `${t['price']:,.4f}` = `${t['usdt_value']:,.2f} USDT`\n"
            f"    Strategy: `{t['strategy']}` | Fee: `${t['fee_usdt']:.4f}`\n"
            f"    `{t['executed_at'][:19]}`\n"
        )
    return "\n".join(lines)


def report_positions() -> str:
    """Formatted cost basis summary for all open positions."""
    positions = positions_get_all()
    if not positions:
        return "📭 No open positions tracked."

    lines = ["📌 *Open Positions (cost basis)*\n"]
    for p in positions:
        pnl_indicator = "🟢" if p["realized_pnl"] >= 0 else "🔴"
        lines.append(
            f"  `{p['exchange'].upper()}` `{p['token']}`\n"
            f"    Qty: `{p['qty']:.6f}` | Avg cost: `${p['avg_cost_usdt']:,.4f}`\n"
            f"    Invested: `${p['total_invested']:,.2f}` | "
            f"{pnl_indicator} Realized P&L: `${p['realized_pnl']:,.2f}`\n"
        )
    return "\n".join(lines)


def report_daily_db(date_str: Optional[str] = None) -> str:
    """DB-backed daily summary."""
    if not date_str:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    stats   = trades_daily_summary(date_str)
    missed  = opportunities_missed(5)

    lines = [
        f"📊 *DB Daily Summary — {date_str}*\n",
        f"  Total trades:   `{stats.get('total', 0)}`",
        f"  Successful:     `{stats.get('successful', 0)}`",
        f"  Failed:         `{stats.get('failed', 0)}`",
        f"  Volume:         `${stats.get('volume_usdt') or 0:,.2f} USDT`",
        f"  Total fees:     `${stats.get('total_fees') or 0:,.4f} USDT`",
        f"  Net:            `${stats.get('net_usdt') or 0:,.2f} USDT`",
    ]

    if missed:
        lines.append(f"\n*Missed opportunities ({len(missed)}):*")
        for m in missed:
            lines.append(
                f"  • `{m['token']}` {m['strategy']} "
                f"spread `{m.get('net_spread_pct') or '—'}%` — {m['skip_reason']}"
            )

    return "\n".join(lines)
