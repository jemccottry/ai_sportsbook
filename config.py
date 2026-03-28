"""
config.py — All settings and constants.
Secrets come from environment variables.
"""

import os

from dotenv import load_dotenv
load_dotenv()

# ─── API Keys (from environment) ───────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = int(os.environ.get("TELEGRAM_CHAT_ID", "0"))  # your personal chat ID
ODDS_API_KEY       = os.environ.get("ODDS_API_KEY", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
DEBUG              = os.environ.get("DEBUG", "").lower() in ("1", "true", "yes")

# ─── OpenRouter / AI ────────────────────────────────────────────────────────────
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "anthropic/claude-sonnet-4-5"
AI_TIMEOUT_SECONDS = 90

# ─── The Odds API ───────────────────────────────────────────────────────────────
ODDS_API_BASE_URL = "https://api.the-odds-api.com"
ODDS_API_VERSION = "v4"
TARGET_BOOKMAKERS = ["fanduel", "draftkings"]
MARKET_TYPES = ["h2h", "spreads", "totals"]

# ─── Sport Keys: display name → The Odds API sport_key ─────────────────────────
SPORT_KEYS = {
    "NFL":              "americanfootball_nfl",
    "NBA":              "basketball_nba",
    "MLB":              "baseball_mlb",
    "NHL":              "icehockey_nhl",
    "NCAAF":            "americanfootball_ncaaf",
    "NCAAB":            "basketball_ncaab",
    "MLS":              "soccer_usa_mls",
    "WNBA":             "basketball_wnba",
    "UFC/MMA":          "mma_mixed_martial_arts",
    "EPL":              "soccer_epl",
    "La Liga":          "soccer_spain_la_liga",
    "Serie A":          "soccer_italy_serie_a",
    "Bundesliga":       "soccer_germany_bundesliga",
    "Ligue 1":          "soccer_france_ligue_one",
    "Champions League": "soccer_uefa_champs_league",
    "Europa League":    "soccer_uefa_europa_league",
    "Liga MX":          "soccer_mexico_ligamx",
    "ATP":              "tennis_atp_french_open",
    "WTA":              "tennis_wta_french_open",
    "PGA":              "golf_pga_championship",
    "CFL":              "americanfootball_cfl",
    "AFL":              "aussierules_afl",
    "NRL":              "rugbyleague_nrl",
}
SPORT_KEY_TO_NAME = {v: k for k, v in SPORT_KEYS.items()}

# Priority sports — these are checked first when many sports are active
PRIORITY_SPORTS = ["NFL", "NBA", "MLB", "NHL", "NCAAB", "NCAAF", "UFC/MMA", "EPL"]

# ─── Odds filter — ignore extreme lines when presenting to Claude ───────────────
MAX_ODDS_SHOW = 250    # don't show odds over +250 to Claude (not worth betting)
MIN_ODDS_SHOW = -250   # don't show odds under -250 (no value in massive favorites)

# ─── Bankroll ───────────────────────────────────────────────────────────────────
DEFAULT_BANKROLL = 1000.0   # per book
DEFAULT_BET_PCT = 5.0       # straight bets = 5% of book bankroll
PARLAY_BET_PCT  = 2.0       # parlays = 2% of book bankroll
MIN_BET_AMOUNT  = 5.0
MAX_BET_PCT     = 10.0

BOOKS = {
    "fanduel":    "FanDuel",
    "draftkings": "DraftKings",
}

# ─── Cache / Quota ──────────────────────────────────────────────────────────────
CACHE_TTL_HOURS = 4
QUOTA_LOW_THRESHOLD = 100
QUOTA_CRITICAL_THRESHOLD = 50

# ─── Scheduler ──────────────────────────────────────────────────────────────────
DAILY_PULL_HOUR = 9
DAILY_PULL_MINUTE = 0
TIMEZONE = "US/Eastern"

# ─── Data Paths ─────────────────────────────────────────────────────────────────
DATA_DIR = "data"
BANKROLL_FD_FILE    = f"{DATA_DIR}/bankroll_fanduel.json"
BANKROLL_DK_FILE    = f"{DATA_DIR}/bankroll_draftkings.json"
BET_HISTORY_FILE    = f"{DATA_DIR}/bet_history.json"
QUOTA_FILE          = f"{DATA_DIR}/quota_usage.json"
ODDS_CACHE_FILE     = f"{DATA_DIR}/odds_cache.json"
LOG_FILE            = "logs/bot.log"

# ─── Display Emoji Maps ─────────────────────────────────────────────────────────
SPORT_EMOJI = {
    "NFL": "🏈", "NBA": "🏀", "MLB": "⚾", "NHL": "🏒",
    "NCAAF": "🏈", "NCAAB": "🏀", "MLS": "⚽", "WNBA": "🏀",
    "UFC/MMA": "🥊", "EPL": "⚽", "La Liga": "⚽", "Serie A": "⚽",
    "Bundesliga": "⚽", "Ligue 1": "⚽", "Champions League": "⚽",
    "Europa League": "⚽", "Liga MX": "⚽", "ATP": "🎾",
    "WTA": "🎾", "PGA": "⛳", "CFL": "🏈", "AFL": "🏉", "NRL": "🏉",
}

BOOK_EMOJI = {
    "fanduel":    "📗",
    "draftkings": "📙",
}

RESULT_EMOJI = {
    "W": "✅",
    "L": "❌",
    "P": "↩️",
}
