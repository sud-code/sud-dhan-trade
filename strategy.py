"""
strategy.py — EMA Crossover + Pullback Entry Strategy Logic

Strategy Rules:
  BULLISH (Buy CE):
    1. 9 EMA crosses ABOVE 21 EMA on 5-min chart
    2. Price pulls back to/near 9 EMA (within tolerance)
    3. Candle closes back ABOVE 9 EMA after touching it → Entry signal
    4. Buy ATM/near-ATM CALL option

  BEARISH (Buy PE):
    1. 9 EMA crosses BELOW 21 EMA on 5-min chart
    2. Price pulls back to/near 9 EMA (within tolerance)
    3. Candle closes back BELOW 9 EMA after touching it → Entry signal
    4. Buy ATM/near-ATM PUT option

  EXIT:
    - Target hit: option premium gained TARGET_POINTS / TARGET_PCT
    - Stop Loss hit: option premium lost SL_POINTS / SL_PCT
    - Time-based: forced square-off at SQUARE_OFF_TIME
"""

import logging
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

import pandas as pd

import config

logger = logging.getLogger(__name__)


class Signal(Enum):
    BUY_CE  = "BUY_CE"   # Bullish → Buy Call
    BUY_PE  = "BUY_PE"   # Bearish → Buy Put
    NONE    = "NONE"


@dataclass
class TradeSignal:
    signal:     Signal
    nifty_ltp:  float
    strike:     int
    option_type: str       # 'CE' or 'PE'
    expiry:     str
    reason:     str        # Human-readable explanation
    candle_time: str       # Timestamp of the signal candle


@dataclass
class OpenTrade:
    security_id:   str
    option_type:   str        # CE or PE
    strike:        int
    expiry:        str
    entry_price:   float
    quantity:      int
    order_id:      str
    entry_time:    str
    sl_price:      float
    target_price:  float
    status:        str = "OPEN"   # OPEN / CLOSED_TARGET / CLOSED_SL / CLOSED_TIME / CLOSED_MANUAL


class StrategyEngine:
    """Detects entry signals and manages trade state machine."""

    def __init__(self):
        self._last_crossover_direction: int = 0   # 1 bullish / -1 bearish
        self._pullback_seen: bool = False
        self._signal_armed: bool = False           # crossover seen, waiting for pullback+bounce
        self._trades_today: int = 0
        self._last_signal_candle: Optional[str] = None

    def reset_daily_state(self):
        """Call this at the start of each trading day."""
        self._last_crossover_direction = 0
        self._pullback_seen = False
        self._signal_armed = False
        self._trades_today = 0
        self._last_signal_candle = None
        logger.info("Strategy state reset for new trading day.")

    def increment_trade_count(self):
        self._trades_today += 1

    @property
    def can_take_trade(self) -> bool:
        return self._trades_today < config.MAX_TRADES_PER_DAY

    def evaluate(self, df: pd.DataFrame, nifty_ltp: float,
                 strike: int, expiry: str) -> Optional[TradeSignal]:
        """
        Core signal evaluation. Call this after every new candle closes.
        df: DataFrame with indicators (output of MarketData.add_indicators)
        Returns a TradeSignal if entry conditions are met, else None.
        """
        if df is None or len(df) < config.MIN_CANDLES_REQUIRED:
            logger.debug("Not enough candles (%d < %d required). Skipping.", len(df), config.MIN_CANDLES_REQUIRED)
            return None

        if not self.can_take_trade:
            logger.info("Max trades per day (%d) reached. No new signals.", config.MAX_TRADES_PER_DAY)
            return None

        latest  = df.iloc[-1]
        prev    = df.iloc[-2]
        candle_time = str(latest["timestamp"])

        # Avoid re-triggering on same candle
        if candle_time == self._last_signal_candle:
            return None

        # ── Step 1: Detect new EMA crossover ──────────────────────────────────
        if latest["crossover"] == 1:
            self._last_crossover_direction = 1
            self._pullback_seen = False
            self._signal_armed = True
            logger.info("[%s] Bullish EMA crossover detected (9 EMA > 21 EMA). Armed for pullback entry.", candle_time)

        elif latest["crossover"] == -1:
            self._last_crossover_direction = -1
            self._pullback_seen = False
            self._signal_armed = True
            logger.info("[%s] Bearish EMA crossover detected (9 EMA < 21 EMA). Armed for pullback entry.", candle_time)

        if not self._signal_armed or self._last_crossover_direction == 0:
            return None

        direction = self._last_crossover_direction

        # ── Step 2: Detect pullback to 9 EMA ──────────────────────────────────
        # A pullback candle is one where price touches/overlaps with the fast EMA
        if latest["near_ema_fast"] or prev["near_ema_fast"]:
            self._pullback_seen = True
            logger.debug("[%s] Pullback to 9 EMA detected.", candle_time)

        if not self._pullback_seen:
            return None

        # ── Step 3: Bounce confirmation after pullback ─────────────────────────
        # Bullish bounce: after pullback, candle closes ABOVE fast EMA
        # Bearish bounce: after pullback, candle closes BELOW fast EMA
        # Also confirm that price is still in direction of the crossover trend

        ema_fast = latest["ema_fast"]
        ema_slow = latest["ema_slow"]

        if direction == 1:
            # Bullish: close above fast EMA, fast EMA still above slow EMA
            bounce_confirmed = (latest["close"] > ema_fast) and (ema_fast > ema_slow)
            signal_type = Signal.BUY_CE
            option_type = "CE"
            reason = (f"Bullish EMA crossover + pullback bounce. "
                      f"Close={latest['close']:.2f} > EMA9={ema_fast:.2f} > EMA21={ema_slow:.2f}")
        else:
            # Bearish: close below fast EMA, fast EMA still below slow EMA
            bounce_confirmed = (latest["close"] < ema_fast) and (ema_fast < ema_slow)
            signal_type = Signal.BUY_PE
            option_type = "PE"
            reason = (f"Bearish EMA crossover + pullback bounce. "
                      f"Close={latest['close']:.2f} < EMA9={ema_fast:.2f}, EMA9 < EMA21={ema_slow:.2f}")

        if not bounce_confirmed:
            return None

        # ── Signal confirmed! ──────────────────────────────────────────────────
        self._signal_armed = False        # Reset so we don't re-trigger
        self._pullback_seen = False
        self._last_signal_candle = candle_time

        logger.info("[%s] ENTRY SIGNAL: %s | Strike: %d %s | Expiry: %s | %s",
                    candle_time, signal_type.value, strike, option_type, expiry, reason)

        return TradeSignal(
            signal=signal_type,
            nifty_ltp=nifty_ltp,
            strike=strike,
            option_type=option_type,
            expiry=expiry,
            reason=reason,
            candle_time=candle_time
        )

    # ──────────────────────────────────────────────
    # SL / TARGET CALCULATION
    # ──────────────────────────────────────────────

    @staticmethod
    def calculate_sl_target(entry_price: float) -> tuple[float, float]:
        """
        Calculate stop loss and target prices for an option entry.
        Returns (sl_price, target_price).
        """
        if config.USE_POINTS_FOR_SLTP:
            sl_price     = round(entry_price - config.SL_POINTS, 2)
            target_price = round(entry_price + config.TARGET_POINTS, 2)
        else:
            sl_price     = round(entry_price * (1 - config.SL_PCT), 2)
            target_price = round(entry_price * (1 + config.TARGET_PCT), 2)

        # Floor SL at 0.5 (option can't go below 0)
        sl_price = max(sl_price, 0.5)

        logger.info("Entry: %.2f | SL: %.2f | Target: %.2f", entry_price, sl_price, target_price)
        return sl_price, target_price

    # ──────────────────────────────────────────────
    # EXIT EVALUATION
    # ──────────────────────────────────────────────

    @staticmethod
    def check_exit(trade: OpenTrade, current_ltp: float) -> Optional[str]:
        """
        Check if the open trade should be exited.
        Returns exit reason string or None if position should stay open.
        """
        if current_ltp >= trade.target_price:
            logger.info("TARGET HIT! LTP=%.2f >= Target=%.2f", current_ltp, trade.target_price)
            return "TARGET_HIT"
        if current_ltp <= trade.sl_price:
            logger.info("STOP LOSS HIT! LTP=%.2f <= SL=%.2f", current_ltp, trade.sl_price)
            return "STOPLOSS_HIT"
        return None
