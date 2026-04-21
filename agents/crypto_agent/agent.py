"""
crypto_agent/agent.py — Autonomous crypto trading agent.

Runs two strategies on a schedule:
  A) Momentum: monitors 20 tokens, buys dips / sells strength at ≥2% moves
  B) Arbitrage: scans Binance ↔ Poloniex for spread > 0.5% net, executes both legs

Sends all alerts and trade results to a dedicated Telegram group.
Delivers a daily summary at 23:55 UTC.

Usage (standalone):
    python -m agents.crypto_agent.agent

Usage (from agent_telegram.py):
    from agents.crypto_agent.agent import CryptoAgent
    agent = CryptoAgent()
    agent.run({"action": "status"})   # one-shot
    agent.start_scheduler()           # background loop
"""

import os
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

from agents.base_agent import BaseAgent
from agents.crypto_agent.exchange import (
    BinanceClient, PoloniexClient, WATCH_TOKENS, MIN_TRADE_USDT,
    MIN_USDT_TO_TRADE, TOP_VOLUME_COUNT, STABLECOINS,
)
from agents.crypto_agent.database import (
    get_tradable_tokens, add_tradable_token, remove_tradable_token,
    report_tradable_tokens,
)
from agents.crypto_agent.strategy import (
    MomentumStrategy, ArbitrageStrategy,
    PriceSnapshot, ArbitrageOpportunity, TradeResult,
)
import agents.crypto_agent.database as db

logger = logging.getLogger(__name__)

# ── Config ───────────────────────────────────────────────────────────────────────

SCAN_INTERVAL_SEC        = 5 * 60      # 5 minutes during test period
HOURLY_DIGEST_SEC        = 60 * 60    # 1 hour between strategic digests
PORTFOLIO_SNAPSHOT_SEC   = 6 * 60 * 60  # 6 hours between equity-curve snapshots
DAILY_REPORT_HOUR        = 23         # UTC hour for daily report
DAILY_REPORT_MIN         = 55
DAILY_LOSS_LIMIT         = 10.0       # Stop trading if today's loss exceeds $10 USDT


# ── Telegram notifier (standalone, no bot dependency) ────────────────────────────

class TelegramNotifier:
    """Sends messages directly via HTTP — no python-telegram-bot needed."""

    def __init__(self):
        self.token   = os.environ["TELEGRAM_BOT_TOKEN"]
        self.chat_id = os.environ.get("TELEGRAM_CRYPTO_GROUP_ID", "")
        self.base    = f"https://api.telegram.org/bot{self.token}"

    def send(self, text: str) -> bool:
        if not self.chat_id:
            logger.warning("TELEGRAM_CRYPTO_GROUP_ID not set — skipping notify")
            return False
        try:
            r = httpx.post(f"{self.base}/sendMessage", json={
                "chat_id":    self.chat_id,
                "text":       text[:4096],
                "parse_mode": "Markdown",
            }, timeout=10)
            r.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Telegram notify failed: {e}")
            return False


# ── Daily ledger (in-memory, resets at midnight) ─────────────────────────────────

class DailyLedger:
    def __init__(self):
        self.reset()

    def reset(self):
        self.trades:            list           = []  # TradeResult
        self.signals:           list           = []  # (snap, signal)
        self.arb_ops:           list           = []  # ArbitrageOpportunity
        self.missed_ops:        list           = []  # ops found but not executed
        self.scan_count:        int            = 0
        self.date:              str            = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        # For hourly digest — reset after each digest
        self._digest_trades:    list           = []
        self._digest_signals:   list           = []
        self._digest_arb_ops:   list           = []
        self._best_spread:      float          = 0.0

    def record_trade(self, t: TradeResult):
        self.trades.append(t)
        self._digest_trades.append(t)

    def record_signal(self, snap: PriceSnapshot, signal: tuple):
        self.signals.append((snap, signal))
        self._digest_signals.append((snap, signal))

    def record_arb(self, opp: ArbitrageOpportunity):
        self.arb_ops.append(opp)
        self._digest_arb_ops.append(opp)
        if opp.net_spread_pct > self._best_spread:
            self._best_spread = opp.net_spread_pct

    def record_missed(self, reason: str):
        self.missed_ops.append(reason)

    def flush_digest(self):
        """Reset only the per-hour counters (keep daily totals intact)."""
        self._digest_trades  = []
        self._digest_signals = []
        self._digest_arb_ops = []
        self._best_spread    = 0.0

    def daily_report(self) -> str:
        successful = [t for t in self.trades if t.success]
        failed     = [t for t in self.trades if not t.success]

        pnl_estimate = sum(
            t.usdt * 0.005   # rough 0.5% avg gain per trade
            for t in successful
        )

        lines = [
            f"📊 *Daily Crypto Report — {self.date}*",
            f"",
            f"🔍 Scans run: `{self.scan_count}`",
            f"📡 Signals detected: `{len(self.signals)}`",
            f"🔀 Arb opportunities: `{len(self.arb_ops)}`",
            f"",
            f"✅ Trades executed: `{len(successful)}`",
            f"❌ Failed trades: `{len(failed)}`",
            f"💰 Est. P&L: `~${pnl_estimate:.2f} USDT`",
            f"",
        ]

        if successful:
            lines.append("*Recent successful trades:*")
            for t in successful[-5:]:
                lines.append(
                    f"  • {t.action.upper()} `{t.token}` on {t.exchange.upper()} "
                    f"| `{t.qty:.4f}` @ `${t.price:,.4f}`"
                )

        if self.missed_ops:
            lines.append(f"\n*Missed opportunities (`{len(self.missed_ops)}`):*")
            for m in self.missed_ops[-5:]:
                lines.append(f"  • {m}")

        return "\n".join(lines)


# ── Main Agent ────────────────────────────────────────────────────────────────────

class CryptoAgent(BaseAgent):

    NAME        = "crypto_agent"
    DESCRIPTION = (
        "Autonomous crypto trading agent. Monitors the DB-managed token whitelist "
        "(default: ADA, BCH, BTC, DOGE, MANA, UNI) every 5 min. Executes momentum "
        "trades on Binance and cross-exchange arbitrage between Binance and Poloniex. "
        "Uses USDT as trading capital; converts sell proceeds to USDC as gains wallet."
    )
    VERSION     = "1.0.0"
    TOOLS       = []
    TRIGGER     = "scheduler"

    def __init__(self, config: dict = {}):
        super().__init__(config)
        self.binance   = BinanceClient()
        self.poloniex  = PoloniexClient()
        self.momentum  = MomentumStrategy(self.binance)
        self.arbitrage = ArbitrageStrategy(self.binance, self.poloniex)
        self.notifier  = TelegramNotifier()
        self.ledger    = DailyLedger()
        self._running  = False
        self._last_report_date:       Optional[str] = None
        self._last_digest_time:       float         = 0.0   # epoch seconds
        self._last_portfolio_snap_time: float       = 0.0   # epoch seconds
        # Initialise SQLite schema on every startup (idempotent)
        db.init_db()

    # ── BaseAgent entry point ────────────────────────────────────────────────────

    def _execute(self, payload: dict) -> Any:
        action = payload.get("action", "scan")

        if action == "scan":
            return self._run_cycle()

        if action == "status":
            return self._status_report()

        if action == "balances":
            return self._balances_report()

        if action == "query_balance":
            # Natural language balance question — requires "question" in payload
            question = payload.get("question", "What are my balances on both exchanges?")
            return self._query_balance(question)

        if action == "daily_report":
            report = self.ledger.daily_report()
            self.notifier.send(report)
            return report

        if action == "open_orders":
            return db.report_open_orders()

        if action == "positions":
            report = db.report_positions()
            self.notifier.send(report)
            return report

        if action == "portfolio_history":
            limit  = payload.get("limit", 10)
            report = db.report_portfolio_history(limit)
            self.notifier.send(report)
            return report

        if action == "trade_history":
            limit = payload.get("limit", 10)
            return db.report_trade_history(limit)

        if action == "db_daily_report":
            return db.report_daily_db(payload.get("date"))

        if action == "report":
            # On-demand operations report: last N trades + today's summary
            limit  = payload.get("limit", 10)
            report = self._on_demand_report(limit)
            self.notifier.send(report)
            return report

        if action == "start":
            self.start_scheduler()
            return "✅ Crypto agent scheduler started"

        if action == "stop":
            self.stop_scheduler()
            return "✅ Crypto agent scheduler stopped"

        if action == "tokens":
            return report_tradable_tokens()

        if action == "add_token":
            token = payload.get("token", "").upper().strip()
            if not token:
                return "❌ Provide a token symbol (e.g. {'action':'add_token','token':'ETH'})"
            added = add_tradable_token(token, notes=payload.get("notes", ""))
            return f"✅ `{token}` added to tradable whitelist." if added else f"ℹ️ `{token}` is already active."

        if action == "remove_token":
            token = payload.get("token", "").upper().strip()
            if not token:
                return "❌ Provide a token symbol (e.g. {'action':'remove_token','token':'MANA'})"
            removed = remove_tradable_token(token)
            return f"✅ `{token}` removed from tradable whitelist." if removed else f"ℹ️ `{token}` not found or already inactive."

        raise ValueError(f"Unknown action: {action}")

    # ── One full scan cycle ──────────────────────────────────────────────────────

    def _get_scan_targets(self, bnb_bal: dict, polo_bal: dict) -> list:
        """
        Returns the active tradable tokens from the DB whitelist.

        Only tokens present in the tradable_tokens table (active=1) are ever
        monitored or traded. Held positions in tokens NOT on the whitelist are
        still watched for exit signals (take-profit / stop-loss) to let existing
        positions close gracefully, but no new entries are opened for them.

        Falls back to the WATCH_TOKENS constant if the DB returns an empty list.
        """
        whitelist = get_tradable_tokens()
        if not whitelist:
            logger.warning("tradable_tokens table is empty — falling back to WATCH_TOKENS")
            whitelist = list(WATCH_TOKENS)

        # Also include any held tokens NOT on the whitelist so exits still work
        held_off_list = {
            asset
            for bal in (bnb_bal, polo_bal)
            for asset, qty in bal.items()
            if qty > 0 and asset not in STABLECOINS and asset != "USDT"
            and asset not in whitelist
        }
        if held_off_list:
            logger.info(
                f"Including {sorted(held_off_list)} in scan for exit checks "
                f"(held but not in whitelist)"
            )

        return whitelist + sorted(held_off_list)

    def _run_cycle(self) -> str:
        self.ledger.scan_count += 1
        results        = []
        signals_count  = 0
        arb_count      = 0
        trades_count   = 0

        # Open a scan row in the DB
        scan_id = db.scan_start()

        # Fetch balances once for both strategies
        try:
            bnb_bal  = self.binance.get_balances()
            polo_bal = self.poloniex.get_balances()
        except Exception as e:
            msg = f"⚠️ Balance fetch failed: {e}"
            logger.error(msg)
            self.notifier.send(msg)
            db.scan_finish(scan_id, notes=msg)
            return msg

        bnb_usdt   = bnb_bal.get("USDT", 0)
        polo_usdt  = polo_bal.get("USDT", 0)
        total_usdt = bnb_usdt + polo_usdt

        # ── Record start-of-day snapshot (idempotent — only saves once per day) ──
        db.snapshot_record_today(bnb_usdt, polo_usdt)

        # ── Portfolio equity snapshot (every 6h) ─────────────────────────────────
        self._maybe_record_portfolio_snapshot(bnb_bal, polo_bal, trigger="scheduled")

        # ── Daily loss limit guard ───────────────────────────────────────────────
        if self._is_daily_loss_limit_hit(total_usdt):
            msg = (
                f"🛑 *Daily loss limit reached* — halting new trades.\n"
                f"  Current total: `${total_usdt:,.2f}` USDT\n"
                f"  Loss limit: `${DAILY_LOSS_LIMIT:.2f}` USDT vs opening balance."
            )
            logger.warning(msg)
            self.notifier.send(msg)
            monitoring_msg = self._monitoring_mode(bnb_bal, polo_bal, total_usdt, scan_id)
            self._maybe_send_hourly_digest(bnb_bal, polo_bal)
            self._maybe_send_daily_report()
            return monitoring_msg

        # ── Determine mode based on per-exchange USDT balance ───────────────────
        # Momentum trades only on Binance, so check Binance USDT specifically.
        # Arbitrage also needs USDT on the buy-back side — checked per-opportunity.
        if bnb_usdt < MIN_USDT_TO_TRADE and polo_usdt < MIN_USDT_TO_TRADE:
            # Both dry — enter monitoring mode, don't open new trades
            monitoring_msg = self._monitoring_mode(bnb_bal, polo_bal, total_usdt, scan_id)
            self._maybe_send_hourly_digest(bnb_bal, polo_bal)
            self._maybe_send_daily_report()
            return monitoring_msg

        # ── Build dynamic scan list ──────────────────────────────────────────────
        scan_tokens = self._get_scan_targets(bnb_bal, polo_bal)
        logger.info(f"Scanning {len(scan_tokens)} tokens: {scan_tokens}")

        # ── Fetch snapshots once — shared by momentum entry + exit checks ────────
        try:
            snapshots = self.momentum.scan(tokens=scan_tokens)
        except Exception as e:
            snapshots = []
            logger.error(f"Snapshot fetch failed: {e}")

        # ── Strategy A-1: Exit Manager (take-profit / stop-loss) ─────────────────
        # Check every cycle regardless of Binance USDT level — we're closing positions.
        try:
            # Load cost-basis positions from DB as {token: {avg_cost_usdt, qty}}
            all_positions = {
                p["token"]: p
                for p in db.positions_get_all()
                if p.get("exchange") == "binance"
            }

            if all_positions and snapshots:
                exit_trades = self.momentum.check_exits(snapshots, bnb_bal, all_positions)
                for trade in exit_trades:
                    self.ledger.record_trade(trade)
                    order_id = db.order_create(
                        exchange       = "binance",
                        strategy       = "momentum",
                        side           = "sell",
                        token          = trade.token,
                        symbol         = f"{trade.token}USDT",
                        requested_qty  = trade.qty,
                    )
                    db.order_update(
                        order_id      = order_id,
                        status        = "filled" if trade.success else "failed",
                        fill_price    = trade.price,
                        filled_qty    = trade.qty,
                        filled_usdt   = trade.usdt,
                        fee_usdt      = trade.usdt * 0.001,
                        error_message = None if trade.success else trade.detail,
                    )
                    db.trade_insert(
                        exchange    = "binance",
                        strategy    = "momentum",
                        action      = trade.action,     # "take_profit" or "stop_loss"
                        token       = trade.token,
                        symbol      = f"{trade.token}USDT",
                        qty         = trade.qty,
                        price       = trade.price,
                        usdt_value  = trade.usdt,
                        status      = "success" if trade.success else "failed",
                        fee_usdt    = trade.usdt * 0.001,
                        order_id    = order_id,
                        detail      = trade.detail,
                    )
                    if trade.success:
                        db.position_update_sell("binance", trade.token, trade.qty, trade.price)
                        trades_count += 1
                        # Convert sell proceeds to USDC (gains wallet)
                        self._convert_gains_to_usdc(
                            trade.usdt,
                            reason=f"{trade.action.replace('_',' ')} {trade.token} — {trade.detail}"
                        )

                    self.notifier.send(trade.summary())
                    results.append(trade.summary())

        except Exception as e:
            logger.error(f"Exit manager error: {e}")
            self.notifier.send(f"⚠️ Exit manager error: {e}")

        # ── Strategy A-2: Momentum entries ───────────────────────────────────────
        # Only enter new positions when Binance has enough USDT.
        if bnb_usdt >= MIN_USDT_TO_TRADE:
            try:
                signals = self.momentum.evaluate(snapshots)

                for snap, signal in signals:
                    hours, change_pct, level = signal
                    self.ledger.record_signal(snap, signal)
                    signals_count += 1

                    # Persist signal to DB
                    sig_id = db.signal_insert(
                        scan_id    = scan_id,
                        token      = snap.token,
                        price_now  = snap.price_now,
                        change_pct = change_pct,
                        hours_ref  = hours,
                        threshold  = level,
                        price_6h   = snap.price_6h,
                        price_12h  = snap.price_12h,
                        price_24h  = snap.price_24h,
                    )

                    direction = "🟢 UP" if change_pct > 0 else "🔴 DOWN"
                    alert = (
                        f"📈 *Momentum Signal*\n"
                        f"  `{snap.token}/USDT` — {direction} `{change_pct:+.2f}%` in {hours}h\n"
                        f"  Now: `${snap.price_now:,.4f}`"
                    )

                    from agents.crypto_agent.strategy import ALERT_THRESHOLD, TRADE_THRESHOLD

                    if level < TRADE_THRESHOLD:
                        # 2% alert-only signal
                        self.notifier.send(alert + "\n  _(2% signal — monitoring, no action)_")
                        self.ledger.record_missed(f"{snap.token} {change_pct:+.2f}% — alert threshold only")
                        db.opportunity_insert(
                            scan_id     = scan_id,
                            strategy    = "momentum",
                            token       = snap.token,
                            executed    = False,
                            skip_reason = "2% threshold — alert only",
                        )
                    else:
                        # Block NEW entries on tokens not in the DB whitelist.
                        # (Off-list tokens appear in snapshots only for exit checks.)
                        whitelist = get_tradable_tokens() or list(WATCH_TOKENS)
                        if snap.token not in whitelist:
                            logger.info(
                                f"Skipping momentum entry for {snap.token} — not in tradable whitelist"
                            )
                            db.opportunity_insert(
                                scan_id     = scan_id,
                                strategy    = "momentum",
                                token       = snap.token,
                                executed    = False,
                                skip_reason = "not in tradable whitelist",
                            )
                            continue

                        # 3%+ signal → execute
                        self.notifier.send(alert + f"\n  ⚡ Executing trade (≥{level:.0f}% signal)...")

                        side = "buy" if change_pct < 0 else "sell"
                        order_id = db.order_create(
                            exchange       = "binance",
                            strategy       = "momentum",
                            side           = side,
                            token          = snap.token,
                            symbol         = f"{snap.token}USDT",
                            requested_usdt = None,
                        )

                        trade = self.momentum.execute(snap, signal, bnb_bal)
                        if trade:
                            self.ledger.record_trade(trade)
                            db.order_update(
                                order_id      = order_id,
                                status        = "filled" if trade.success else "failed",
                                fill_price    = trade.price,
                                filled_qty    = trade.qty,
                                filled_usdt   = trade.usdt,
                                fee_usdt      = trade.usdt * 0.001,
                                error_message = None if trade.success else trade.detail,
                            )
                            db.trade_insert(
                                exchange    = "binance",
                                strategy    = "momentum",
                                action      = trade.action,
                                token       = trade.token,
                                symbol      = f"{trade.token}USDT",
                                qty         = trade.qty,
                                price       = trade.price,
                                usdt_value  = trade.usdt,
                                status      = "success" if trade.success else "failed",
                                fee_usdt    = trade.usdt * 0.001,
                                order_id    = order_id,
                                signal_id   = sig_id,
                                detail      = trade.detail,
                            )
                            if trade.success:
                                db.signal_mark_acted(sig_id)
                                trades_count += 1
                                # Update cost basis
                                if trade.action == "buy":
                                    db.position_update_buy(
                                        "binance", trade.token, trade.qty, trade.price
                                    )
                                elif trade.action == "sell":
                                    db.position_update_sell(
                                        "binance", trade.token, trade.qty, trade.price
                                    )
                                    # Sell proceeds → USDC (gains wallet)
                                    self._convert_gains_to_usdc(
                                        trade.usdt,
                                        reason=f"momentum sell {trade.token} — {trade.detail}"
                                    )
                            self.notifier.send(trade.summary())
                            results.append(trade.summary())
                        else:
                            db.order_update(order_id=order_id, status="cancelled",
                                            error_message="execution skipped")
                            self.ledger.record_missed(f"{snap.token} — execution skipped")

            except Exception as e:
                logger.error(f"Momentum strategy error: {e}")
                self.notifier.send(f"⚠️ Momentum strategy error: {e}")

        # ── Strategy B: Pre-funded Arbitrage ─────────────────────────────────────
        try:
            opportunities, missed_arb = self.arbitrage.scan(bnb_bal, polo_bal, tokens=scan_tokens)

            # Log all missed arb opportunities to DB and ledger
            for miss_str in missed_arb:
                self.ledger.record_missed(miss_str)
                db.opportunity_insert(
                    scan_id     = scan_id,
                    strategy    = "arbitrage",
                    token       = miss_str.split("`")[1] if "`" in miss_str else "?",
                    executed    = False,
                    skip_reason = "no pre-funded position",
                )

            if not opportunities:
                logger.info("No executable arbitrage opportunities this cycle")
            else:
                for opp in opportunities[:3]:   # max 3 arb trades per cycle
                    self.ledger.record_arb(opp)
                    arb_count += 1

                    # Record the opportunity
                    db.opportunity_insert(
                        scan_id        = scan_id,
                        strategy       = "arbitrage",
                        token          = opp.token,
                        buy_exchange   = opp.buy_exchange,
                        sell_exchange  = opp.sell_exchange,
                        buy_price      = opp.buy_price,
                        sell_price     = opp.sell_price,
                        spread_pct     = opp.spread_pct,
                        net_spread_pct = opp.net_spread_pct,
                        usdt_available = opp.usdt_available,
                        token_qty      = opp.token_qty,
                        executed       = True,
                    )
                    self.notifier.send(opp.summary())

                    # Leg 1 = SELL (pre-funded), Leg 2 = BUY BACK
                    sell_order_id = db.order_create(
                        exchange      = opp.sell_exchange,
                        strategy      = "arbitrage",
                        side          = "sell",
                        token         = opp.token,
                        symbol        = f"{opp.token}USDT",
                        requested_qty = opp.token_qty,
                    )
                    buy_order_id = db.order_create(
                        exchange       = opp.buy_exchange,
                        strategy       = "arbitrage",
                        side           = "buy",
                        token          = opp.token,
                        symbol         = f"{opp.token}USDT",
                        requested_usdt = opp.usdt_available,
                    )

                    arb_results   = self.arbitrage.execute(opp)
                    arb_trade_ids = []

                    # arb_results[0] = sell leg, arb_results[1] = buy leg (if sell succeeded)
                    leg_order_ids = [sell_order_id, buy_order_id]
                    for i, r in enumerate(arb_results):
                        order_id = leg_order_ids[i]
                        db.order_update(
                            order_id      = order_id,
                            status        = "filled" if r.success else "failed",
                            fill_price    = r.price,
                            filled_qty    = r.qty,
                            filled_usdt   = r.usdt,
                            fee_usdt      = r.usdt * 0.001,
                            error_message = None if r.success else r.detail,
                        )
                        t_id = db.trade_insert(
                            exchange   = r.exchange,
                            strategy   = "arbitrage",
                            action     = r.action,
                            token      = r.token,
                            symbol     = f"{r.token}USDT",
                            qty        = r.qty,
                            price      = r.price,
                            usdt_value = r.usdt,
                            status     = "success" if r.success else "failed",
                            fee_usdt   = r.usdt * 0.001,
                            order_id   = order_id,
                            detail     = r.detail,
                        )
                        arb_trade_ids.append(t_id)
                        self.ledger.record_trade(r)
                        self.notifier.send(r.summary())
                        results.append(r.summary())
                        if r.success:
                            trades_count += 1
                            # Update cost basis for arb legs
                            if r.action == "arb_sell":
                                db.position_update_sell(r.exchange, r.token, r.qty, r.price)
                                # After the sell leg settles, the net spread profit
                                # (proceeds minus the buy-back cost) will land as
                                # USDT on the buy-back exchange. We convert the gross
                                # sell proceeds to USDC immediately after the sell leg;
                                # the buy-back (arb_buy) will then spend its own USDT.
                                self._convert_gains_to_usdc(
                                    r.usdt,
                                    reason=f"arb sell {r.token} {opp.sell_exchange.upper()}→{opp.buy_exchange.upper()} spread {opp.net_spread_pct:.2f}%"
                                )
                            elif r.action == "arb_buy":
                                db.position_update_buy(r.exchange, r.token, r.qty, r.price)

                    # Link sell and buy legs via arb_pair_id
                    if len(arb_trade_ids) == 2:
                        conn = db._connect()
                        try:
                            conn.execute("UPDATE trades SET arb_pair_id=? WHERE id=?",
                                         (arb_trade_ids[1], arb_trade_ids[0]))
                            conn.execute("UPDATE trades SET arb_pair_id=? WHERE id=?",
                                         (arb_trade_ids[0], arb_trade_ids[1]))
                            conn.commit()
                        finally:
                            conn.close()

        except Exception as e:
            logger.error(f"Arbitrage strategy error: {e}")
            self.notifier.send(f"⚠️ Arbitrage strategy error: {e}")

        # Close the scan row with final counts
        db.scan_finish(
            scan_id         = scan_id,
            tokens_checked  = len(scan_tokens),
            signals_found   = signals_count,
            arb_found       = arb_count,
            trades_executed = trades_count,
        )

        # ── Timed reports ────────────────────────────────────────────────────────
        self._maybe_send_hourly_digest(bnb_bal, polo_bal)
        self._maybe_send_daily_report()

        if not results:
            return f"Cycle #{self.ledger.scan_count} complete — no trades executed"
        return "\n\n".join(results)

    # ── Guard helpers ────────────────────────────────────────────────────────────

    def _maybe_record_portfolio_snapshot(
        self,
        bnb_bal:  dict,
        polo_bal: dict,
        trigger:  str = "scheduled",
    ):
        """
        Records a full portfolio valuation to the portfolio_snapshots table.
        On normal cycles: fires at most once every PORTFOLIO_SNAPSHOT_SEC (6h).
        On startup: always fires immediately (trigger='startup').
        Fetches live prices for all held tokens to compute USDT value.
        """
        now = time.time()
        if trigger != "startup" and (now - self._last_portfolio_snap_time) < PORTFOLIO_SNAPSHOT_SEC:
            return   # Too soon for a scheduled snapshot

        self._last_portfolio_snap_time = now

        # ── Price lookup for all held tokens ────────────────────────────────────
        all_tokens = (
            set(bnb_bal.keys()) | set(polo_bal.keys())
        ) - {"USDT"} - STABLECOINS

        try:
            prices = self.binance.get_prices_bulk(
                [f"{t}USDT" for t in all_tokens]
            )
        except Exception as e:
            logger.warning(f"Portfolio snapshot: price fetch failed: {e}")
            prices = {}

        def token_value(token: str, qty: float) -> float:
            return qty * prices.get(f"{token}USDT", 0)

        # ── Compute per-exchange values ─────────────────────────────────────────
        bnb_usdt         = bnb_bal.get("USDT", 0)
        polo_usdt        = polo_bal.get("USDT", 0)
        bnb_tokens_usdt  = sum(
            token_value(t, q) for t, q in bnb_bal.items() if t != "USDT"
        )
        polo_tokens_usdt = sum(
            token_value(t, q) for t, q in polo_bal.items() if t != "USDT"
        )

        # ── Build token breakdown for audit trail ───────────────────────────────
        breakdown = {
            "binance": {
                t: {
                    "qty":   q,
                    "price": prices.get(f"{t}USDT", 0),
                    "value": token_value(t, q),
                }
                for t, q in bnb_bal.items() if t != "USDT" and q > 0
            },
            "poloniex": {
                t: {
                    "qty":   q,
                    "price": prices.get(f"{t}USDT", 0),
                    "value": token_value(t, q),
                }
                for t, q in polo_bal.items() if t != "USDT" and q > 0
            },
        }

        snap_id = db.portfolio_snapshot_insert(
            trigger          = trigger,
            bnb_usdt         = bnb_usdt,
            polo_usdt        = polo_usdt,
            bnb_tokens_usdt  = bnb_tokens_usdt,
            polo_tokens_usdt = polo_tokens_usdt,
            token_breakdown  = breakdown,
        )

        total = bnb_usdt + polo_usdt + bnb_tokens_usdt + polo_tokens_usdt
        logger.info(
            f"Portfolio snapshot recorded (id={snap_id}, trigger={trigger}): "
            f"total=${total:.2f} "
            f"[BNB: ${bnb_usdt:.2f} USDT + ${bnb_tokens_usdt:.2f} tokens | "
            f"POLO: ${polo_usdt:.2f} USDT + ${polo_tokens_usdt:.2f} tokens]"
        )

    def _is_daily_loss_limit_hit(self, current_total_usdt: float) -> bool:
        """
        Returns True if today's loss vs opening balance exceeds DAILY_LOSS_LIMIT.
        Uses the daily_snapshots table as baseline. Safe to call every cycle.
        """
        snapshot = db.snapshot_get_today()
        if not snapshot:
            return False   # No baseline yet — first cycle of the day
        opening  = snapshot.get("total_usdt", 0)
        if opening <= 0:
            return False
        loss = opening - current_total_usdt
        if loss >= DAILY_LOSS_LIMIT:
            logger.warning(
                f"Daily loss limit: opening=${opening:.2f}, now=${current_total_usdt:.2f}, "
                f"loss=${loss:.2f} >= limit=${DAILY_LOSS_LIMIT:.2f}"
            )
            return True
        return False

    # ── Status helpers ───────────────────────────────────────────────────────────

    def _status_report(self) -> str:
        try:
            bnb_bal  = self.binance.get_balances()
            polo_bal = self.poloniex.get_balances()
        except Exception as e:
            return f"❌ Could not fetch balances: {e}"

        bnb_usdt  = bnb_bal.get("USDT", 0)
        polo_usdt = polo_bal.get("USDT", 0)

        bnb_tokens  = {k: v for k, v in bnb_bal.items()  if k != "USDT"}
        polo_tokens = {k: v for k, v in polo_bal.items() if k != "USDT"}

        lines = [
            f"🤖 *Crypto Agent Status*",
            f"  Running: `{'yes' if self._running else 'no'}`",
            f"  Scan interval: `{SCAN_INTERVAL_SEC // 60} min`",
            f"  Today's scans: `{self.ledger.scan_count}`",
            f"",
            f"💵 *Balances*",
            f"  Binance USDT:  `${bnb_usdt:,.2f}`",
            f"  Poloniex USDT: `${polo_usdt:,.2f}`",
        ]

        if bnb_tokens:
            lines.append(f"\n  *Binance tokens:*")
            for t, qty in list(bnb_tokens.items())[:10]:
                lines.append(f"    `{t}`: {qty:.6f}")

        if polo_tokens:
            lines.append(f"\n  *Poloniex tokens:*")
            for t, qty in list(polo_tokens.items())[:10]:
                lines.append(f"    `{t}`: {qty:.6f}")

        return "\n".join(lines)

    def _balances_report(self) -> str:
        """
        Dedicated balance formatter — richer than _status_report().
        Shows both exchanges side-by-side with USDT values for each token.
        """
        try:
            bnb_bal  = self.binance.get_balances()
            polo_bal = self.poloniex.get_balances()
        except Exception as e:
            return f"❌ Could not fetch balances: {e}"

        # Fetch current prices for held tokens to show USDT values
        all_tokens = set(
            list(bnb_bal.keys()) + list(polo_bal.keys())
        ) - {"USDT"}
        symbols    = [f"{t}USDT" for t in all_tokens]
        try:
            prices = self.binance.get_prices_bulk(symbols)
        except Exception:
            prices = {}

        def token_value(token: str, qty: float) -> float:
            if token == "USDT":
                return qty
            p = prices.get(f"{token}USDT", 0)
            return qty * p

        def fmt_exchange(name: str, bal: dict) -> list:
            usdt = bal.get("USDT", 0)
            tokens = {k: v for k, v in bal.items() if k != "USDT"}
            total_val = usdt + sum(token_value(t, q) for t, q in tokens.items())
            rows = [
                f"*{name}*  (total ≈ `${total_val:,.2f} USDT`)",
                f"  💵 USDT: `${usdt:,.2f}`",
            ]
            for token, qty in sorted(tokens.items()):
                val = token_value(token, qty)
                rows.append(f"  `{token}`: `{qty:.6f}` ≈ `${val:,.2f}`")
            return rows

        lines = ["💰 *Portfolio Balances*", ""]
        lines += fmt_exchange("Binance", bnb_bal)
        lines += [""]
        lines += fmt_exchange("Poloniex", polo_bal)

        # Combined totals
        bnb_total  = bnb_bal.get("USDT", 0)  + sum(
            token_value(t, q) for t, q in bnb_bal.items()  if t != "USDT"
        )
        polo_total = polo_bal.get("USDT", 0) + sum(
            token_value(t, q) for t, q in polo_bal.items() if t != "USDT"
        )
        lines += [
            "",
            f"📊 *Combined portfolio: `${bnb_total + polo_total:,.2f} USDT`*",
        ]

        return "\n".join(lines)

    def _query_balance(self, question: str) -> str:
        """
        Answer a natural language balance question.
        Fetches live data, builds a context block, then asks Claude to answer.
        Claude only has the numbers — it cannot hallucinate them.
        """
        import anthropic as _anthropic
        import os as _os

        # 1. Fetch live data
        try:
            bnb_bal  = self.binance.get_balances()
            polo_bal = self.poloniex.get_balances()
        except Exception as e:
            return f"❌ Could not fetch balances to answer your question: {e}"

        # Fetch prices for value estimation
        all_tokens = set(list(bnb_bal.keys()) + list(polo_bal.keys())) - {"USDT"}
        try:
            prices = self.binance.get_prices_bulk(
                [f"{t}USDT" for t in all_tokens]
            )
        except Exception:
            prices = {}

        def val(token: str, qty: float) -> float:
            return qty if token == "USDT" else qty * prices.get(f"{token}USDT", 0)

        # 2. Build a structured context string for Claude
        bnb_lines  = [f"  {t}: {q:.6f} (≈${val(t,q):,.2f} USDT)" for t, q in bnb_bal.items()]
        polo_lines = [f"  {t}: {q:.6f} (≈${val(t,q):,.2f} USDT)" for t, q in polo_bal.items()]

        bnb_total  = sum(val(t, q) for t, q in bnb_bal.items())
        polo_total = sum(val(t, q) for t, q in polo_bal.items())

        context = (
            f"LIVE EXCHANGE BALANCES (fetched right now):\n\n"
            f"BINANCE (total ≈ ${bnb_total:,.2f} USDT):\n"
            + "\n".join(bnb_lines) +
            f"\n\nPOLONIEX (total ≈ ${polo_total:,.2f} USDT):\n"
            + "\n".join(polo_lines) +
            f"\n\nCOMBINED TOTAL: ≈ ${bnb_total + polo_total:,.2f} USDT"
        )

        # 3. Ask Claude to answer the specific question using only this data
        system = (
            "You are the crypto portfolio assistant for Márlyson Silva. "
            "You have been given live balance data from his Binance and Poloniex accounts. "
            "Answer the user's question using ONLY the data provided. "
            "Be concise and precise. Use Telegram Markdown formatting. "
            "Never invent numbers. If the data doesn't contain what they asked, say so clearly."
        )
        user_msg = f"{context}\n\nUser question: {question}"

        try:
            client = _anthropic.Anthropic(api_key=_os.environ["ANTHROPIC_API_KEY"])
            resp   = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=800,
                system=system,
                messages=[{"role": "user", "content": user_msg}],
            )
            return resp.content[0].text
        except Exception as e:
            # Fallback: return raw data if Claude is unavailable
            logger.warning(f"Claude unavailable for query_balance: {e}")
            return self._balances_report()

    def _maybe_send_daily_report(self):
        now  = datetime.now(timezone.utc)
        date = now.strftime("%Y-%m-%d")
        if (now.hour == DAILY_REPORT_HOUR
                and now.minute >= DAILY_REPORT_MIN
                and self._last_report_date != date):
            self._last_report_date = date
            report = self.ledger.daily_report()
            self.notifier.send(report)
            self.ledger.reset()

    def _maybe_send_hourly_digest(self, bnb_bal: dict, polo_bal: dict):
        """
        Sends a concise strategic digest at most once per hour.
        Only sends if there is something meaningful to report:
        signals, arb spreads, or trades since the last digest.
        """
        now = time.time()
        if now - self._last_digest_time < HOURLY_DIGEST_SEC:
            return  # Not yet time

        self._last_digest_time = now
        digest = self._hourly_digest(bnb_bal, polo_bal)
        self.notifier.send(digest)
        self.ledger.flush_digest()

    def _hourly_digest(self, bnb_bal: dict, polo_bal: dict) -> str:
        """
        Build a concise strategic summary for the last ~1 hour.
        Shows: balances, top signal, best arb spread, trade count.
        """
        now_str = datetime.now(timezone.utc).strftime("%H:%M UTC")

        bnb_usdt  = bnb_bal.get("USDT", 0)
        polo_usdt = polo_bal.get("USDT", 0)
        total_usdt = bnb_usdt + polo_usdt

        lines = [
            f"⏰ *Hourly Digest — {now_str}*",
            f"",
            f"💵 USDT: `${bnb_usdt:,.2f}` Binance + `${polo_usdt:,.2f}` Poloniex = `${total_usdt:,.2f}` total",
        ]

        # Top momentum signal in the last hour
        if self.ledger._digest_signals:
            best_snap, best_sig = max(
                self.ledger._digest_signals,
                key=lambda x: abs(x[1][1])
            )
            hours, change_pct, _ = best_sig
            direction = "🟢" if change_pct > 0 else "🔴"
            lines.append(
                f"📈 Best signal: {direction} `{best_snap.token}` "
                f"`{change_pct:+.2f}%` in {hours}h @ `${best_snap.price_now:,.4f}`"
            )
        else:
            lines.append("📈 No momentum signals this hour")

        # Best arb spread seen
        if self.ledger._best_spread > 0:
            lines.append(
                f"🔀 Best arb spread: `{self.ledger._best_spread:.2f}%` net"
            )
        else:
            lines.append("🔀 No arb opportunities this hour")

        # Trade count
        successful = [t for t in self.ledger._digest_trades if t.success]
        failed     = [t for t in self.ledger._digest_trades if not t.success]
        lines.append(
            f"📊 Trades: `{len(successful)}` executed, `{len(failed)}` failed"
        )

        # USDT mode indicator
        if total_usdt < MIN_USDT_TO_TRADE:
            lines.append(f"\n⚠️ _Monitoring mode — USDT < ${MIN_USDT_TO_TRADE:.0f}. Watching open positions._")
        else:
            lines.append(f"\n✅ _Active trading — scanning top-volume tokens_")

        return "\n".join(lines)

    def _monitoring_mode(
        self,
        bnb_bal: dict,
        polo_bal: dict,
        total_usdt: float,
        scan_id: int,
    ) -> str:
        """
        Called when total USDT < MIN_USDT_TO_TRADE.
        Checks open orders in the DB, reports status on each.
        No new trades are opened.
        """
        logger.info(f"Monitoring mode: USDT=${total_usdt:.2f} < ${MIN_USDT_TO_TRADE}")

        # Fetch open orders from DB
        open_orders_report = db.report_open_orders()

        # Check current prices for tokens we hold to see if we can close
        held_tokens = {
            asset for bal in (bnb_bal, polo_bal)
            for asset in bal
            if asset not in STABLECOINS and asset != "USDT" and bal[asset] > 0
        }

        lines = [
            f"👀 *Monitoring Mode* (USDT: `${total_usdt:.2f}` < `${MIN_USDT_TO_TRADE:.0f}` threshold)",
            f"",
        ]

        if held_tokens:
            # Fetch current prices for held tokens
            symbols = [f"{t}USDT" for t in held_tokens]
            try:
                prices = self.binance.get_prices_bulk(symbols)
            except Exception:
                prices = {}

            lines.append("*Currently held positions:*")
            for token in sorted(held_tokens):
                bnb_qty  = bnb_bal.get(token, 0)
                polo_qty = polo_bal.get(token, 0)
                price    = prices.get(f"{token}USDT", 0)
                total_qty = bnb_qty + polo_qty
                val = total_qty * price
                loc = []
                if bnb_qty > 0:
                    loc.append(f"Binance: `{bnb_qty:.6f}`")
                if polo_qty > 0:
                    loc.append(f"Poloniex: `{polo_qty:.6f}`")
                lines.append(
                    f"  `{token}`: {' | '.join(loc)} ≈ `${val:,.2f} USDT`"
                )
        else:
            lines.append("_No token positions held — all in USDT or pending settlement._")

        if open_orders_report and open_orders_report.strip() != "No open orders.":
            lines += ["", "*Open orders in DB:*", open_orders_report]

        db.scan_finish(scan_id, notes=f"monitoring_mode usdt={total_usdt:.2f}")
        return "\n".join(lines)

    def _on_demand_report(self, limit: int = 10) -> str:
        """
        On-demand report: last N trades + today's daily summary.
        """
        today      = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        trade_hist = db.report_trade_history(limit)
        daily_sum  = self.ledger.daily_report()

        return (
            f"📋 *On-Demand Report — {today}*\n\n"
            f"*Last {limit} Operations:*\n"
            f"{trade_hist}\n\n"
            f"──────────────────\n"
            f"{daily_sum}"
        )

    # ── USDT → USDC gain conversion ───────────────────────────────────────────────

    def _convert_gains_to_usdc(self, usdt_gain: float, reason: str = "") -> Optional[str]:
        """
        After a successful sell, convert the USDT proceeds to USDC on Binance.

        Design rationale:
          - USDT is the trading capital (buys come from here).
          - USDC is the gains wallet (only grows from trade profits).
          - Glancing at USDC balance = instant P&L read with no math required.

        We buy USDC with 95% of the gross sell proceeds, keeping 5% as USDT
        buffer to cover fees and the next buy cycle.  If the calculated USDT
        amount is below MIN_TRADE_USDT we skip the conversion to avoid dust.

        Returns a short status string for Telegram, or None if skipped.
        """
        usdt_to_convert = round(usdt_gain * 0.95, 2)
        if usdt_to_convert < MIN_TRADE_USDT:
            logger.info(
                f"USDC conversion skipped — gain ${usdt_gain:.2f} "
                f"(${usdt_to_convert:.2f} after buffer) < min ${MIN_TRADE_USDT}"
            )
            return None

        try:
            # market_buy on USDCUSDT spends USDT_to_convert USDT and receives USDC
            order = self.binance.market_buy("USDCUSDT", usdt_to_convert)
            usdc_received = float(order.get("executedQty", usdt_to_convert))
            msg = (
                f"🏦 *Gain converted to USDC*\n"
                f"  `${usdt_to_convert:.2f} USDT` → `{usdc_received:.2f} USDC`\n"
                f"  _{reason}_"
            )
            logger.info(f"USDC conversion: ${usdt_to_convert:.2f} USDT → {usdc_received:.2f} USDC")
            self.notifier.send(msg)
            return msg
        except Exception as e:
            logger.error(f"USDC conversion failed: {e}")
            self.notifier.send(f"⚠️ USDC conversion failed (${usdt_to_convert:.2f} USDT): {e}")
            return None

    # ── Scheduler ────────────────────────────────────────────────────────────────

    def start_scheduler(self):
        if self._running:
            return
        self._running = True

        # ── Startup portfolio snapshot ───────────────────────────────────────────
        try:
            bnb_bal  = self.binance.get_balances()
            polo_bal = self.poloniex.get_balances()
            self._maybe_record_portfolio_snapshot(bnb_bal, polo_bal, trigger="startup")
        except Exception as e:
            logger.warning(f"Startup portfolio snapshot failed: {e}")

        active_tokens = get_tradable_tokens() or list(WATCH_TOKENS)
        self.notifier.send(
            f"🚀 *Crypto Agent started*\n"
            f"  Scan interval: every `{SCAN_INTERVAL_SEC // 60} min`\n"
            f"  Strategies: Momentum + Cross-Exchange Arbitrage\n"
            f"  Token whitelist ({len(active_tokens)}): `{'`, `'.join(active_tokens)}`\n"
            f"  Capital: USDT → buys | Gains: USDC → sell proceeds\n"
            f"  Hourly digest: every `{HOURLY_DIGEST_SEC // 60} min`\n"
            f"  Portfolio snapshot: every `{PORTFOLIO_SNAPSHOT_SEC // 3600}h` + on startup\n"
            f"  Trading mode: USDT ≥ `${MIN_USDT_TO_TRADE:.0f}` | Monitoring mode: USDT < `${MIN_USDT_TO_TRADE:.0f}`"
        )
        t = threading.Thread(target=self._scheduler_loop, daemon=True)
        t.start()
        logger.info("CryptoAgent scheduler started")

    def stop_scheduler(self):
        self._running = False
        logger.info("CryptoAgent scheduler stopped")

    def _scheduler_loop(self):
        while self._running:
            try:
                self._run_cycle()
            except Exception as e:
                logger.error(f"Scheduler cycle error: {e}")
                self.notifier.send(f"⚠️ Crypto agent cycle error: {e}")
            time.sleep(SCAN_INTERVAL_SEC)


# ── Standalone entry ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    agent = CryptoAgent()
    agent.start_scheduler()
    # Keep main thread alive
    while True:
        time.sleep(60)
