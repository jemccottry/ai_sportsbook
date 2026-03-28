"""
bankroll.py — Simple split bankrolls and unified bet history.
FanDuel and DraftKings each have their own balance.
All bets tracked together with W/L/P outcomes.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

import config


# ─── Helpers ─────────────────────────────────────────────────────────────────────

def _load_json(path: str, default) -> any:
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, default=str)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _bankroll_file(book: str) -> str:
    if book == "fanduel":
        return config.BANKROLL_FD_FILE
    elif book == "draftkings":
        return config.BANKROLL_DK_FILE
    raise ValueError(f"Unknown book: {book}")


def _default_bankroll(book: str) -> dict:
    return {
        "book": book,
        "balance": config.DEFAULT_BANKROLL,
        "updated_at": _now_iso(),
    }


# ─── Bankroll ────────────────────────────────────────────────────────────────────

def get_bankroll(book: str) -> dict:
    path = _bankroll_file(book)
    data = _load_json(path, None)
    if data is None:
        data = _default_bankroll(book)
        _save_json(path, data)
    return data


def get_all_bankrolls() -> dict:
    fd = get_bankroll("fanduel")
    dk = get_bankroll("draftkings")
    total_bal = fd["balance"] + dk["balance"]

    # P&L comes from settled bet history, not balance tracking
    history = _load_json(config.BET_HISTORY_FILE, [])
    settled = [b for b in history if b.get("settled") and b.get("net_pnl") is not None]
    fd_pnl = round(sum(b["net_pnl"] for b in settled if b.get("book") == "fanduel"), 2)
    dk_pnl = round(sum(b["net_pnl"] for b in settled if b.get("book") == "draftkings"), 2)

    fd["pnl"] = fd_pnl
    dk["pnl"] = dk_pnl
    return {
        "fanduel": fd,
        "draftkings": dk,
        "combined": {
            "balance": total_bal,
            "pnl": round(fd_pnl + dk_pnl, 2),
        },
    }


def set_bankroll(book: str, amount: float) -> dict:
    path = _bankroll_file(book)
    data = _load_json(path, _default_bankroll(book))
    data["balance"] = round(amount, 2)
    data.pop("initial", None)  # clean up legacy field if present
    data["updated_at"] = _now_iso()
    _save_json(path, data)
    return data


def adjust_bankroll(book: str, delta: float) -> dict:
    path = _bankroll_file(book)
    data = _load_json(path, _default_bankroll(book))
    data["balance"] = round(data["balance"] + delta, 2)
    data["updated_at"] = _now_iso()
    _save_json(path, data)
    return data


def default_bet_size(book: str, pct: Optional[float] = None) -> float:
    """Compute default bet size as % of this book's bankroll."""
    br = get_bankroll(book)
    bet_pct = pct if pct is not None else config.DEFAULT_BET_PCT
    bet = br["balance"] * (bet_pct / 100.0)
    bet = max(bet, config.MIN_BET_AMOUNT)
    return round(bet, 2)


# ─── Bet History ─────────────────────────────────────────────────────────────────

def _load_history() -> list[dict]:
    return _load_json(config.BET_HISTORY_FILE, [])


def _save_history(history: list[dict]) -> None:
    _save_json(config.BET_HISTORY_FILE, history)


def record_bet(pick, bet_amount: float) -> dict:
    """
    Record a bet from a DailyPick.
    Does NOT deduct from bankroll here — that happens at settlement.
    """
    bet_id = str(uuid.uuid4())[:8].upper()
    game = f"{pick.away_team} @ {pick.home_team}"
    record = {
        "id": bet_id,
        "date": _now_iso(),
        "sport": pick.sport,
        "game": game,
        "game_time": pick.commence_time,
        "market": pick.market,
        "selection": pick.selection,
        "point": pick.point,
        "book": pick.book,
        "odds": pick.odds,
        "reason": pick.reason,
        "bet_amount": round(bet_amount, 2),
        "result": None,
        "payout": None,
        "net_pnl": None,
        "settled": False,
        "settled_at": None,
    }
    history = _load_history()
    history.append(record)
    _save_history(history)
    return record


def settle_bet(bet_id: str, result: str) -> dict:
    """
    Settle a bet W/L/P. Auto-adjusts the correct book's bankroll.
    Win: bankroll += profit
    Loss: bankroll -= bet_amount
    Push: no change
    """
    result = result.upper()
    if result not in ("W", "L", "P"):
        raise ValueError(f"Result must be W, L, or P — got '{result}'")

    history = _load_history()
    bet = next((b for b in history if b["id"] == bet_id), None)
    if not bet:
        raise ValueError(f"Bet {bet_id} not found")
    if bet["settled"]:
        raise ValueError(f"Bet {bet_id} is already settled")

    amount = bet["bet_amount"]
    odds = bet["odds"]
    book = bet["book"]

    if result == "W":
        profit = amount * (odds / 100.0) if odds > 0 else amount * (100.0 / abs(odds))
        payout = round(amount + profit, 2)
        net_pnl = round(profit, 2)
        adjust_bankroll(book, net_pnl)
    elif result == "L":
        payout = 0.0
        net_pnl = round(-amount, 2)
        adjust_bankroll(book, net_pnl)
    else:  # Push
        payout = amount
        net_pnl = 0.0

    bet.update({
        "result": result,
        "payout": payout,
        "net_pnl": net_pnl,
        "settled": True,
        "settled_at": _now_iso(),
    })
    _save_history(history)
    return bet


def get_bet_history() -> list[dict]:
    return _load_history()


def get_pending_bets() -> list[dict]:
    return [b for b in _load_history() if not b["settled"]]


def get_record() -> dict:
    """Unified W/L record with per-book breakdown."""
    history = _load_history()
    settled = [b for b in history if b["settled"] and b["result"] in ("W", "L", "P")]

    def _stats(bets: list[dict]) -> dict:
        wins = sum(1 for b in bets if b["result"] == "W")
        losses = sum(1 for b in bets if b["result"] == "L")
        pushes = sum(1 for b in bets if b["result"] == "P")
        decided = wins + losses
        win_rate = round(wins / decided * 100, 1) if decided > 0 else 0.0
        total_wagered = sum(b["bet_amount"] for b in bets)
        total_pnl = sum(b["net_pnl"] for b in bets if b["net_pnl"] is not None)
        roi = round(total_pnl / total_wagered * 100, 1) if total_wagered > 0 else 0.0
        return {
            "wins": wins,
            "losses": losses,
            "pushes": pushes,
            "total": len(bets),
            "win_rate": win_rate,
            "total_pnl": round(total_pnl, 2),
            "roi_pct": roi,
        }

    overall = _stats(settled)

    per_book = {
        bk: _stats([b for b in settled if b["book"] == bk])
        for bk in ("fanduel", "draftkings")
    }

    per_sport = {
        sp: _stats([b for b in settled if b["sport"] == sp])
        for sp in sorted(set(b["sport"] for b in settled))
    }

    # Current streak
    streak = "—"
    if settled:
        last_result = settled[-1]["result"]
        count = 0
        for b in reversed(settled):
            if b["result"] == last_result:
                count += 1
            else:
                break
        streak = f"{count}{last_result}"

    return {
        "overall": overall,
        "per_book": per_book,
        "per_sport": per_sport,
        "streak": streak,
        "pending_count": len([b for b in history if not b["settled"]]),
        "total_bets": len(history),
    }
