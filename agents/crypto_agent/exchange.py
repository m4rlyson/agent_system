"""
exchange.py — Unified API wrappers for Binance and Poloniex.

All exchange interaction lives here. The agent and strategy modules
import from this file — never call exchange APIs directly elsewhere.
"""

import math
import os
import time
import base64
import hmac
import hashlib
import logging
from typing import Optional
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

# ── Constants ───────────────────────────────────────────────────────────────────

BINANCE_BASE   = "https://api.binance.com"
POLONIEX_BASE  = "https://api.poloniex.com"

# Fallback token list — used ONLY if the DB tradable_tokens table is empty or unavailable.
# The live list is always loaded from DB via database.get_tradable_tokens().
WATCH_TOKENS = ["ADA", "BCH", "BTC", "DOGE", "MANA", "UNI"]

STABLECOINS = {"USDT", "USDC", "BUSD", "DAI", "TUSD", "FDUSD", "USDP"}

# TOP_VOLUME_COUNT caps the scan list; set equal to whitelist size by default
TOP_VOLUME_COUNT  = len(WATCH_TOKENS)
MIN_USDT_TO_TRADE = 50.0   # below this we enter monitoring mode

# Minimum USDT trade size (Binance minimum is $10, we use $11 as buffer)
MIN_TRADE_USDT = 11.0

# Fee assumptions (maker/taker worst-case)
BINANCE_FEE   = 0.001   # 0.10%
POLONIEX_FEE  = 0.002   # 0.20%
TOTAL_FEE     = BINANCE_FEE + POLONIEX_FEE


# ── Binance ─────────────────────────────────────────────────────────────────────

class BinanceClient:
    def __init__(self):
        self.api_key    = os.environ["BINANCE_API_KEY"]
        self.api_secret = os.environ["BINANCE_API_SECRET"]
        self.client     = httpx.Client(
            base_url=BINANCE_BASE,
            headers={"X-MBX-APIKEY": self.api_key},
            timeout=10,
        )
        self._step_cache: dict = {}   # symbol → step_size float (in-process cache)

    def _sign(self, params: dict) -> dict:
        params["timestamp"] = int(time.time() * 1000)
        query = urlencode(params)
        params["signature"] = hmac.new(
            self.api_secret.encode(), query.encode(), hashlib.sha256
        ).hexdigest()
        return params

    # ── Lot-size helpers ─────────────────────────────────────────────────────────

    def get_step_size(self, symbol: str) -> float:
        """
        Returns the LOT_SIZE stepSize for a symbol (e.g. 0.001 for BCHUSDT).
        Result is cached in-process to avoid repeated exchangeInfo calls.
        Falls back to 1e-8 (8 decimal places) if the filter cannot be found.
        """
        if symbol in self._step_cache:
            return self._step_cache[symbol]
        try:
            r = self.client.get("/api/v3/exchangeInfo", params={"symbol": symbol})
            r.raise_for_status()
            filters = r.json()["symbols"][0].get("filters", [])
            for f in filters:
                if f.get("filterType") == "LOT_SIZE":
                    step = float(f["stepSize"])
                    self._step_cache[symbol] = step
                    return step
        except Exception as e:
            logger.warning(f"get_step_size({symbol}): {e} — falling back to 1e-8")
        self._step_cache[symbol] = 1e-8
        return 1e-8

    def _round_qty(self, symbol: str, qty: float) -> float:
        """
        Truncate qty to the valid step size for symbol.
        Uses math.floor to ensure we never exceed available balance.
        """
        step = self.get_step_size(symbol)
        return math.floor(qty / step) * step

    # ── Market data ─────────────────────────────────────────────────────────────

    def get_price(self, symbol: str) -> float:
        """Current price for a symbol, e.g. BTCUSDT."""
        r = self.client.get("/api/v3/ticker/price", params={"symbol": symbol})
        r.raise_for_status()
        return float(r.json()["price"])

    def get_prices_bulk(self, symbols: list) -> dict:
        """Fetch prices for multiple symbols in one call."""
        r = self.client.get("/api/v3/ticker/price")
        r.raise_for_status()
        all_prices = {item["symbol"]: float(item["price"]) for item in r.json()}
        return {s: all_prices[s] for s in symbols if s in all_prices}

    def get_klines(self, symbol: str, interval: str, limit: int = 2) -> list:
        """
        OHLCV candles. interval: '6h', '12h', '1d', '5m', etc.
        Returns list of [open_time, open, high, low, close, volume, ...]
        """
        r = self.client.get("/api/v3/klines", params={
            "symbol": symbol, "interval": interval, "limit": limit
        })
        r.raise_for_status()
        return r.json()

    def get_price_at_hours_ago(self, symbol: str, hours: int) -> Optional[float]:
        """Fetch the closing price N hours ago using kline data."""
        try:
            interval = "1h"
            klines = self.get_klines(symbol, interval, limit=hours + 1)
            if klines and len(klines) >= hours + 1:
                # klines[-1] is the current (incomplete) candle
                # klines[-(hours+1)] is the close from `hours` ago
                return float(klines[-(hours + 1)][4])  # index 4 = close price
        except Exception as e:
            logger.warning(f"get_price_at_hours_ago({symbol}, {hours}h): {e}")
        return None

    def get_order_book(self, symbol: str, limit: int = 5) -> dict:
        """Best bid/ask prices."""
        r = self.client.get("/api/v3/depth", params={"symbol": symbol, "limit": limit})
        r.raise_for_status()
        data = r.json()
        return {
            "bid": float(data["bids"][0][0]) if data["bids"] else 0,
            "ask": float(data["asks"][0][0]) if data["asks"] else 0,
        }

    # ── Account ──────────────────────────────────────────────────────────────────

    def get_balances(self) -> dict:
        """Returns {asset: free_amount} for non-zero balances."""
        r = self.client.get("/api/v3/account", params=self._sign({}))
        r.raise_for_status()
        balances = {}
        for b in r.json()["balances"]:
            free = float(b["free"])
            if free > 0:
                balances[b["asset"]] = free
        return balances

    # ── Trading ──────────────────────────────────────────────────────────────────

    def market_buy(self, symbol: str, quote_qty: float) -> dict:
        """Buy using USDT amount (quoteOrderQty)."""
        params = self._sign({
            "symbol":        symbol,
            "side":          "BUY",
            "type":          "MARKET",
            "quoteOrderQty": round(quote_qty, 2),
        })
        r = self.client.post("/api/v3/order", params=params)
        r.raise_for_status()
        return r.json()

    def market_sell(self, symbol: str, quantity: float) -> dict:
        """
        Sell using base asset quantity.
        Quantity is truncated to the symbol's LOT_SIZE stepSize before
        sending — Binance rejects orders that don't conform to stepSize.
        """
        quantity = self._round_qty(symbol, quantity)
        if quantity <= 0:
            raise ValueError(
                f"market_sell({symbol}): quantity rounded to 0 "
                f"(original qty was too small for stepSize={self.get_step_size(symbol)})"
            )
        params = self._sign({
            "symbol":   symbol,
            "side":     "SELL",
            "type":     "MARKET",
            "quantity": quantity,
        })
        r = self.client.post("/api/v3/order", params=params)
        r.raise_for_status()
        return r.json()

    def get_symbol_info(self, symbol: str) -> Optional[dict]:
        """Exchange info for a symbol (min qty, step size, etc.)."""
        r = self.client.get("/api/v3/exchangeInfo", params={"symbol": symbol})
        r.raise_for_status()
        data = r.json()
        if data.get("symbols"):
            return data["symbols"][0]
        return None

    def get_top_volume_tokens(self, n: int = TOP_VOLUME_COUNT) -> list:
        """
        Returns list of up to `n` non-stablecoin token symbols (without USDT suffix)
        ranked by 24h USDT-quoted trading volume on Binance.
        """
        try:
            r = self.client.get("/api/v3/ticker/24hr")
            r.raise_for_status()
            tickers = r.json()
            # Filter to USDT pairs only, exclude stablecoins
            usdt_tickers = []
            for t in tickers:
                sym = t.get("symbol", "")
                if not sym.endswith("USDT"):
                    continue
                base = sym[:-4]   # strip "USDT"
                if base in STABLECOINS:
                    continue
                try:
                    vol = float(t.get("quoteVolume", 0))
                except (TypeError, ValueError):
                    vol = 0
                usdt_tickers.append((base, vol))
            # Sort descending by volume, take top n
            usdt_tickers.sort(key=lambda x: x[1], reverse=True)
            return [base for base, _ in usdt_tickers[:n]]
        except Exception as e:
            logger.warning(f"get_top_volume_tokens failed: {e}")
            return list(WATCH_TOKENS)   # fallback to static list


# ── Poloniex ─────────────────────────────────────────────────────────────────────

class PoloniexClient:
    """
    Poloniex Spot API v2 client.

    Signature algorithm (from official docs):
      request_string = f"{METHOD}\\n{/path}\\n{sorted_params}"
      signature      = base64( HMAC-SHA256(secret, request_string) )

    Auth headers: key, signature, signTimestamp
    signTimestamp is in MILLISECONDS and goes in both headers AND params for GET.
    """

    def __init__(self):
        self.api_key    = os.environ["POLONIEX_API_KEY"]
        self.api_secret = os.environ["POLONIEX_API_SECRET"]
        # No default auth headers on the shared client — we set them per-request
        self.client     = httpx.Client(base_url=POLONIEX_BASE, timeout=10)

    def _sign(self, to_sign: str) -> str:
        """HMAC-SHA256 → base64. Core signing primitive."""
        return base64.b64encode(
            hmac.new(
                self.api_secret.encode("utf-8"),
                to_sign.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")

    def _auth_headers_get(self, path: str, params: dict) -> dict:
        """
        Auth headers for GET requests.

        Poloniex GET signature format:
          GET\\n/path\\nsorted_key=val&key2=val2&signTimestamp=<ms>

        signTimestamp is injected into `params` in-place so it is also
        sent as a query parameter (required for GET endpoints).
        """
        ts = str(int(time.time() * 1000))
        params["signTimestamp"] = ts   # injected into caller's dict

        param_str = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        to_sign   = f"GET\n{path}\n{param_str}"

        return {
            "key":              self.api_key,
            "signature":        self._sign(to_sign),
            "signTimestamp":    ts,
            "signatureMethod":  "HmacSHA256",
            "signatureVersion": "2",
        }

    def _auth_headers_post(self, path: str, body: dict) -> dict:
        """
        Auth headers for POST/DELETE requests that carry a JSON body.

        Poloniex POST signature format:
          POST\\n/path\\nrequestBody=<raw-JSON>&signTimestamp=<ms>

        signTimestamp is NOT added to the JSON body — it goes in headers only.
        The body dict is JSON-serialised with sorted keys so the byte sequence
        is deterministic and matches what httpx will send (httpx sorts keys too
        when using json= kwarg via the standard json module, which uses
        sort_keys=False — so we serialise manually with sort_keys=True to be safe).
        """
        import json as _json
        ts       = str(int(time.time() * 1000))
        raw_body = _json.dumps(body, sort_keys=True, separators=(",", ":"))
        to_sign  = f"POST\n{path}\nrequestBody={raw_body}&signTimestamp={ts}"

        return {
            "key":              self.api_key,
            "signature":        self._sign(to_sign),
            "signTimestamp":    ts,
            "signatureMethod":  "HmacSHA256",
            "signatureVersion": "2",
        }

    # Keep old name as alias so nothing outside this class breaks
    def _auth_headers(self, method: str, path: str, params: dict) -> dict:
        if method.upper() == "GET":
            return self._auth_headers_get(path, params)
        return self._auth_headers_post(path, params)

    # ── Market data (public — no auth needed) ────────────────────────────────────

    def get_price(self, symbol: str) -> Optional[float]:
        """Current price. Poloniex symbol format: BTC_USDT"""
        try:
            r = self.client.get(f"/markets/{symbol}/price")
            r.raise_for_status()
            return float(r.json()["price"])
        except Exception as e:
            logger.warning(f"Poloniex get_price({symbol}): {e}")
            return None

    def get_order_book(self, symbol: str, limit: int = 5) -> dict:
        """Best bid/ask for a symbol."""
        try:
            r = self.client.get(
                f"/markets/{symbol}/orderBook", params={"limit": limit}
            )
            r.raise_for_status()
            data = r.json()
            bids = data.get("bids", [])
            asks = data.get("asks", [])
            return {
                "bid": float(bids[0]) if bids else 0,
                "ask": float(asks[0]) if asks else 0,
            }
        except Exception as e:
            logger.warning(f"Poloniex get_order_book({symbol}): {e}")
            return {"bid": 0, "ask": 0}

    def get_all_prices(self) -> dict:
        """Fetch all ticker prices (public). Returns {symbol: price}."""
        try:
            r = self.client.get("/markets/price")
            r.raise_for_status()
            return {item["symbol"]: float(item["price"]) for item in r.json()}
        except Exception as e:
            logger.warning(f"Poloniex get_all_prices: {e}")
            return {}

    # ── Account (private) ────────────────────────────────────────────────────────

    def get_balances(self) -> dict:
        """Returns {currency: available_amount} for non-zero balances."""
        try:
            path   = "/accounts/balances"
            params = {}
            headers = self._auth_headers("GET", path, params)
            # signTimestamp was added to params by _auth_headers — send it
            # as a query param too (Poloniex requires it in both places for GET)
            r = self.client.get(path, headers=headers, params=params)
            r.raise_for_status()
            balances = {}
            for account in r.json():
                for b in account.get("balances", []):
                    avail = float(b.get("available", 0))
                    if avail > 0:
                        balances[b["currency"]] = avail
            return balances
        except Exception as e:
            logger.error(f"Poloniex get_balances: {e}")
            return {}

    # ── Trading (private) ────────────────────────────────────────────────────────

    def _post_signed(self, path: str, body: dict) -> dict:
        """
        Helper: sign and send a POST request with a JSON body.

        The body must NOT contain signTimestamp — that lives in headers only.
        We serialise with sorted keys so the byte sequence matches the
        signature string built in _auth_headers_post.
        """
        import json as _json
        headers  = self._auth_headers_post(path, body)
        raw_body = _json.dumps(body, sort_keys=True, separators=(",", ":"))
        r = self.client.post(
            path,
            headers={**headers, "Content-Type": "application/json"},
            content=raw_body.encode("utf-8"),
        )
        r.raise_for_status()
        return r.json()

    def market_buy(self, symbol: str, quote_qty: float) -> dict:
        """Buy using USDT amount (amount field)."""
        try:
            body = {
                "amount": str(round(quote_qty, 2)),
                "side":   "BUY",
                "symbol": symbol,
                "type":   "MARKET",
            }
            return self._post_signed("/orders", body)
        except Exception as e:
            logger.error(f"Poloniex market_buy({symbol}): {e}")
            raise

    def market_sell(self, symbol: str, quantity: float) -> dict:
        """Sell using base asset quantity."""
        try:
            body = {
                "quantity": str(round(quantity, 8)),
                "side":     "SELL",
                "symbol":   symbol,
                "type":     "MARKET",
            }
            return self._post_signed("/orders", body)
        except Exception as e:
            logger.error(f"Poloniex market_sell({symbol}): {e}")
            raise
