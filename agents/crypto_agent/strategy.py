"""
strategy.py — Trading strategy engine for the crypto agent.

Two independent strategies run every cycle:

STRATEGY A — Momentum / Mean-Reversion
  • Scans top-volume tokens + held positions every cycle
  • Compares current price against 6h, 12h and 24h ago
  • Signal thresholds (revised):
      2% move  → alert only, no trade (was the old execution threshold — now just noise filter)
      3% move  → execute buy (dip) or sell (strength)
  • Exit logic (checked every cycle for held positions on Binance):
      Take-profit: current price ≥ avg_cost × (1 + TAKE_PROFIT_PCT)  → SELL
      Stop-loss:   current price ≤ avg_cost × (1 - STOP_LOSS_PCT)    → SELL
  • Only trades when Binance USDT ≥ MIN_TRADE_USDT (per-exchange check)

STRATEGY B — Pre-funded Cross-Exchange Arbitrage (Binance ↔ Poloniex)
  • ONLY executes when the token is already held on the sell-side exchange
  • No USDT-funded cross-exchange leg — that requires token transfer which
    takes minutes and the spread is gone by then
  • Scans all common tokens on both exchanges
  • Net spread > MIN_SPREAD_PCT after fees → sell on expensive side,
    buy back on cheap side to rebalance (token-neutral, USDT-positive)
  • Logs missed opportunities (spread found but no pre-funded token)
"""

import logging
from dataclasses import dataclass
from typing import Optional

from agents.crypto_agent.exchange import (
    BinanceClient, PoloniexClient,
    WATCH_TOKENS, STABLECOINS,
    MIN_TRADE_USDT, TOTAL_FEE,
    TOP_VOLUME_COUNT,
)

logger = logging.getLogger(__name__)

# ── Config ──────────────────────────────────────────────────────────────────────

# Minimum net spread (after fees) to trigger arbitrage
MIN_SPREAD_PCT   = 0.5    # 0.5% net — covers fees (0.1% Binance + 0.2% Poloniex) + margin

# Momentum signal thresholds (percent)
ALERT_THRESHOLD  = 2.0    # 2% → Telegram alert only, no trade
TRADE_THRESHOLD  = 3.0    # 3% → execute buy/sell

# Exit thresholds (applied every cycle against cost basis)
TAKE_PROFIT_PCT  = 0.03   # +3% above avg cost → take profit
STOP_LOSS_PCT    = 0.05   # -5% below avg cost → cut loss

# Max USDT to deploy per single momentum trade leg
MAX_TRADE_USDT   = 20.0


# ── Data classes ─────────────────────────────────────────────────────────────────

@dataclass
class PriceSnapshot:
    token:     str
    price_now: float
    price_6h:  Optional[float]
    price_12h: Optional[float]
    price_24h: Optional[float]

    def change_pct(self, hours: int) -> Optional[float]:
        ref = {6: self.price_6h, 12: self.price_12h, 24: self.price_24h}.get(hours)
        if ref and ref > 0:
            return (self.price_now - ref) / ref * 100
        return None

    def highest_signal(self) -> Optional[tuple]:
        """
        Returns (hours, change_pct, level) for the strongest signal, or None.
        level is the threshold bucket: ALERT_THRESHOLD or TRADE_THRESHOLD.
        Only returns signals at or above ALERT_THRESHOLD (2%).
        """
        best = None
        for h in [6, 12, 24]:
            pct = self.change_pct(h)
            if pct is None:
                continue
            # Check from highest threshold down
            for lvl in sorted([ALERT_THRESHOLD, TRADE_THRESHOLD], reverse=True):
                if abs(pct) >= lvl:
                    if best is None or abs(pct) > abs(best[1]):
                        best = (h, pct, lvl)
                    break
        return best


@dataclass
class ArbitrageOpportunity:
    token:           str
    buy_exchange:    str    # "binance" or "poloniex"
    sell_exchange:   str
    buy_price:       float
    sell_price:      float
    spread_pct:      float
    net_spread_pct:  float
    token_qty:       float  # quantity to move (already held on sell side)
    usdt_available:  float  # estimated proceeds (token_qty × sell_price)
    funded_by:       str    # "token" — always token-funded now

    def summary(self) -> str:
        return (
            f"🔀 *Arbitrage* `{self.token}/USDT`\n"
            f"  Sell `{self.token_qty:.6f}` on {self.sell_exchange.upper()} @ `${self.sell_price:,.4f}`\n"
            f"  Buy back on {self.buy_exchange.upper()} @ `${self.buy_price:,.4f}`\n"
            f"  Spread: `{self.spread_pct:.2f}%` | Net after fees: `{self.net_spread_pct:.2f}%`\n"
            f"  Est. gain: `~${self.usdt_available * self.net_spread_pct / 100:.2f} USDT`"
        )


@dataclass
class TradeResult:
    action:   str    # "buy" | "sell" | "arb_buy" | "arb_sell" | "take_profit" | "stop_loss"
    exchange: str
    token:    str
    qty:      float
    price:    float
    usdt:     float
    success:  bool
    detail:   str = ""

    def summary(self) -> str:
        status = "✅" if self.success else "❌"
        return (
            f"{status} *{self.action.upper()}* `{self.token}` on {self.exchange.upper()}\n"
            f"  Qty: `{self.qty:.6f}` @ `${self.price:,.4f}` = `${self.usdt:.2f} USDT`\n"
            f"  {self.detail}"
        )


# ── Strategy A — Momentum + Exit Manager ────────────────────────────────────────

class MomentumStrategy:

    def __init__(self, binance: BinanceClient):
        self.binance = binance

    def scan(self, tokens: Optional[list] = None) -> list:
        """
        Fetch current + historical prices for the given token list.
        If tokens is None, falls back to WATCH_TOKENS (static default).
        Returns list of PriceSnapshot.
        """
        if tokens is None:
            tokens = WATCH_TOKENS

        snapshots = []
        symbols   = [f"{t}USDT" for t in tokens]

        # Bulk fetch current prices
        current = self.binance.get_prices_bulk(symbols)

        for token in tokens:
            symbol    = f"{token}USDT"
            price_now = current.get(symbol)
            if not price_now:
                logger.warning(f"No current price for {symbol}")
                continue

            snap = PriceSnapshot(
                token     = token,
                price_now = price_now,
                price_6h  = self.binance.get_price_at_hours_ago(symbol, 6),
                price_12h = self.binance.get_price_at_hours_ago(symbol, 12),
                price_24h = self.binance.get_price_at_hours_ago(symbol, 24),
            )
            snapshots.append(snap)

        return snapshots

    def evaluate(self, snapshots: list) -> list:
        """
        Returns list of (PriceSnapshot, signal_tuple) for tokens with signals ≥ 2%.
        signal_tuple = (hours, change_pct, threshold_level)
        Sorted by absolute change descending.
        """
        signals = []
        for snap in snapshots:
            sig = snap.highest_signal()
            if sig:
                signals.append((snap, sig))
        signals.sort(key=lambda x: abs(x[1][1]), reverse=True)
        return signals

    def check_exits(
        self,
        snapshots: list,
        binance_balances: dict,
        positions: dict,         # {token: {"avg_cost_usdt": float, "qty": float}}
    ) -> list:
        """
        Check every held Binance token against take-profit and stop-loss levels.
        Returns list of TradeResult for any exits triggered.
        positions is {token: position_dict} from the DB.
        """
        exits = []
        for snap in snapshots:
            pos = positions.get(snap.token)
            if not pos or pos.get("qty", 0) <= 0:
                continue

            avg_cost  = pos["avg_cost_usdt"]
            held_qty  = pos["qty"]
            if avg_cost <= 0:
                continue

            current_price = snap.price_now
            pnl_pct = (current_price - avg_cost) / avg_cost

            # Take-profit
            if pnl_pct >= TAKE_PROFIT_PCT:
                result = self._sell_position(
                    snap, held_qty, binance_balances,
                    reason=f"take-profit ({pnl_pct:+.2f}% vs avg ${avg_cost:,.4f})"
                )
                if result:
                    result.action = "take_profit"
                    exits.append(result)

            # Stop-loss
            elif pnl_pct <= -STOP_LOSS_PCT:
                result = self._sell_position(
                    snap, held_qty, binance_balances,
                    reason=f"stop-loss ({pnl_pct:+.2f}% vs avg ${avg_cost:,.4f})"
                )
                if result:
                    result.action = "stop_loss"
                    exits.append(result)

        return exits

    def _sell_position(
        self,
        snap: PriceSnapshot,
        held_qty: float,
        balances: dict,
        reason: str,
    ) -> Optional[TradeResult]:
        """Sell the entire held position on Binance."""
        symbol   = f"{snap.token}USDT"
        sell_qty = min(held_qty, balances.get(snap.token, 0))

        if sell_qty * snap.price_now < MIN_TRADE_USDT:
            return TradeResult(
                action="sell", exchange="binance", token=snap.token,
                qty=sell_qty, price=snap.price_now,
                usdt=sell_qty * snap.price_now,
                success=False,
                detail=f"Below min trade size — {reason}"
            )
        try:
            self.binance.market_sell(symbol, round(sell_qty, 6))
            return TradeResult(
                action="sell", exchange="binance", token=snap.token,
                qty=sell_qty, price=snap.price_now,
                usdt=sell_qty * snap.price_now,
                success=True,
                detail=reason,
            )
        except Exception as e:
            return TradeResult(
                action="sell", exchange="binance", token=snap.token,
                qty=0, price=snap.price_now, usdt=0,
                success=False, detail=f"{reason} — order failed: {e}"
            )

    def execute(
        self,
        snap: PriceSnapshot,
        signal: tuple,
        balances: dict,
    ) -> Optional[TradeResult]:
        """
        Execute a momentum entry trade.
        - Price down ≥ TRADE_THRESHOLD (3%) → BUY the dip on Binance
        - Price up   ≥ TRADE_THRESHOLD (3%) → SELL into strength on Binance
        - 2% signals (ALERT_THRESHOLD) → return None (alert only, no trade)
        Requires Binance USDT ≥ MIN_TRADE_USDT for buys.
        """
        hours, change_pct, level = signal

        if level < TRADE_THRESHOLD:
            return None   # 2% signal: alert only

        symbol    = f"{snap.token}USDT"
        usdt_bal  = balances.get("USDT", 0)
        token_bal = balances.get(snap.token, 0)

        if change_pct <= -TRADE_THRESHOLD:
            # BUY the dip — requires Binance USDT
            # Start at 20% of balance, but ensure we always meet MIN_TRADE_USDT.
            # Cap at MAX_TRADE_USDT to avoid over-sizing a single entry.
            usdt_to_spend = min(MAX_TRADE_USDT, max(usdt_bal * 0.20, MIN_TRADE_USDT))
            if usdt_bal < MIN_TRADE_USDT:
                return TradeResult(
                    action="buy", exchange="binance", token=snap.token,
                    qty=0, price=snap.price_now, usdt=usdt_bal,
                    success=False,
                    detail=f"Insufficient Binance USDT (${usdt_bal:.2f} available, need ${MIN_TRADE_USDT:.2f})"
                )
            # Never spend more than the available balance
            usdt_to_spend = min(usdt_to_spend, usdt_bal)
            try:
                order = self.binance.market_buy(symbol, usdt_to_spend)
                qty   = float(order.get("executedQty", 0))
                return TradeResult(
                    action="buy", exchange="binance", token=snap.token,
                    qty=qty, price=snap.price_now, usdt=usdt_to_spend,
                    success=True,
                    detail=f"Dip buy — {hours}h change: {change_pct:.2f}%"
                )
            except Exception as e:
                return TradeResult(
                    action="buy", exchange="binance", token=snap.token,
                    qty=0, price=snap.price_now, usdt=usdt_to_spend,
                    success=False, detail=str(e)
                )

        elif change_pct >= TRADE_THRESHOLD:
            # SELL into strength — only if we hold the token.
            # Try 20% first; escalate to 50% then 100% of held qty until
            # the notional value meets MIN_TRADE_USDT.  This prevents small
            # positions from being permanently stuck as untradeable dust.
            position_value = token_bal * snap.price_now
            if position_value < MIN_TRADE_USDT:
                return TradeResult(
                    action="sell", exchange="binance", token=snap.token,
                    qty=token_bal, price=snap.price_now,
                    usdt=position_value,
                    success=False,
                    detail=f"Position too small to sell — {snap.token} total value ${position_value:.2f} < ${MIN_TRADE_USDT:.2f} min"
                )

            for pct in (0.20, 0.50, 1.0):
                qty_to_sell = min(token_bal * pct, MAX_TRADE_USDT / snap.price_now)
                if qty_to_sell * snap.price_now >= MIN_TRADE_USDT:
                    break
            else:
                qty_to_sell = token_bal   # sell everything as last resort

            qty_to_sell = min(qty_to_sell, token_bal)   # never exceed held qty

            try:
                self.binance.market_sell(symbol, round(qty_to_sell, 6))
                return TradeResult(
                    action="sell", exchange="binance", token=snap.token,
                    qty=qty_to_sell, price=snap.price_now,
                    usdt=qty_to_sell * snap.price_now,
                    success=True,
                    detail=f"Strength sell — {hours}h change: {change_pct:.2f}%"
                )
            except Exception as e:
                return TradeResult(
                    action="sell", exchange="binance", token=snap.token,
                    qty=0, price=snap.price_now, usdt=0,
                    success=False, detail=str(e)
                )

        return None


# ── Strategy B — Pre-funded Cross-Exchange Arbitrage ─────────────────────────────

class ArbitrageStrategy:
    """
    IMPORTANT: Only executes arbitrage when the token is already held
    on the sell-side exchange. This avoids the cross-exchange transfer
    problem that makes USDT-funded arb impractical.

    Logic:
      1. Find tokens listed on both exchanges with spread > MIN_SPREAD_PCT
      2. Check if we hold that token on the more expensive exchange
      3. If yes: sell there, buy back on the cheaper exchange
         → We end up with the same quantity but more USDT (the spread profit)
      4. Log missed opportunities where spread exists but no pre-funded position
    """

    def __init__(self, binance: BinanceClient, poloniex: PoloniexClient):
        self.binance  = binance
        self.poloniex = poloniex

    def scan(
        self,
        binance_balances:  dict,
        poloniex_balances: dict,
        tokens: Optional[list] = None,
    ) -> tuple:
        """
        Returns (opportunities, missed) where:
          opportunities — list of ArbitrageOpportunity ready to execute
          missed        — list of str descriptions of spreads found but not executable
        """
        if tokens is None:
            tokens = WATCH_TOKENS

        all_bnb  = self.binance.get_prices_bulk([f"{t}USDT" for t in tokens])
        all_polo = self.poloniex.get_all_prices()

        opportunities = []
        missed        = []

        for token in tokens:
            bnb_symbol  = f"{token}USDT"
            polo_symbol = f"{token}_USDT"

            bnb_price  = all_bnb.get(bnb_symbol)
            polo_price = all_polo.get(polo_symbol)

            if not bnb_price or not polo_price:
                continue

            low_p, high_p   = min(bnb_price, polo_price), max(bnb_price, polo_price)
            spread_pct       = (high_p - low_p) / low_p * 100
            net_spread_pct   = spread_pct - (TOTAL_FEE * 100)

            if net_spread_pct < MIN_SPREAD_PCT:
                continue

            # Determine which exchange is expensive (sell side)
            if bnb_price > polo_price:
                sell_ex, buy_ex = "binance", "poloniex"
                sell_price, buy_price = bnb_price, polo_price
                token_on_sell = binance_balances.get(token, 0)
            else:
                sell_ex, buy_ex = "poloniex", "binance"
                sell_price, buy_price = polo_price, bnb_price
                token_on_sell = poloniex_balances.get(token, 0)

            token_value = token_on_sell * sell_price

            if token_value < MIN_TRADE_USDT:
                # Spread is real but we don't have pre-funded tokens — log as missed
                missed.append(
                    f"`{token}` spread `{net_spread_pct:.2f}%` net "
                    f"(sell {sell_ex.upper()} @ ${sell_price:,.4f}) — "
                    f"no pre-funded position (${token_value:.2f} held)"
                )
                continue

            # Size: up to 20% of held quantity, capped at MAX_TRADE_USDT
            token_qty      = min(token_on_sell * 0.20, MAX_TRADE_USDT / sell_price)
            usdt_available = token_qty * sell_price

            if usdt_available < MIN_TRADE_USDT:
                continue

            opportunities.append(ArbitrageOpportunity(
                token          = token,
                buy_exchange   = buy_ex,
                sell_exchange  = sell_ex,
                buy_price      = buy_price,
                sell_price     = sell_price,
                spread_pct     = spread_pct,
                net_spread_pct = net_spread_pct,
                token_qty      = token_qty,
                usdt_available = usdt_available,
                funded_by      = "token",
            ))

        opportunities.sort(key=lambda o: o.net_spread_pct, reverse=True)
        return opportunities, missed

    def execute(self, opp: ArbitrageOpportunity) -> list:
        """
        Execute both legs of the arbitrage.
        Leg 1: Sell on the expensive exchange (we already hold the token there).
        Leg 2: Buy back on the cheap exchange (nets out quantity, captures spread).
        Returns list of TradeResult (both legs).
        """
        results = []

        # ── Leg 1: Sell on expensive side (pre-funded) ──────────────────────────
        try:
            if opp.sell_exchange == "binance":
                self.binance.market_sell(f"{opp.token}USDT", round(opp.token_qty, 6))
            else:
                self.poloniex.market_sell(f"{opp.token}_USDT", round(opp.token_qty, 8))

            proceeds = opp.token_qty * opp.sell_price
            results.append(TradeResult(
                action="arb_sell", exchange=opp.sell_exchange,
                token=opp.token, qty=opp.token_qty,
                price=opp.sell_price, usdt=proceeds,
                success=True,
                detail=f"Arb leg 1 — sell @ ${opp.sell_price:,.4f} | spread {opp.net_spread_pct:.2f}%"
            ))

        except Exception as e:
            results.append(TradeResult(
                action="arb_sell", exchange=opp.sell_exchange,
                token=opp.token, qty=0,
                price=opp.sell_price, usdt=0,
                success=False, detail=str(e)
            ))
            return results   # abort — don't buy if sell failed

        # ── Leg 2: Buy back on cheap side ───────────────────────────────────────
        proceeds_usdt = opp.token_qty * opp.sell_price * (1 - TOTAL_FEE)
        try:
            if opp.buy_exchange == "binance":
                order    = self.binance.market_buy(f"{opp.token}USDT", proceeds_usdt)
                bought_qty = float(order.get("executedQty", proceeds_usdt / opp.buy_price))
            else:
                order      = self.poloniex.market_buy(f"{opp.token}_USDT", proceeds_usdt)
                bought_qty = proceeds_usdt / opp.buy_price

            results.append(TradeResult(
                action="arb_buy", exchange=opp.buy_exchange,
                token=opp.token, qty=bought_qty,
                price=opp.buy_price, usdt=proceeds_usdt,
                success=True,
                detail=f"Arb leg 2 — buy back @ ${opp.buy_price:,.4f} | est. gain ${proceeds_usdt * opp.net_spread_pct / 100:.2f}"
            ))

        except Exception as e:
            results.append(TradeResult(
                action="arb_buy", exchange=opp.buy_exchange,
                token=opp.token, qty=0,
                price=opp.buy_price, usdt=proceeds_usdt,
                success=False, detail=str(e)
            ))

        return results
