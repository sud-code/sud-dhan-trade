"""
market_data.py — Market data fetching, candle aggregation, and EMA calculation.
Fetches 1-min candles from Dhan and aggregates into N-min candles.
Also calculates EMA and detects crossovers.
"""

import logging
from datetime import datetime, date, timedelta
from typing import Optional

import pandas as pd
import numpy as np

import config
from dhan_client import DhanClient

logger = logging.getLogger(__name__)


def get_next_thursday(reference_date: date = None) -> date:
    """Return the next (or current) Thursday from a given date — Nifty weekly expiry."""
    if reference_date is None:
        reference_date = date.today()
    days_ahead = 3 - reference_date.weekday()   # Thursday = weekday 3
    if days_ahead < 0:
        days_ahead += 7
    return reference_date + timedelta(days=days_ahead)


def get_monthly_expiry(reference_date: date = None) -> date:
    """Return the last Thursday of the current month."""
    if reference_date is None:
        reference_date = date.today()
    # Find last day of month
    if reference_date.month == 12:
        last_day = date(reference_date.year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(reference_date.year, reference_date.month + 1, 1) - timedelta(days=1)
    # Walk back to last Thursday
    while last_day.weekday() != 3:
        last_day -= timedelta(days=1)
    return last_day


class MarketData:
    """Fetches and processes market data for Nifty and options."""

    def __init__(self, client: DhanClient):
        self.client = client

    # ──────────────────────────────────────────────
    # CANDLE AGGREGATION
    # ──────────────────────────────────────────────

    def get_nifty_candles(self, interval_mins: int = 5) -> pd.DataFrame:
        """
        Fetch today's Nifty 1-min candles and aggregate into `interval_mins` candles.
        Returns a DataFrame with columns: [timestamp, open, high, low, close, volume]
        """
        raw = self.client.get_intraday_candles(
            security_id=config.NIFTY_SECURITY_ID,
            exchange_segment=config.NIFTY_INDEX_EXCHANGE,
            instrument_type=config.NIFTY_INSTRUMENT_TYPE
        )
        if not raw:
            logger.warning("No candle data received from Dhan.")
            return pd.DataFrame()

        df = pd.DataFrame(raw)
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s") + pd.Timedelta(hours=5, minutes=30)
        df = df.set_index("timestamp").sort_index()

        # Aggregate into N-min OHLCV
        rule = f"{interval_mins}min"
        agg_df = df.resample(rule, closed="left", label="left").agg({
            "open":   "first",
            "high":   "max",
            "low":    "min",
            "close":  "last",
            "volume": "sum"
        }).dropna()

        # Keep only market hours
        agg_df = agg_df.between_time("09:15", "15:30")
        agg_df = agg_df.reset_index()
        logger.debug("Aggregated %d x %d-min candles", len(agg_df), interval_mins)
        return agg_df

    # ──────────────────────────────────────────────
    # INDICATOR CALCULATION
    # ──────────────────────────────────────────────

    @staticmethod
    def calculate_ema(series: pd.Series, period: int) -> pd.Series:
        """Calculate Exponential Moving Average."""
        return series.ewm(span=period, adjust=False).mean()

    def add_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Add EMA fast, EMA slow, and crossover columns to the candle DataFrame.
        Also adds 'pullback' column indicating if current candle touched fast EMA.
        """
        df = df.copy()
        df["ema_fast"] = self.calculate_ema(df["close"], config.EMA_FAST)
        df["ema_slow"] = self.calculate_ema(df["close"], config.EMA_SLOW)

        # Crossover detection:
        # crossover =  1 → fast crossed ABOVE slow (bullish → buy CE)
        # crossover = -1 → fast crossed BELOW slow (bearish → buy PE)
        # crossover =  0 → no crossover
        df["prev_ema_fast"] = df["ema_fast"].shift(1)
        df["prev_ema_slow"] = df["ema_slow"].shift(1)

        df["crossover"] = 0
        bullish_mask = (df["prev_ema_fast"] <= df["prev_ema_slow"]) & (df["ema_fast"] > df["ema_slow"])
        bearish_mask = (df["prev_ema_fast"] >= df["prev_ema_slow"]) & (df["ema_fast"] < df["ema_slow"])
        df.loc[bullish_mask, "crossover"] = 1
        df.loc[bearish_mask, "crossover"] = -1

        # Trend direction (based on last crossover)
        df["trend"] = df["crossover"].replace(0, np.nan).ffill().fillna(0).astype(int)

        # Pullback detection: price touched or came within tolerance % of fast EMA
        tol = config.PULLBACK_TOLERANCE_PCT / 100
        df["near_ema_fast"] = (
            (df["low"]  <= df["ema_fast"] * (1 + tol)) &
            (df["high"] >= df["ema_fast"] * (1 - tol))
        )

        return df

    # ──────────────────────────────────────────────
    # OPTION SELECTION
    # ──────────────────────────────────────────────

    def get_atm_strike(self, nifty_ltp: float) -> int:
        """Round Nifty spot to nearest strike (multiples of STRIKE_STEP)."""
        step = config.STRIKE_STEP
        atm = round(nifty_ltp / step) * step
        return int(atm + config.STRIKE_OFFSET)

    def get_nearest_expiry(self) -> str:
        """Return the nearest valid Nifty expiry date as YYYY-MM-DD string."""
        try:
            expiries = self.client.get_expiry_list()
            today = date.today()
            future_expiries = [e for e in expiries if datetime.strptime(e, "%Y-%m-%d").date() >= today]
            if future_expiries:
                return sorted(future_expiries)[0]
        except Exception:
            pass
        # Fallback: calculate next Thursday
        next_thu = get_next_thursday()
        return next_thu.strftime("%Y-%m-%d")

    def get_option_security_id(self, strike: int, option_type: str, expiry: str) -> Optional[str]:
        """
        Lookup the Dhan security_id for a specific Nifty option contract.
        option_type: 'CE' or 'PE'
        expiry: 'YYYY-MM-DD'
        Returns security_id string or None if not found.
        """
        try:
            chain = self.client.get_option_chain(expiry=expiry)
            options_data = chain.get("data", {})

            # Dhan option chain structure: data[strike_price][CE/PE] contains security details
            strike_str = str(strike)
            if strike_str in options_data:
                contract = options_data[strike_str].get(option_type, {})
                sec_id = contract.get("security_id") or contract.get("securityId")
                if sec_id:
                    logger.info("Found security_id=%s for Nifty %s %s %s", sec_id, expiry, strike, option_type)
                    return str(sec_id)

            # Alternative: search through all strikes
            for s_key, s_val in options_data.items():
                if int(float(s_key)) == strike:
                    contract = s_val.get(option_type, {})
                    sec_id = contract.get("security_id") or contract.get("securityId")
                    if sec_id:
                        return str(sec_id)

            logger.warning("Could not find security_id for %s %s %s", strike, option_type, expiry)
            return None
        except Exception as e:
            logger.error("Error looking up option security_id: %s", e)
            return None

    def get_full_nifty_data(self) -> pd.DataFrame:
        """Convenience: fetch candles + add all indicators in one call."""
        df = self.get_nifty_candles(interval_mins=config.CANDLE_MINS)
        if df.empty:
            return df
        df = self.add_indicators(df)
        return df
