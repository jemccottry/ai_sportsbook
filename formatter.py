"""
formatter.py — Telegram message formatting (HTML parse mode).
Casual, fun, readable. Not a spreadsheet.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import config
from ai_picker import DailyPick, ParlayAssessment

MSG_LIMIT = 3800


# ─── Helpers ─────────────────────────────────────────────────────────────────────

def _odds_str(odds: int) -> str:
    return f"+{odds}" if odds > 0 else str(odds)


def _dollars(val: float) -> str:
    sign = "+" if val >= 0 else ""
    return f"{sign}${val:,.2f}"


def _game_time_str(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%a %b %-d, %-I:%M %p ET")
    except Exception:
        return iso[:16]


def _potential_win(bet_amount: float, odds: int) -> float:
    if odds > 0:
        return round(bet_amount * odds / 100, 2)
    else:
        return round(bet_amount * 100 / abs(odds), 2)


# ─── Daily Picks Card ────────────────────────────────────────────────────────────

def _stars(confidence: int) -> str:
    """Convert 1–5 confidence to filled/empty stars."""
    filled = "⭐" * confidence
    empty = "☆" * (5 - confidence)
    return filled + empty


def _confidence_bar(pct: int) -> str:
    """Convert 0–100% to a 10-segment bar."""
    filled = round(pct / 10)
    return "█" * filled + "░" * (10 - filled)


def _pick_block(pick: Optional[DailyPick], book_key: str, num: int, bankrolls: dict) -> str:
    """Format one pick as a numbered card with confidence stars."""
    abbrev = "fd" if book_key == "fanduel" else "dk"
    slot = f"{abbrev}{num}"  # fd1, fd2, dk1, dk2

    if not pick:
        return f"<b>#{num}</b> <i>No pick available</i>"

    sport_emoji = config.SPORT_EMOJI.get(pick.sport, "🎯")
    br = bankrolls.get(book_key, {})
    balance = br.get("balance", config.DEFAULT_BANKROLL)
    bet_amt = max(balance * config.DEFAULT_BET_PCT / 100, config.MIN_BET_AMOUNT)
    bet_amt = round(bet_amt, 2)
    pot_win = _potential_win(bet_amt, pick.odds)
    stars = _stars(pick.confidence)

    return (
        f"{sport_emoji} <b>#{num} {pick.selection} ({_odds_str(pick.odds)})</b>  {stars}\n"
        f"<i>{pick.away_team} @ {pick.home_team}</i>  •  {_game_time_str(pick.commence_time)}\n"
        f"💬 {pick.reason}\n"
        f"💰 ${bet_amt:.2f} → win ${pot_win:.2f}  •  <code>/bet {slot}</code>"
    )


def _parlay_block(
    parlay: Optional[ParlayAssessment],
    picks: list[Optional[DailyPick]],
    book_key: str,
    bankrolls: dict,
) -> str:
    """Format the parlay section for one book."""
    p1 = picks[0] if picks else None
    p2 = picks[1] if len(picks) > 1 else None

    if not parlay or not p1 or not p2:
        return ""

    abbrev = "fd" if book_key == "fanduel" else "dk"
    legs = f"{p1.selection} + {p2.selection}"
    bar = _confidence_bar(parlay.confidence_pct)
    pct = parlay.confidence_pct
    parlay_odds_str = _odds_str(parlay.odds)

    br = bankrolls.get(book_key, {})
    balance = br.get("balance", config.DEFAULT_BANKROLL)
    bet_amt = max(round(balance * config.PARLAY_BET_PCT / 100, 2), config.MIN_BET_AMOUNT)
    pot_win = _potential_win(bet_amt, parlay.odds)

    # Confidence label
    if pct >= 65:
        label = "Feeling it 🔥"
    elif pct >= 50:
        label = "Worth a shot 👍"
    elif pct >= 35:
        label = "Risky but fun 🎲"
    else:
        label = "Long shot 😬"

    return (
        f"🎰 <b>Parlay: {legs}</b>\n"
        f"Odds: <b>{parlay_odds_str}</b>  •  {label}\n"
        f"{bar} {pct}%\n"
        f"💬 {parlay.note}\n"
        f"💰 ${bet_amt:.2f} → win ${pot_win:.2f}  •  <code>/bet {abbrev}p</code>"
    )


def format_daily_picks(
    fd_picks: list[Optional[DailyPick]],
    dk_picks: list[Optional[DailyPick]],
    bankrolls: dict,
    fd_parlay: Optional[ParlayAssessment] = None,
    dk_parlay: Optional[ParlayAssessment] = None,
    date_str: Optional[str] = None,
) -> str:
    if date_str is None:
        date_str = datetime.now(timezone.utc).strftime("%A, %B %-d")

    fd_bal = bankrolls.get("fanduel", {}).get("balance", 0)
    dk_bal = bankrolls.get("draftkings", {}).get("balance", 0)

    lines = [
        f"<b>🎯 TODAY'S PICKS — {date_str}</b>",
        "",
        f"📗 <b>FanDuel</b>  (bank: ${fd_bal:,.2f})",
        "",
        _pick_block(fd_picks[0] if fd_picks else None, "fanduel", 1, bankrolls),
        "",
        _pick_block(fd_picks[1] if len(fd_picks) > 1 else None, "fanduel", 2, bankrolls),
    ]

    fd_parlay_block = _parlay_block(fd_parlay, fd_picks, "fanduel", bankrolls)
    if fd_parlay_block:
        lines += ["", "─" * 20, "", fd_parlay_block]

    lines += [
        "",
        "─" * 28,
        "",
        f"📙 <b>DraftKings</b>  (bank: ${dk_bal:,.2f})",
        "",
        _pick_block(dk_picks[0] if dk_picks else None, "draftkings", 1, bankrolls),
        "",
        _pick_block(dk_picks[1] if len(dk_picks) > 1 else None, "draftkings", 2, bankrolls),
    ]

    dk_parlay_block = _parlay_block(dk_parlay, dk_picks, "draftkings", bankrolls)
    if dk_parlay_block:
        lines += ["", "─" * 20, "", dk_parlay_block]

    return "\n".join(lines)


# ─── Bankroll Status ─────────────────────────────────────────────────────────────

def format_bankroll_status(all_bankrolls: dict) -> str:
    fd = all_bankrolls.get("fanduel", {})
    dk = all_bankrolls.get("draftkings", {})
    combined = all_bankrolls.get("combined", {})

    fd_bal = fd.get("balance", 0)
    dk_bal = dk.get("balance", 0)
    fd_pnl = fd.get("pnl", 0)
    dk_pnl = dk.get("pnl", 0)
    comb_bal = combined.get("balance", fd_bal + dk_bal)
    comb_pnl = combined.get("pnl", 0)

    return (
        "<b>🏦 BANKROLLS</b>\n"
        "\n"
        f"📗 <b>FanDuel:</b> ${fd_bal:,.2f}  ({_dollars(fd_pnl)} from bets)\n"
        f"📙 <b>DraftKings:</b> ${dk_bal:,.2f}  ({_dollars(dk_pnl)} from bets)\n"
        "\n"
        f"💼 Combined: <b>${comb_bal:,.2f}</b>  ({_dollars(comb_pnl)} from bets)"
    )


# ─── Record ─────────────────────────────────────────────────────────────────────

def format_record(record: dict) -> str:
    ov = record.get("overall", {})
    per_book = record.get("per_book", {})
    per_sport = record.get("per_sport", {})
    streak = record.get("streak", "—")
    pending = record.get("pending_count", 0)
    total = record.get("total_bets", 0)

    w = ov.get("wins", 0)
    l = ov.get("losses", 0)
    p = ov.get("pushes", 0)
    push_str = f"-{p}" if p > 0 else ""
    wr = ov.get("win_rate", 0.0)
    pnl = ov.get("total_pnl", 0.0)
    roi = ov.get("roi_pct", 0.0)

    lines = [
        "<b>📊 RECORD</b>",
        "",
        f"<b>{w}-{l}{push_str}</b> ({wr:.0f}% wins)  •  {_dollars(pnl)}  •  ROI {roi:+.1f}%",
        f"Streak: {streak}  |  Pending: {pending}  |  Total logged: {total}",
    ]

    if per_book:
        lines += ["", "<b>By book:</b>"]
        for bk in ("fanduel", "draftkings"):
            d = per_book.get(bk, {})
            if d.get("total", 0) == 0:
                continue
            emoji = config.BOOK_EMOJI.get(bk, "📒")
            name = config.BOOKS.get(bk, bk)
            bw, bl = d.get("wins", 0), d.get("losses", 0)
            bp = d.get("pushes", 0)
            bpush_str = f"-{bp}" if bp > 0 else ""
            bpnl = d.get("total_pnl", 0.0)
            lines.append(f"{emoji} {name}: {bw}-{bl}{bpush_str}  •  {_dollars(bpnl)}")

    if per_sport:
        lines += ["", "<b>By sport:</b>"]
        for sport, d in sorted(per_sport.items(), key=lambda x: -x[1].get("total_pnl", 0)):
            if d.get("total", 0) == 0:
                continue
            emoji = config.SPORT_EMOJI.get(sport, "🎯")
            sw, sl = d.get("wins", 0), d.get("losses", 0)
            spnl = d.get("total_pnl", 0.0)
            lines.append(f"{emoji} {sport}: {sw}-{sl}  •  {_dollars(spnl)}")

    return "\n".join(lines)


# ─── Bet History ─────────────────────────────────────────────────────────────────

def format_bet_history(history: list[dict], limit: int = 15) -> str:
    if not history:
        return "<b>📋 BET HISTORY</b>\n\nNo bets logged yet. Use /lines to get picks, then /bet fd or /bet dk to log them."

    recent = sorted(history, key=lambda b: b.get("date", ""), reverse=True)[:limit]

    lines = [f"<b>📋 BET HISTORY</b> (last {len(recent)})"]
    for b in recent:
        result = b.get("result")
        r_emoji = config.RESULT_EMOJI.get(result, "⏳") if result else "⏳"
        book_emoji = config.BOOK_EMOJI.get(b.get("book", ""), "📒")
        book_name = config.BOOKS.get(b.get("book", ""), "?")
        pnl = b.get("net_pnl")
        pnl_str = _dollars(pnl) if pnl is not None else "pending"
        odds_str = _odds_str(b.get("odds", 0))

        lines.append(
            f"\n{r_emoji} <b>{b['id']}</b>  {book_emoji} {book_name}\n"
            f"  <b>{b.get('selection', '?')}</b> ({odds_str})\n"
            f"  {b.get('game', '?')}\n"
            f"  ${b.get('bet_amount', 0):.2f} → {pnl_str}"
        )

    return "\n".join(lines)


# ─── Pending Bets ────────────────────────────────────────────────────────────────

def format_pending(pending: list[dict]) -> str:
    if not pending:
        return "No pending bets. ✅"

    lines = [f"<b>⏳ PENDING ({len(pending)})</b>"]
    for b in pending:
        book_emoji = config.BOOK_EMOJI.get(b.get("book", ""), "📒")
        book_name = config.BOOKS.get(b.get("book", ""), "?")
        odds_str = _odds_str(b.get("odds", 0))
        lines.append(
            f"\n<code>{b['id']}</code>  {book_emoji} {book_name}\n"
            f"  <b>{b.get('selection', '?')}</b> ({odds_str})\n"
            f"  {b.get('game', '?')}\n"
            f"  ${b.get('bet_amount', 0):.2f}  •  Settle: <code>/settle {b['id']} W</code>"
        )
    return "\n".join(lines)


# ─── Quota ───────────────────────────────────────────────────────────────────────

def format_quota(quota_data: dict) -> str:
    remaining = quota_data.get("remaining", "?")
    used = quota_data.get("used", "?")
    date = quota_data.get("date", "?")
    calls = quota_data.get("calls", [])

    warning = ""
    if isinstance(remaining, int):
        if remaining < config.QUOTA_CRITICAL_THRESHOLD:
            warning = "\n⚠️ <b>Critical — only top 4 sports being checked</b>"
        elif remaining < config.QUOTA_LOW_THRESHOLD:
            warning = "\n⚠️ Low — throttling to top 8 sports"

    return (
        "<b>📡 API QUOTA</b>\n"
        "\n"
        f"Date: {date}\n"
        f"Remaining: <b>{remaining}</b> / 500\n"
        f"Used today: {used}  ({len(calls)} calls)\n"
        f"{warning}"
    )


# ─── Help ────────────────────────────────────────────────────────────────────────

def format_help() -> str:
    return (
        "<b>🎯 Sports Value Bot</b>\n"
        "\n"
        "Every day at 9 AM ET, I look at the slate and pick one bet for FanDuel and one for DraftKings. I explain why I like each one. You decide whether to place it.\n"
        "\n"
        "<b>Commands:</b>\n"
        "/lines — Get today's picks (or refresh)\n"
        "/bet fd1 or /bet fd2 — Log a FanDuel straight bet\n"
        "/bet dk1 or /bet dk2 — Log a DraftKings straight bet\n"
        "/bet fdp or /bet dkp — Log the parlay for that book\n"
        "/bet fd or /bet dk — Log both straight picks for that book\n"
        "/settle [ID] [W/L/P] — Settle a bet\n"
        "/pending — See unsettled bets\n"
        "\n"
        "/record — See your W/L record\n"
        "/history — Last 15 bets\n"
        "/bank — View both bankrolls\n"
        "/setbank fd [amount] — Set FanDuel balance\n"
        "/setbank dk [amount] — Set DraftKings balance\n"
        "/quota — Check API quota\n"
        "\n"
        "<b>Example flow:</b>\n"
        "1. Run /lines at 9 AM\n"
        "2. Place whichever picks you like on the apps\n"
        "3. Log with /bet fd1, /bet fd2, /bet dk1, /bet dk2\n"
        "4. Settle after games: /settle [ID] W or L"
    )
