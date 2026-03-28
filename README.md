# Sports Value Bot

A personal Telegram bot that picks 2 sports bets per book per day using Claude AI. Every morning at 9 AM ET it pulls live lines from FanDuel and DraftKings, asks Claude to pick the best plays with confidence ratings, and pushes the card straight to your Telegram. You log bets, settle results, and track your record — all from Telegram.

---

## How It Works

1. **9 AM ET daily** — bot pulls live odds from The Odds API across all active sports
2. Claude picks **2 bets per book** (FD + DK) with reasoning and a 1–5 star confidence rating
3. Each book also gets a **parlay assessment** — combined odds, confidence bar, and a vibe label
4. **Bet sizing** is automatic: 5% of your book bankroll per straight bet, 2% for parlays
5. You log bets with `/bet`, settle results with `/settle`, and check your record with `/record`

---

## Requirements

- Python 3.12+
- [uv](https://github.com/astral-sh/uv) for dependency management
- A Telegram bot token (from [@BotFather](https://t.me/BotFather))
- [The Odds API](https://the-odds-api.com) key (free tier: 500 requests/month)
- [OpenRouter](https://openrouter.ai) API key (for Claude access)

---

## Setup

### 1. Clone and install

```bash
git clone
cd sports-value-bot
uv sync
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in your keys:

```env
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
TELEGRAM_CHAT_ID=your_telegram_chat_id_here
ODDS_API_KEY=your_odds_api_key_here
OPENROUTER_API_KEY=your_openrouter_api_key_here
```

**Getting your Telegram Chat ID:** Message [@userinfobot](https://t.me/userinfobot) on Telegram — it will reply with your chat ID.

### 3. Run

```bash
uv run python bot.py
```

On first run the bot will:

- Create the `data/` and `logs/` directories automatically
- Send you a startup message on Telegram
- Schedule daily picks for 9 AM ET

### 4. Set your bankrolls

```
/setbank fd 100
/setbank dk 100
```

---

## Telegram Commands

### Picks

| Command  | Description                         |
| -------- | ----------------------------------- |
| `/lines` | Pull today's picks now (or refresh) |

### Betting

| Command    | Description                                |
| ---------- | ------------------------------------------ |
| `/bet fd1` | Log FanDuel pick #1                        |
| `/bet fd2` | Log FanDuel pick #2                        |
| `/bet dk1` | Log DraftKings pick #1                     |
| `/bet dk2` | Log DraftKings pick #2                     |
| `/bet fdp` | Log the FanDuel parlay                     |
| `/bet dkp` | Log the DraftKings parlay                  |
| `/bet fd`  | Log both FanDuel straight picks at once    |
| `/bet dk`  | Log both DraftKings straight picks at once |

### Settling

| Command          | Description        |
| ---------------- | ------------------ |
| `/settle [ID] W` | Mark bet as a win  |
| `/settle [ID] L` | Mark bet as a loss |
| `/settle [ID] P` | Mark bet as a push |

Bet IDs are shown when you log a bet (e.g. `A1B2C3D4`).

### Tracking

| Command                | Description                                      |
| ---------------------- | ------------------------------------------------ |
| `/bank`                | Show current bankrolls and P&L from bets         |
| `/setbank fd [amount]` | Set FanDuel bankroll                             |
| `/setbank dk [amount]` | Set DraftKings bankroll                          |
| `/pending`             | List unsettled bets                              |
| `/record`              | W/L record with per-book and per-sport breakdown |
| `/history`             | Full bet history                                 |
| `/quota`               | Check Odds API usage remaining                   |

---

## Bankroll Management

- Bankrolls are tracked separately for FanDuel and DraftKings
- **Straight bets:** 5% of the book's current balance
- **Parlays:** 2% of the book's current balance
- P&L shown in `/bank` is calculated from actual settled bet outcomes — not from balance changes
- Use `/setbank` anytime you deposit or withdraw on a book — it just overrides the balance

---

## Deployment (Linux / Debian)

### Running as a systemd service

Create `/etc/systemd/system/sportsbot.service`:

```ini
[Unit]
Description=Sports Value Bot
After=network.target

[Service]
Type=simple
User=your_user
WorkingDirectory=/path/to/sports-value-bot
ExecStart=/path/to/sports-value-bot/.venv/bin/python bot.py
Restart=on-failure
RestartSec=10
EnvironmentFile=/path/to/sports-value-bot/.env

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable sportsbot
sudo systemctl start sportsbot
sudo systemctl status sportsbot
```

### Moving your data to a new server

Your picks history, bankrolls, and API quota usage all live in `data/`. To migrate:

```bash
# On old server
zip -r data.zip data/

# Copy to new server, then unzip in the bot directory
unzip data.zip
```

---

## Debugging

Set `DEBUG=true` in your `.env` to enable verbose logging from all libraries. Without it, only bot-level logs are shown.

```env
DEBUG=true
```

Logs are written to `logs/bot.log`.

---

## Project Structure

```
sports-value-bot/
├── bot.py            # Main bot — handlers, scheduler, startup
├── ai_picker.py      # Claude integration — picks 2 bets per book
├── odds_client.py    # The Odds API client with caching and quota tracking
├── bankroll.py       # Bankroll management and bet history
├── formatter.py      # Telegram message formatting
├── config.py         # All settings and constants
├── pyproject.toml    # Dependencies
├── .env.example      # Environment variable template
├── data/             # Runtime data (auto-created, not committed)
│   ├── bankroll_fanduel.json
│   ├── bankroll_draftkings.json
│   ├── bet_history.json
│   ├── odds_cache.json
│   └── quota_usage.json
└── logs/             # Log files (auto-created, not committed)
    └── bot.log
```

---

## API Usage Notes

The Odds API free tier includes **500 requests/month**. The bot caches odds for 4 hours to minimize usage. The bot will warn you in Telegram when you're running low:

- Below 100 remaining: warning sent, fewer sports checked
- Below 50 remaining: critical warning

Use `/quota` anytime to check your current usage.
