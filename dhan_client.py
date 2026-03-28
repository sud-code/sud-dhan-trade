"""
dhan_client.py — Dhan API wrapper
Handles authentication and provides clean methods for market data and orders.
"""

import logging
from dhanhq import DhanContext, dhanhq

import config

logger = logging.getLogger(__name__)


class DhanClient:
    """Thin wrapper around the official dhanhq SDK."""

    def __init__(self):
        self.context = DhanContext(config.DHAN_CLIENT_ID, config.DHAN_ACCESS_TOKEN)
        self.dhan    = dhanhq(self.context)
        logger.info("Dhan client initialized for client_id=%s", config.DHAN_CLIENT_ID)

    # ──────────────────────────────────────────────
    # MARKET DATA
    # ──────────────────────────────────────────────

    def get_nifty_ltp(self) -> float:
        """Return the current Nifty 50 spot price (Last Traded Price)."""
        try:
            resp = self.dhan.get_market_feed_quote(
                securities={config.NIFTY_INDEX_EXCHANGE: [config.NIFTY_SECURITY_ID]}
            )
            ltp = resp["data"][config.NIFTY_INDEX_EXCHANGE][config.NIFTY_SECURITY_ID]["LTP"]
            logger.debug("Nifty LTP: %.2f", ltp)
            return float(ltp)
        except Exception as e:
            logger.error("Failed to fetch Nifty LTP: %s", e)
            raise

    def get_intraday_candles(self, security_id: str, exchange_segment: str,
                              instrument_type: str) -> list[dict]:
        """
        Fetch today's 1-minute OHLCV candles from Dhan.
        Returns a list of dicts: [{timestamp, open, high, low, close, volume}, ...]
        """
        try:
            resp = self.dhan.intraday_daily_minute_charts(
                security_id=security_id,
                exchange_segment=exchange_segment,
                instrument_type=instrument_type
            )
            # Dhan returns: {"data": {"open": [], "high": [], "low": [], "close": [],
            #                          "volume": [], "timestamp": []}}
            data = resp.get("data", {})
            candles = []
            timestamps = data.get("timestamp", [])
            for i, ts in enumerate(timestamps):
                candles.append({
                    "timestamp": ts,
                    "open":      float(data["open"][i]),
                    "high":      float(data["high"][i]),
                    "low":       float(data["low"][i]),
                    "close":     float(data["close"][i]),
                    "volume":    int(data.get("volume", [0]*len(timestamps))[i]),
                })
            logger.debug("Fetched %d 1-min candles for security_id=%s", len(candles), security_id)
            return candles
        except Exception as e:
            logger.error("Failed to fetch intraday candles: %s", e)
            raise

    def get_option_chain(self, expiry: str) -> dict:
        """
        Fetch Nifty option chain for a given expiry date (YYYY-MM-DD).
        Returns the full option chain response from Dhan.
        """
        try:
            resp = self.dhan.option_chain(
                under_security_id=int(config.NIFTY_SECURITY_ID),
                under_exchange_segment=config.NIFTY_INDEX_EXCHANGE,
                expiry=expiry
            )
            return resp
        except Exception as e:
            logger.error("Failed to fetch option chain for expiry %s: %s", expiry, e)
            raise

    def get_expiry_list(self) -> list[str]:
        """Fetch list of available Nifty option expiry dates."""
        try:
            resp = self.dhan.expiry_list(
                under_security_id=int(config.NIFTY_SECURITY_ID),
                under_exchange_segment=config.NIFTY_INDEX_EXCHANGE
            )
            expiries = resp.get("data", {}).get("ExpiryDate", [])
            logger.debug("Available expiries: %s", expiries)
            return expiries
        except Exception as e:
            logger.error("Failed to fetch expiry list: %s", e)
            raise

    def get_option_ltp(self, security_id: str) -> float:
        """Return current LTP for an options contract."""
        try:
            resp = self.dhan.get_market_feed_quote(
                securities={config.NIFTY_FNO_EXCHANGE: [security_id]}
            )
            ltp = resp["data"][config.NIFTY_FNO_EXCHANGE][security_id]["LTP"]
            return float(ltp)
        except Exception as e:
            logger.error("Failed to fetch option LTP for security_id=%s: %s", security_id, e)
            raise

    # ──────────────────────────────────────────────
    # ORDER MANAGEMENT
    # ──────────────────────────────────────────────

    def place_market_order(self, security_id: str, transaction_type: str,
                           quantity: int, tag: str = "") -> dict:
        """
        Place a market order for an NSE F&O instrument.
        transaction_type: 'BUY' or 'SELL'
        Returns the order response dict.
        """
        try:
            resp = self.dhan.place_order(
                security_id=security_id,
                exchange_segment=self.dhan.NSE_FNO,
                transaction_type=self.dhan.BUY if transaction_type == "BUY" else self.dhan.SELL,
                quantity=quantity,
                order_type=self.dhan.MARKET,
                product_type=self.dhan.INTRA,
                price=0,
                tag=tag
            )
            logger.info("Market order placed: %s %d qty of security_id=%s | Response: %s",
                        transaction_type, quantity, security_id, resp)
            return resp
        except Exception as e:
            logger.error("Order placement failed: %s", e)
            raise

    def place_limit_order(self, security_id: str, transaction_type: str,
                          quantity: int, price: float, tag: str = "") -> dict:
        """Place a limit order."""
        try:
            resp = self.dhan.place_order(
                security_id=security_id,
                exchange_segment=self.dhan.NSE_FNO,
                transaction_type=self.dhan.BUY if transaction_type == "BUY" else self.dhan.SELL,
                quantity=quantity,
                order_type=self.dhan.LIMIT,
                product_type=self.dhan.INTRA,
                price=price,
                tag=tag
            )
            logger.info("Limit order placed: %s %d qty @ %.2f | security_id=%s",
                        transaction_type, quantity, price, security_id)
            return resp
        except Exception as e:
            logger.error("Limit order failed: %s", e)
            raise

    def get_order_status(self, order_id: str) -> dict:
        """Get current status of an order by order_id."""
        try:
            resp = self.dhan.get_order_by_id(order_id)
            return resp
        except Exception as e:
            logger.error("Failed to get order status for order_id=%s: %s", order_id, e)
            raise

    def cancel_order(self, order_id: str) -> dict:
        """Cancel a pending order."""
        try:
            resp = self.dhan.cancel_order(order_id)
            logger.info("Order %s cancelled.", order_id)
            return resp
        except Exception as e:
            logger.error("Failed to cancel order %s: %s", order_id, e)
            raise

    def get_positions(self) -> list[dict]:
        """Return current open positions."""
        try:
            resp = self.dhan.get_positions()
            positions = resp.get("data", [])
            return positions
        except Exception as e:
            logger.error("Failed to fetch positions: %s", e)
            raise

    def square_off_position(self, security_id: str, quantity: int,
                             current_side: str) -> dict:
        """
        Square off an existing position.
        current_side: 'BUY' → we close with SELL; 'SELL' → we close with BUY
        """
        close_side = "SELL" if current_side == "BUY" else "BUY"
        return self.place_market_order(security_id, close_side, quantity, tag="SQUAREOFF")
