# Nifty EMA Pullback Options Bot

Automated intraday options trading bot for **Nifty 50** using the **Dhan API**.

Implements an **EMA crossover + pullback entry** strategy on a 5-minute chart, with automatic SL/Target monitoring and end-of-day square-off.

---

## Strategy

| Signal | Condition |
|--------|-----------|
| **Buy CE** | 9 EMA crosses above 21 EMA → price pulls back to 9 EMA → bounces up |
| **Buy PE** | 9 EMA crosses below 21 EMA → price pulls back to 9 EMA → bounces down |

- Entry: ATM strike, 2 lots (150 qty)
- Stop Loss: 15 points on option premium
- Target: 25 points on option premium
- Max trades/day: 2
- Force square-off: 15:10 IST

---

## Project Structure

```
nifty-bot/
├── .vscode/
│   ├── settings.json       # Python interpreter & formatting
│   └── launch.json         # Debug config (F5 to run)
├── logs/                   # Runtime logs (gitignored)
├── .env                    # Your credentials (gitignored — never commit)
├── .env.example            # Template showing required env vars
├── .gitignore
├── requirements.txt
├── README.md
├── config.py               # All strategy & timing parameters
├── dhan_client.py          # Dhan API wrapper
├── market_data.py          # Candle fetch, EMA calculation
├── strategy.py             # Signal detection logic
├── trade_manager.py        # Order execution & position monitoring
└── main.py                 # Main runner / entry point
```

---

## Setup

### 1. Clone / copy the project

```bash
mkdir -p ~/trade
cp -r /path/to/nifty-bot ~/trade/nifty-bot
cd ~/trade/nifty-bot
```

### 2. Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate        # Mac/Linux
# .venv\Scripts\activate         # Windows
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Set up credentials

```bash
cp .env.example .env
```

Open `.env` and fill in your Dhan credentials:
```
DHAN_CLIENT_ID=1000000123
DHAN_ACCESS_TOKEN=eyJ...your_token
```

Get these from [dhanhq.co](https://dhanhq.co) → My Account → API Access.

### 5. Run in Paper Trade mode (safe — default)

```bash
python main.py
```

Paper trade mode is **ON by default** (`PAPER_TRADE = True` in `config.py`).
No real orders are placed. All signals and P&L are simulated using live prices.
Paper trade records are saved to `logs/paper_trades.log`.

### 6. Go live

Once you're satisfied with paper trading results:
1. Open `config.py`
2. Change `PAPER_TRADE = True` → `PAPER_TRADE = False`
3. Run `python main.py`

---

## Configuration

All settings are in `config.py`. Key ones:

| Setting | Default | Description |
|---------|---------|-------------|
| `PAPER_TRADE` | `True` | Simulate trades (safe). Set False for live. |
| `EMA_FAST` | `9` | Fast EMA period |
| `EMA_SLOW` | `21` | Slow EMA period |
| `SL_POINTS` | `15` | Stop loss in option points |
| `TARGET_POINTS` | `25` | Target in option points |
| `NUM_LOTS` | `2` | Number of Nifty lots per trade |
| `MAX_TRADES_PER_DAY` | `2` | Max trades per session |
| `STRATEGY_START_TIME` | `09:20` | Bot starts scanning at this IST time |
| `SQUARE_OFF_TIME` | `15:10` | Force closes all positions at this IST time |

---

## Logs

| File | Contents |
|------|----------|
| `logs/trading_bot.log` | Full bot activity — signals, orders, errors |
| `logs/paper_trades.log` | CSV of all paper trades with P&L |

---

## Running Automatically (Daily)

The bot is configured to run automatically every weekday at **9:10 AM IST** via the Cowork scheduled task (`nifty-trading-bot`). You can also run it manually anytime with `python main.py`.

---

## Disclaimer

This bot is for **educational and research purposes**. Trading in options involves significant financial risk. Always validate your strategy with paper trading before going live. The authors are not responsible for any financial losses.
