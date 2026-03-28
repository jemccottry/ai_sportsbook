"""
bot.py — Main Telegram bot. Clean, simple, fun.
Two picks a day. Track how you did.
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import time
from typing import Optional

import pytz
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

import config
import bankroll
import formatter
from ai_picker import DailyPick, pick_daily_bets
from odds_client import OddsClient

# ─── Logging ─────────────────────────────────────────────────────────────────────

os.makedirs("logs", exist_ok=True)
os.makedirs("data", exist_ok=True)

logging.basicConfig(
    level=logging.DEBUG if config.DEBUG else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(config.LOG_FILE),
    ],
)

# Silence chatty libraries unless DEBUG=true
if not config.DEBUG:
    for noisy in ("httpx", "httpcore", "apscheduler", "telegram", "hpack"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

# ─── State ───────────────────────────────────────────────────────────────────────

KEY_FD_PICKS   = "today_fd_picks"   # list of 2 DailyPick
KEY_DK_PICKS   = "today_dk_picks"   # list of 2 DailyPick
KEY_FD_PARLAY  = "today_fd_parlay"  # ParlayAssessment
KEY_DK_PARLAY  = "today_dk_parlay"  # ParlayAssessment


# ─── Helpers ─────────────────────────────────────────────────────────────────────

async def _send(update: Update, text: str) -> None:
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


async def _push(context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    """Send a message directly to the configured chat ID."""
    try:
        await context.bot.send_message(config.TELEGRAM_CHAT_ID, text, parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.error(f"Push to {config.TELEGRAM_CHAT_ID} failed: {e}")


def _get_picks(context: ContextTypes.DEFAULT_TYPE, book: str) -> list[Optional[DailyPick]]:
    key = KEY_FD_PICKS if book == "fanduel" else KEY_DK_PICKS
    return context.bot_data.get(key, [None, None])


# ─── Core Pipeline ───────────────────────────────────────────────────────────────

async def run_picks(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fetch today's games, ask Claude for picks, push the card."""

    client = OddsClient()
    quota = client.quota.get_data()
    remaining = quota.get("remaining", 500)
    if remaining < config.QUOTA_CRITICAL_THRESHOLD:
        await _push(context, f"⚠️ API quota critical: {remaining} left. Checking fewer sports today.")
    elif remaining < config.QUOTA_LOW_THRESHOLD:
        await _push(context, f"⚠️ API quota low: {remaining} left.")

    await _push(context, "🔄 Checking today's slate...")

    games = await client.fetch_todays_games()
    if not games:
        await _push(context, "⚠️ No games found today — might be an off day or API issue.")
        return

    picks = await pick_daily_bets(games)

    fd_data = picks.get("fanduel", {})
    dk_data = picks.get("draftkings", {})
    fd_picks  = fd_data.get("picks",  [None, None])
    dk_picks  = dk_data.get("picks",  [None, None])
    fd_parlay = fd_data.get("parlay", None)
    dk_parlay = dk_data.get("parlay", None)

    context.bot_data[KEY_FD_PICKS]  = fd_picks
    context.bot_data[KEY_DK_PICKS]  = dk_picks
    context.bot_data[KEY_FD_PARLAY] = fd_parlay
    context.bot_data[KEY_DK_PARLAY] = dk_parlay

    if all(p is None for p in fd_picks + dk_picks):
        await _push(context, "⚠️ AI couldn't generate picks today. Check your OPENROUTER_API_KEY or try /lines again.")
        return

    all_bankrolls = bankroll.get_all_bankrolls()
    msg = formatter.format_daily_picks(
        fd_picks, dk_picks, all_bankrolls,
        fd_parlay=fd_parlay, dk_parlay=dk_parlay,
    )
    await _push(context, msg)


# ─── Command Handlers ────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_help())


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_help())


async def cmd_lines(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Get today's picks (or refresh)."""
    await run_picks(context)


async def cmd_bank(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_bankroll_status(bankroll.get_all_bankrolls()))


async def cmd_setbank(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /setbank fd [amount]
    /setbank dk [amount]
    """
    args = context.args

    if len(args) < 2:
        await _send(update, "Usage: /setbank fd [amount] or /setbank dk [amount]\nExample: /setbank fd 500")
        return

    book_map = {"fd": "fanduel", "fanduel": "fanduel", "dk": "draftkings", "draftkings": "draftkings"}
    book = book_map.get(args[0].lower())
    if not book:
        await _send(update, "Book must be <code>fd</code> or <code>dk</code>")
        return

    try:
        amount = float(args[1].replace("$", "").replace(",", ""))
        if amount < 0:
            raise ValueError
    except ValueError:
        await _send(update, f"Invalid amount: {args[1]}")
        return

    bankroll.set_bankroll(book, amount)
    await _send(update, f"{config.BOOK_EMOJI[book]} {config.BOOKS[book]} bankroll set to <b>${amount:,.2f}</b>")


async def cmd_bet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /bet fd1  — log FanDuel pick #1
    /bet fd2  — log FanDuel pick #2
    /bet dk1  — log DraftKings pick #1
    /bet dk2  — log DraftKings pick #2
    /bet fd   — log both FanDuel picks at once
    /bet dk   — log both DraftKings picks at once
    """
    args = context.args

    if not args:
        await _send(update,
            "Usage:\n"
            "<code>/bet fd1</code> or <code>/bet fd2</code> — log a FanDuel pick\n"
            "<code>/bet dk1</code> or <code>/bet dk2</code> — log a DraftKings pick\n"
            "<code>/bet fdp</code> or <code>/bet dkp</code> — log the parlay for that book\n"
            "<code>/bet fd</code> or <code>/bet dk</code> — log both straight picks for that book\n\n"
            "Run /lines first to get today's picks."
        )
        return

    slot = args[0].lower()

    # Resolve to (book, pick_index or None for both)
    slot_map = {
        "fd1": ("fanduel", 0),    "fd2": ("fanduel", 1),
        "dk1": ("draftkings", 0), "dk2": ("draftkings", 1),
        "fd":  ("fanduel", None), "fanduel":    ("fanduel", None),
        "dk":  ("draftkings", None), "draftkings": ("draftkings", None),
        "fdp": ("fanduel", "parlay"),
        "dkp": ("draftkings", "parlay"),
    }
    if slot not in slot_map:
        await _send(update, "Use fd1, fd2, dk1, dk2, fdp, or dkp (e.g. <code>/bet fd1</code>)")
        return

    book, pick_idx = slot_map[slot]
    picks = _get_picks(context, book)

    # ── Parlay bet ───────────────────────────────────────────────────────────────
    if pick_idx == "parlay":
        parlay_key = KEY_FD_PARLAY if book == "fanduel" else KEY_DK_PARLAY
        parlay = context.bot_data.get(parlay_key)
        p1 = picks[0] if picks else None
        p2 = picks[1] if len(picks) > 1 else None

        if not parlay or not p1 or not p2:
            await _send(update, "No parlay available. Run /lines first.")
            return

        # Build a synthetic pick for the parlay entry
        from ai_picker import DailyPick as _DP
        parlay_pick = _DP(
            sport="PARLAY",
            game_id=f"parlay_{p1.game_id}_{p2.game_id}",
            home_team=p1.home_team,
            away_team=p2.away_team,
            commence_time=p1.commence_time,
            book=book,
            selection=f"{p1.selection} + {p2.selection}",
            market="parlay",
            bet_type="parlay",
            point=None,
            odds=parlay.odds,
            reason=parlay.note,
            confidence=round(parlay.confidence_pct / 20),  # 0-100 → 0-5 stars
        )
        br = bankroll.get_bankroll(book)
        bet_amount = max(
            round(br["balance"] * config.PARLAY_BET_PCT / 100, 2),
            config.MIN_BET_AMOUNT,
        )
        record = bankroll.record_bet(parlay_pick, bet_amount)
        pot_win = formatter._potential_win(bet_amount, parlay.odds)
        book_emoji = config.BOOK_EMOJI[book]
        book_name = config.BOOKS[book]

        await _send(
            update,
            f"🎰 <b>Parlay logged: {record['id']}</b>\n\n"
            f"{book_emoji} {book_name}\n"
            f"<b>{p1.selection} + {p2.selection} ({formatter._odds_str(parlay.odds)})</b>\n\n"
            f"💰 ${bet_amount:.2f} → win ${pot_win:.2f}\n\n"
            f"Settle: <code>/settle {record['id']} W</code>"
        )
        return

    # ── Single or both picks ─────────────────────────────────────────────────────
    if pick_idx is not None:
        to_log = [(pick_idx, picks[pick_idx] if pick_idx < len(picks) else None)]
    else:
        to_log = [(i, picks[i] if i < len(picks) else None) for i in range(2)]

    messages = []
    for idx, pick in to_log:
        abbrev = "fd" if book == "fanduel" else "dk"
        label = f"{abbrev.upper()}{idx + 1}"
        if not pick:
            messages.append(f"No pick {label} found. Run /lines first.")
            continue

        bet_amount = bankroll.default_bet_size(book)
        record = bankroll.record_bet(pick, bet_amount)
        book_emoji = config.BOOK_EMOJI[book]
        book_name = config.BOOKS[book]
        pot_win = formatter._potential_win(bet_amount, pick.odds)

        messages.append(
            f"✅ <b>Logged {label}: {record['id']}</b>\n"
            f"{book_emoji} {book_name} — <b>{pick.selection} ({formatter._odds_str(pick.odds)})</b>\n"
            f"<i>{pick.away_team} @ {pick.home_team}</i>\n"
            f"💰 ${bet_amount:.2f} → win ${pot_win:.2f}\n"
            f"Settle: <code>/settle {record['id']} W</code>"
        )

    await _send(update, "\n\n".join(messages))


async def cmd_settle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /settle [ID] [W/L/P]
    """
    args = context.args

    if len(args) < 2:
        await _send(update, "Usage: /settle [BET_ID] [W/L/P]\nExample: /settle A1B2C3D4 W")
        return

    try:
        bet = bankroll.settle_bet(args[0].upper(), args[1])
    except ValueError as e:
        await _send(update, f"❌ {e}")
        return

    result = bet["result"]
    result_emoji = config.RESULT_EMOJI.get(result, "?")
    book = bet["book"]
    book_name = config.BOOKS.get(book, book)
    book_emoji = config.BOOK_EMOJI.get(book, "📒")
    pnl = bet["net_pnl"]
    new_bal = bankroll.get_bankroll(book)["balance"]

    await _send(
        update,
        f"{result_emoji} <b>{result} — {bet['id']}</b>\n\n"
        f"{book_emoji} {book_name}\n"
        f"{bet.get('selection', '?')}\n\n"
        f"P&L: <b>{formatter._dollars(pnl)}</b>\n"
        f"New {book_name} balance: <b>${new_bal:,.2f}</b>"
    )


async def cmd_pending(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_pending(bankroll.get_pending_bets()))


async def cmd_record(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_record(bankroll.get_record()))


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send(update, formatter.format_bet_history(bankroll.get_bet_history()))


async def cmd_quota(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = OddsClient()
    await _send(update, formatter.format_quota(client.quota.get_data()))


# ─── Scheduler ───────────────────────────────────────────────────────────────────

async def scheduled_daily(context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info("Running scheduled daily picks...")
    await run_picks(context)


# ─── Main ────────────────────────────────────────────────────────────────────────

def main() -> None:
    token = config.TELEGRAM_BOT_TOKEN
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN not set")
        sys.exit(1)

    if not config.TELEGRAM_CHAT_ID:
        logger.error("TELEGRAM_CHAT_ID not set — set it in your .env file")
        sys.exit(1)

    app = Application.builder().token(token).build()

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("help",    cmd_help))
    app.add_handler(CommandHandler("lines",   cmd_lines))
    app.add_handler(CommandHandler("bank",    cmd_bank))
    app.add_handler(CommandHandler("setbank", cmd_setbank))
    app.add_handler(CommandHandler("bet",     cmd_bet))
    app.add_handler(CommandHandler("settle",  cmd_settle))
    app.add_handler(CommandHandler("pending", cmd_pending))
    app.add_handler(CommandHandler("record",  cmd_record))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("quota",   cmd_quota))

    eastern = pytz.timezone(config.TIMEZONE)
    app.job_queue.run_daily(
        scheduled_daily,
        time=time(hour=config.DAILY_PULL_HOUR, minute=config.DAILY_PULL_MINUTE, tzinfo=eastern),
        name="daily_picks",
    )

    async def on_startup(app: Application) -> None:
        await app.bot.send_message(
            config.TELEGRAM_CHAT_ID,
            "✅ <b>Sports Value Bot is live.</b>\n\nPicks drop at 9 AM ET. Use /lines to pull them now, or /help to see all commands.",
            parse_mode=ParseMode.HTML,
        )

    app.post_init = on_startup

    logger.info("Bot started.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
