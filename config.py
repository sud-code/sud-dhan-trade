"""
config.py — All configurable parameters for the Nifty Options Trading Bot.

CREDENTIALS:
  Do NOT hardcode credentials here.
  Copy .env.example → .env and fill in your Dhan Client ID and Access Token.
  The .env file is gitignored and will never be committed.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from the project root (same folder as this file)
load_dotenv(dotenv_path=Path(__file__).parent / ".env")

# ─────────────────────────────────────────────
# DHAN API CREDENTIALS  (loaded from .env)
# Get these from: https://dhanhq.co → My Account → API Access
# ─────────────────────────────────────────────
DHAN_CLIENT_ID    = os.getenv("DHAN_CLIENT_ID", "")
DHAN_ACCESS_TOKEN = os.getenv("DHAN_ACCESS_TOKEN", "")

# ─────────────────────────────────────────────
# INSTRUMENT SETTINGS (Nifty 50)
# ─────────────────────────────────────────────
NIFTY_SECURITY_ID     = "13"      # Nifty 50 index security ID on Dhan
NIFTY_INDEX_EXCHANGE  = "IDX_I"   # Segment for Nifty index data
NIFTY_FNO_EXCHANGE    = "NSE_FNO" # Segment for F&O orders
NIFTY_INSTRUMENT_TYPE = "INDEX"   # For data fetch

# Lot size: SEBI revised Nifty lot size to 75 from Nov 2024
NIFTY_LOT_SIZE = 75
NUM_LOTS       = 2                        # Number of lots per trade
QUANTITY       = NIFTY_LOT_SIZE * NUM_LOTS  # = 150 units

# ─────────────────────────────────────────────
# STRATEGY PARAMETERS
# ─────────────────────────────────────────────
EMA_FAST    = 9    # Fast EMA period
EMA_SLOW    = 21   # Slow EMA period
CANDLE_MINS = 5    # Candle timeframe in minutes (5-min chart)

# Pullback: price must come within this % of the fast EMA
PULLBACK_TOLERANCE_PCT = 0.15   # 0.15% tolerance around 9 EMA

# Minimum candles needed before we start looking for signals
MIN_CANDLES_REQUIRED = 30

# ─────────────────────────────────────────────
# RISK MANAGEMENT
# ─────────────────────────────────────────────
SL_POINTS     = 15   # Stop loss in option premium points
TARGET_POINTS = 25   # Target in option premium points (~1.6:1 RR)

# Fallback: SL/Target as % of entry price
SL_PCT     = 0.20   # 20% of entry premium
TARGET_PCT = 0.30   # 30% of entry premium

USE_POINTS_FOR_SLTP = True  # True = use points; False = use percentages

# ─────────────────────────────────────────────
# OPTION SELECTION
# ─────────────────────────────────────────────
STRIKE_OFFSET    = 0     # 0 = ATM, 50 = one OTM, -50 = one ITM
STRIKE_STEP      = 50    # Nifty strikes are multiples of 50
USE_WEEKLY_EXPIRY = True # True = nearest Thursday; False = monthly

# ─────────────────────────────────────────────
# TRADE TIMING (IST)
# ─────────────────────────────────────────────
MARKET_OPEN_TIME    = "09:15"  # Market opens
STRATEGY_START_TIME = "09:20"  # Wait 5 min for volatility to settle
NO_NEW_ENTRY_AFTER  = "14:30"  # Stop fresh entries after this
SQUARE_OFF_TIME     = "15:10"  # Force exit all open positions
MARKET_CLOSE_TIME   = "15:30"

# ─────────────────────────────────────────────
# TRADE LIMITS
# ─────────────────────────────────────────────
MAX_TRADES_PER_DAY = 2

# ─────────────────────────────────────────────
# POLL INTERVAL
# ─────────────────────────────────────────────
POLL_INTERVAL_SECONDS = 60  # How often to scan for signals

# ─────────────────────────────────────────────
# PAPER TRADING MODE
# Set to True  → simulate trades, no real orders placed
# Set to False → live trading with real money (validate strategy first!)
# ─────────────────────────────────────────────
PAPER_TRADE = True   # ← currently ON (safe default)

# ─────────────────────────────────────────────
# LOGGING  (files go into the logs/ folder)
# ─────────────────────────────────────────────
LOGS_DIR             = Path(__file__).parent / "logs"
LOGS_DIR.mkdir(exist_ok=True)

LOG_FILE             = str(LOGS_DIR / "trading_bot.log")
PAPER_TRADE_LOG_FILE = str(LOGS_DIR / "paper_trades.log")
LOG_LEVEL            = "INFO"  # DEBUG / INFO / WARNING / ERROR
