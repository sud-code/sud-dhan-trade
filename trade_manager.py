"""
trade_manager.py — Order execution and position monitoring.
Handles placing entries, tracking open trades, and triggering exits.

PAPER TRADE MODE (config.PAPER_TRADE = True):
  - All strategy signals, entries, SL/Target checks, and P&L are fully simulated.
  - NO real orders are sent to Dhan. Zero financial risk.
  - Live Nifty and option LTP data is still fetched from Dhan for realism.
  - All paper trades are written to config.PAPER_TRADE_LOG_FILE.
  - Switch config.PAPER_TRADE = False to go live when you're ready.
"""

import logging
import time
import csv
import os
from datetime import datetime
from typing import Optional

import config
from dhan_client import DhanClient
from market_data import MarketData
from strategy import StrategyEngine, TradeSignal, OpenTrade

logger = logging.getLogger(__name__)

# Separate logger that writes paper trade records to a CSV-friendly log
paper_logger = logging.getLogger("paper_trade")


def _setup_paper_logger():
    """Set up a dedicated file handler for the paper trade log."""
    if not paper_logger.handlers:
        fh = logging.FileHandler(config.PAPER_TRADE_LOG_FILE)
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter("%(message)s"))
        paper_logger.addHandler(fh)
        paper_logger.setLevel(logging.INFO)
        paper_logger.propagate = False  # Don't duplicate to root logger


_setup_paper_logger()


def _paper_trade_prefix() -> str:
    return "[PAPER] " if config.PAPER_TRADE else ""


class TradeManager:
    """Executes trades (real or simulated) and monitors open positions."""

    def __init__(self, client: DhanClient, market_data: MarketData, strategy: StrategyEngine):
        self.client      = client
        self.market_data = market_data
        self.strategy    = strategy
        self.open_trade: Optional[OpenTrade] = None
        self.trade_log: list[dict] = []

        if config.PAPER_TRADE:
            logger.info("🟡 PAPER TRADING MODE ACTIVE — No real orders will be placed.")
            self._write_paper_header()

    def _write_paper_header(self):
        """Write CSV header to paper trade log if file is new."""
        if not os.path.exists(config.PAPER_TRADE_LOG_FILE) or os.path.getsize(config.PAPER_TRADE_LOG_FILE) == 0:
            paper_logger.info("date,time,event,strike,option_type,expiry,entry_price,exit_price,sl_price,target_price,quantity,pnl_per_unit,total_pnl,reason")

    # ──────────────────────────────────────────────
    # ENTRY
    # ──────────────────────────────────────────────

    def execute_entry(self, signal: TradeSignal) -> bool:
        """
        Execute an entry order based on the TradeSignal.
        In PAPER mode: simulates the order using live LTP, no real order sent.
        Returns True if entry was recorded successfully.
        """
        if self.open_trade is not None:
            logger.warning("Already in a trade. Skipping new entry.")
            return False

        logger.info("%s=== EXECUTING ENTRY: %s %d %s expiry=%s ===",
                    _paper_trade_prefix(),
                    signal.option_type, signal.strike, signal.option_type, signal.expiry)

        # 1. Look up the security_id for this option contract
        security_id = self.market_data.get_option_security_id(
            strike=signal.strike,
            option_type=signal.option_type,
            expiry=signal.expiry
        )
        if not security_id:
            logger.error("Could not find security_id for %d %s %s. Aborting entry.",
                         signal.strike, signal.option_type, signal.expiry)
            return False

        # 2. Fetch current option LTP (used as entry price in both modes)
        try:
            pre_ltp = self.client.get_option_ltp(security_id)
            logger.info("%sOption LTP at entry time: %.2f", _paper_trade_prefix(), pre_ltp)
        except Exception as e:
            logger.error("Could not fetch option LTP: %s", e)
            pre_ltp = None

        if config.PAPER_TRADE:
            # ── PAPER MODE: simulate fill at current LTP ──────────────
            order_id    = f"PAPER-{datetime.now().strftime('%H%M%S%f')}"
            entry_price = pre_ltp or 50.0
            logger.info("🟡 [PAPER] Simulated BUY order | strike=%d%s | qty=%d | price=%.2f | order_id=%s",
                        signal.strike, signal.option_type, config.QUANTITY, entry_price, order_id)
        else:
            # ── LIVE MODE: place real market order ────────────────────
            try:
                resp = self.client.place_market_order(
                    security_id=security_id,
                    transaction_type="BUY",
                    quantity=config.QUANTITY,
                    tag="EMA_PULLBACK_ENTRY"
                )
            except Exception as e:
                logger.error("Entry order failed: %s", e)
                return False

            order_id = resp.get("data", {}).get("orderId") or resp.get("orderId", "UNKNOWN")

            # Wait briefly then fetch actual fill price
            time.sleep(2)
            entry_price = pre_ltp
            try:
                status = self.client.get_order_status(order_id)
                fill_price = status.get("data", {}).get("averageTradedPrice", 0)
                if fill_price and float(fill_price) > 0:
                    entry_price = float(fill_price)
            except Exception:
                pass

            if not entry_price or entry_price <= 0:
                entry_price = pre_ltp or 50.0
                logger.warning("Could not determine fill price, using LTP=%.2f as approximation.", entry_price)

        # 3. Calculate SL and Target
        sl_price, target_price = self.strategy.calculate_sl_target(entry_price)

        # 4. Record the open trade
        self.open_trade = OpenTrade(
            security_id=security_id,
            option_type=signal.option_type,
            strike=signal.strike,
            expiry=signal.expiry,
            entry_price=entry_price,
            quantity=config.QUANTITY,
            order_id=order_id,
            entry_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            sl_price=sl_price,
            target_price=target_price
        )

        self.strategy.increment_trade_count()

        mode_tag = "🟡 [PAPER] SIMULATED ENTRY" if config.PAPER_TRADE else "✅ LIVE ENTRY"
        logger.info(
            "%s | security_id=%s | Entry=%.2f | SL=%.2f | Target=%.2f | Qty=%d",
            mode_tag, security_id, entry_price, sl_price, target_price, config.QUANTITY
        )
        self._log_trade_event("ENTRY", entry_price, signal.reason)

        if config.PAPER_TRADE:
            self._write_paper_record("ENTRY", entry_price, 0.0, sl_price, target_price, signal.reason)

        return True

    # ──────────────────────────────────────────────
    # POSITION MONITORING
    # ──────────────────────────────────────────────

    def monitor_open_trade(self) -> bool:
        """
        Check if the current open trade has hit SL or Target.
        Uses live LTP in both paper and live modes.
        Returns True if trade was closed, False if still open.
        """
        if self.open_trade is None:
            return False

        try:
            current_ltp = self.client.get_option_ltp(self.open_trade.security_id)
        except Exception as e:
            logger.error("Could not fetch option LTP for monitoring: %s", e)
            return False

        logger.debug("%sMonitoring trade | LTP=%.2f | SL=%.2f | Target=%.2f",
                     _paper_trade_prefix(),
                     current_ltp, self.open_trade.sl_price, self.open_trade.target_price)

        exit_reason = self.strategy.check_exit(self.open_trade, current_ltp)

        if exit_reason:
            return self.execute_exit(exit_reason, current_ltp)

        return False

    # ──────────────────────────────────────────────
    # EXIT
    # ──────────────────────────────────────────────

    def execute_exit(self, reason: str, current_ltp: float = 0.0) -> bool:
        """
        Close the open position.
        In PAPER mode: simulates the exit, calculates P&L, no real order sent.
        reason: 'TARGET_HIT' / 'STOPLOSS_HIT' / 'TIME_BASED' / 'MANUAL'
        Returns True if exit was successful.
        """
        if self.open_trade is None:
            logger.warning("execute_exit called but no open trade found.")
            return False

        trade = self.open_trade
        logger.info("%s=== EXECUTING EXIT: %s | security_id=%s ===",
                    _paper_trade_prefix(), reason, trade.security_id)

        if config.PAPER_TRADE:
            # ── PAPER MODE: simulate exit at current LTP ──────────────
            exit_price = current_ltp
            logger.info("🟡 [PAPER] Simulated SELL order | qty=%d | price=%.2f", trade.quantity, exit_price)
        else:
            # ── LIVE MODE: place real square-off order ────────────────
            try:
                resp = self.client.square_off_position(
                    security_id=trade.security_id,
                    quantity=trade.quantity,
                    current_side="BUY"
                )
                exit_order_id = resp.get("data", {}).get("orderId", "UNKNOWN")
                logger.info("Exit order placed. Order ID: %s", exit_order_id)
            except Exception as e:
                logger.error("Exit order failed: %s", e)
                return False
            exit_price = current_ltp

        # Calculate P&L
        pnl_per_unit = exit_price - trade.entry_price
        pnl_total    = pnl_per_unit * trade.quantity

        trade.status = {
            "TARGET_HIT":   "CLOSED_TARGET",
            "STOPLOSS_HIT": "CLOSED_SL",
            "TIME_BASED":   "CLOSED_TIME",
            "MANUAL":       "CLOSED_MANUAL"
        }.get(reason, "CLOSED")

        mode_tag = "🟡 [PAPER] SIMULATED EXIT" if config.PAPER_TRADE else "✅ LIVE EXIT"
        pnl_emoji = "🟢" if pnl_total >= 0 else "🔴"
        logger.info(
            "%s | Reason=%s | Entry=%.2f | Exit=%.2f | PnL/unit=%.2f | %s Total PnL=₹%.2f",
            mode_tag, reason, trade.entry_price, exit_price, pnl_per_unit, pnl_emoji, pnl_total
        )

        self._log_trade_event("EXIT", exit_price, reason, pnl_total)

        if config.PAPER_TRADE:
            self._write_paper_record(
                "EXIT", trade.entry_price, exit_price,
                trade.sl_price, trade.target_price, reason,
                pnl_per_unit, pnl_total
            )

        self.open_trade = None
        return True

    def force_square_off(self) -> bool:
        """Force close any open position (used at end-of-day time)."""
        if self.open_trade:
            logger.info("%s⏰ Time-based force square-off triggered.", _paper_trade_prefix())
            try:
                ltp = self.client.get_option_ltp(self.open_trade.security_id)
            except Exception:
                ltp = 0.0
            return self.execute_exit("TIME_BASED", ltp)
        return False

    # ──────────────────────────────────────────────
    # LOGGING
    # ──────────────────────────────────────────────

    def _log_trade_event(self, event_type: str, price: float, note: str = "", pnl: float = 0.0):
        entry = {
            "event":  event_type,
            "time":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "price":  price,
            "note":   note,
            "pnl":    pnl,
            "trade":  str(self.open_trade) if self.open_trade else "closed",
            "paper":  config.PAPER_TRADE
        }
        self.trade_log.append(entry)

    def _write_paper_record(self, event: str, entry_price: float, exit_price: float,
                             sl_price: float, target_price: float, reason: str,
                             pnl_per_unit: float = 0.0, total_pnl: float = 0.0):
        """Append a paper trade record to the CSV log file."""
        now = datetime.now()
        trade = self.open_trade
        if trade:
            row = (f"{now.strftime('%Y-%m-%d')},{now.strftime('%H:%M:%S')},"
                   f"{event},{trade.strike},{trade.option_type},{trade.expiry},"
                   f"{entry_price:.2f},{exit_price:.2f},{sl_price:.2f},{target_price:.2f},"
                   f"{trade.quantity},{pnl_per_unit:.2f},{total_pnl:.2f},{reason}")
            paper_logger.info(row)

    def print_trade_summary(self):
        """Print all trade events logged today."""
        mode = "📋 PAPER TRADE" if config.PAPER_TRADE else "💹 LIVE TRADE"
        logger.info("=" * 60)
        logger.info("%s SUMMARY FOR TODAY", mode)
        logger.info("=" * 60)
        for e in self.trade_log:
            prefix = "🟡 [PAPER]" if e.get("paper") else "✅ [LIVE]"
            logger.info("%s [%s] %s @ %.2f | PnL: ₹%.2f | %s",
                        prefix, e["time"], e["event"], e["price"], e["pnl"], e["note"])
        logger.info("Total trades taken today: %d", self.strategy._trades_today)
        if config.PAPER_TRADE:
            logger.info("Paper trade log saved to: %s", config.PAPER_TRADE_LOG_FILE)
        logger.info("=" * 60)
