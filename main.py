"""
main.py — Main orchestrator for the Nifty EMA Pullback Trading Bot

HOW TO RUN:
  1. Fill in your credentials in config.py (DHAN_CLIENT_ID, DHAN_ACCESS_TOKEN)
  2. Install dependencies: pip install dhanhq pandas numpy pytz
  3. Run: python main.py

The bot will:
  - Wait until 09:20 IST (market settles)
  - Every 60 seconds: fetch Nifty candles, check for EMA crossover + pullback signal
  - On signal: place BUY order on relevant Nifty CE/PE option
  - Monitor LTP every 30 seconds: exit on Target or SL hit
  - Force close all positions at 15:10 IST
  - Print trade summary and shut down
"""

import logging
import sys
import time
from datetime import datetime, date

import pytz

import config
from dhan_client import DhanClient
from market_data import MarketData
from strategy import StrategyEngine
from trade_manager import TradeManager

# ──────────────────────────────────────────────────────────
# LOGGING SETUP
# ──────────────────────────────────────────────────────────
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(config.LOG_FILE),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("main")
IST = pytz.timezone("Asia/Kolkata")


def ist_now() -> datetime:
    return datetime.now(IST)


def ist_time_str() -> str:
    return ist_now().strftime("%H:%M")


def parse_time(t: str) -> tuple[int, int]:
    h, m = t.split(":")
    return int(h), int(m)


def is_after(t_str: str) -> bool:
    h, m = parse_time(t_str)
    now = ist_now()
    return (now.hour, now.minute) >= (h, m)


def is_before(t_str: str) -> bool:
    h, m = parse_time(t_str)
    now = ist_now()
    return (now.hour, now.minute) < (h, m)


def is_weekday() -> bool:
    return ist_now().weekday() < 5  # Mon=0 … Fri=4


def seconds_until(t_str: str) -> float:
    h, m = parse_time(t_str)
    now = ist_now()
    target = now.replace(hour=h, minute=m, second=0, microsecond=0)
    delta = (target - now).total_seconds()
    return max(0, delta)


# ──────────────────────────────────────────────────────────
# MAIN BOT LOOP
# ──────────────────────────────────────────────────────────

def run_bot():
    logger.info("=" * 60)
    logger.info("   Nifty EMA Pullback Options Bot — Starting Up")
    logger.info("=" * 60)

    # ── Paper Trade Mode Banner ────────────────────────────
    if config.PAPER_TRADE:
        logger.info("🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡")
        logger.info("   PAPER TRADING MODE — NO REAL ORDERS WILL BE PLACED")
        logger.info("   Signals & P&L are simulated using live market prices.")
        logger.info("   Paper trade log → %s", config.PAPER_TRADE_LOG_FILE)
        logger.info("   To go live: set PAPER_TRADE = False in config.py")
        logger.info("🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡🟡")
    else:
        logger.info("🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴")
        logger.info("   ⚠️  LIVE TRADING MODE — REAL ORDERS WILL BE PLACED")
        logger.info("   Real money is at risk. Ensure strategy is validated.")
        logger.info("🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴🔴")

    # if not is_weekday():
    #     logger.info("Today is a weekend. Markets are closed. Exiting.")
    #     return

    # ── Initialise components ──────────────────────────────
    try:
        client      = DhanClient()
        market_data = MarketData(client)
        strategy    = StrategyEngine()
        trade_mgr   = TradeManager(client, market_data, strategy)
    except Exception as e:
        logger.critical("Failed to initialise bot: %s", e)
        sys.exit(1)

    # ── Reset daily state ──────────────────────────────────
    strategy.reset_daily_state()

    # ── Wait for market to open and settle ────────────────
    if is_before(config.STRATEGY_START_TIME):
        wait_sec = seconds_until(config.STRATEGY_START_TIME)
        logger.info("Waiting %.0f seconds until strategy start time (%s IST)...",
                    wait_sec, config.STRATEGY_START_TIME)
        time.sleep(wait_sec)

    logger.info("Strategy active from %s IST", config.STRATEGY_START_TIME)

    # ── Resolve today's expiry ─────────────────────────────
    expiry = market_data.get_nearest_expiry()
    logger.info("Using expiry: %s", expiry)

    # ─────────────────────────────────────────────────────────
    # MAIN LOOP — runs every POLL_INTERVAL_SECONDS
    # ─────────────────────────────────────────────────────────
    while True:
        now_str = ist_time_str()

        # ── End of day: force square off ──────────────────
        if is_after(config.SQUARE_OFF_TIME):
            if trade_mgr.open_trade:
                logger.info("Reached square-off time (%s). Force closing position.", config.SQUARE_OFF_TIME)
                trade_mgr.force_square_off()
            trade_mgr.print_trade_summary()
            logger.info("Trading session complete. Bot shutting down.")
            break

        # ── Market closed ─────────────────────────────────
        if is_after(config.MARKET_CLOSE_TIME):
            logger.info("Market closed. Exiting.")
            break

        try:
            # ── Fetch live Nifty price ────────────────────
            nifty_ltp = client.get_nifty_ltp()
            logger.info("[%s] Nifty LTP: %.2f", now_str, nifty_ltp)

            # ── Monitor open trade (check SL/Target) ──────
            if trade_mgr.open_trade:
                trade_mgr.monitor_open_trade()

            # ── Look for new entry signals ─────────────────
            if (trade_mgr.open_trade is None
                    and strategy.can_take_trade
                    and is_before(config.NO_NEW_ENTRY_AFTER)):

                # Fetch & process Nifty candles
                df = market_data.get_full_nifty_data()

                if df is not None and len(df) >= config.MIN_CANDLES_REQUIRED:
                    # Determine ATM strike for current Nifty price
                    strike = market_data.get_atm_strike(nifty_ltp)
                    logger.debug("ATM Strike: %d | EMA9=%.2f | EMA21=%.2f",
                                 strike,
                                 df.iloc[-1]["ema_fast"],
                                 df.iloc[-1]["ema_slow"])

                    # Evaluate strategy
                    signal = strategy.evaluate(df, nifty_ltp, strike, expiry)

                    if signal:
                        logger.info("🚨 SIGNAL DETECTED: %s", signal.signal.value)
                        success = trade_mgr.execute_entry(signal)
                        if success:
                            logger.info("Trade entry executed successfully.")
                        else:
                            logger.warning("Trade entry failed. Will retry next cycle.")
                else:
                    logger.debug("Insufficient candle data (%d candles). Waiting...",
                                 len(df) if df is not None else 0)

            elif trade_mgr.open_trade:
                logger.debug("In trade. Skipping signal check.")
            elif not strategy.can_take_trade:
                logger.info("Max trades per day reached. Monitoring open positions only.")
            elif is_after(config.NO_NEW_ENTRY_AFTER):
                logger.info("Past %s — no new entries. Monitoring existing trade.",
                            config.NO_NEW_ENTRY_AFTER)

        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt received.")
            if trade_mgr.open_trade:
                logger.info("Closing open trade before exit...")
                trade_mgr.force_square_off()
            trade_mgr.print_trade_summary()
            logger.info("Bot stopped by user.")
            break

        except Exception as e:
            logger.error("Unexpected error in main loop: %s", e, exc_info=True)
            logger.info("Continuing after error...")

        # ── Sleep until next poll ──────────────────────────
        # If in a trade, check more frequently (every 30 sec)
        sleep_secs = 30 if trade_mgr.open_trade else config.POLL_INTERVAL_SECONDS
        logger.debug("Sleeping %d seconds...", sleep_secs)
        time.sleep(sleep_secs)


# ──────────────────────────────────────────────────────────
# ENTRY POINT
# ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    run_bot()
