"""
ai_picker.py — Claude picks two good bets per book from today's games.

No math. No devigging. Claude acts as a knowledgeable sports friend
who looks at the slate and says "here's what I'd bet today and why."
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import aiohttp

import config

logger = logging.getLogger(__name__)


@dataclass
class DailyPick:
    sport: str
    game_id: str
    home_team: str
    away_team: str
    commence_time: str
    book: str           # fanduel | draftkings
    selection: str      # display string e.g. "Chiefs -6.5" or "Celtics ML"
    market: str         # h2h | spreads | totals
    bet_type: str       # home | away | over | under | draw
    point: Optional[float]
    odds: int           # American odds
    reason: str         # Claude's conversational explanation
    confidence: int = 3 # 1–5 stars


@dataclass
class ParlayAssessment:
    confidence_pct: int  # Claude's 0–100 gut feel on hitting both legs
    note: str            # brief explanation
    odds: int = 0        # calculated American parlay odds (filled in Python)


SYSTEM_PROMPT = """You are a sharp, friendly sports betting companion. Your job is to look at today's available games and pick TWO good bets for FanDuel and TWO for DraftKings (4 picks total), then assess how you feel about parlaying each book's two picks together.

Your picks should be:
- Bets you actually feel good about — not just coin flips
- Reasonable odds (ideally between -175 and +175). No massive favorites, no crazy longshots.
- Spread across different games — try not to pick the same game twice for the same book
- Mix it up: different sports, different markets (moneyline, spread, total) when the slate allows

For each pick, give it a confidence score 1–5:
  5 = I love this, very high conviction
  4 = Strong play, I feel good about it
  3 = Solid, decent confidence
  2 = Moderate, I like it but it's not a lock
  1 = Risky but worth a shot

For each book's parlay, give an honest gut-feel confidence percentage (0–100%) on whether BOTH of that book's picks will hit together. Be realistic — parlays are harder to hit. Most should land between 30–65%. If you love both legs it can be higher; if one leg is shaky it should be lower. Keep the parlay note short (1-2 sentences).

Your reasoning should sound like a knowledgeable friend — direct, conversational, not a stats robot.

Respond ONLY with valid JSON — no markdown, no text outside the JSON."""

USER_PROMPT_TEMPLATE = """Here are today's available games. Pick TWO bets for FanDuel and TWO for DraftKings, with confidence scores and parlay assessments.

Today's date/time: {now}

Available games:
{games_text}

Respond with this exact JSON format:
{{
  "fanduel": {{
    "picks": [
      {{
        "game_id": "game_id from the list",
        "book": "fanduel",
        "market": "h2h|spreads|totals",
        "bet_type": "home|away|over|under|draw",
        "selection": "display string e.g. Celtics ML or Chiefs -6.5 or Over 228.5",
        "odds": -135,
        "confidence": 4,
        "reason": "2-4 sentences on why you like this bet"
      }},
      {{
        "game_id": "game_id from the list",
        "book": "fanduel",
        "market": "h2h|spreads|totals",
        "bet_type": "home|away|over|under|draw",
        "selection": "display string",
        "odds": -110,
        "confidence": 3,
        "reason": "2-4 sentences on why you like this bet"
      }}
    ],
    "parlay": {{
      "confidence_pct": 55,
      "note": "1-2 sentences on how these two legs fit together as a parlay"
    }}
  }},
  "draftkings": {{
    "picks": [
      {{
        "game_id": "game_id from the list",
        "book": "draftkings",
        "market": "h2h|spreads|totals",
        "bet_type": "home|away|over|under|draw",
        "selection": "display string",
        "odds": -120,
        "confidence": 5,
        "reason": "2-4 sentences on why you like this bet"
      }},
      {{
        "game_id": "game_id from the list",
        "book": "draftkings",
        "market": "h2h|spreads|totals",
        "bet_type": "home|away|over|under|draw",
        "selection": "display string",
        "odds": 110,
        "confidence": 4,
        "reason": "2-4 sentences on why you like this bet"
      }}
    ],
    "parlay": {{
      "confidence_pct": 62,
      "note": "1-2 sentences on how these two legs fit together as a parlay"
    }}
  }}
}}"""


def _format_games_for_claude(games: list[dict]) -> str:
    """
    Convert game list to readable text for the Claude prompt.
    Filters to reasonable odds range and formats cleanly.
    """
    lines = []
    for g in games:
        sport = g["sport"]
        home = g["home_team"]
        away = g["away_team"]
        game_id = g["game_id"]
        commence = g["commence_time"]

        # Format game time
        try:
            dt = datetime.fromisoformat(commence.replace("Z", "+00:00"))
            time_str = dt.strftime("%a %-I:%M%p ET")
        except Exception:
            time_str = commence[:16]

        lines.append(f"\n[{sport}] {away} @ {home} — {time_str} (id: {game_id})")

        books = g.get("books", {})
        # Show all available lines from both books
        for book_key in ["fanduel", "draftkings"]:
            book_data = books.get(book_key)
            if not book_data:
                continue
            book_name = config.BOOKS[book_key]
            book_lines = []

            # h2h
            h2h = book_data.get("h2h", {})
            if h2h:
                home_odds = h2h.get("home", {}).get("odds")
                away_odds = h2h.get("away", {}).get("odds")
                draw_odds = h2h.get("draw", {}).get("odds")
                if home_odds and away_odds:
                    # Filter extreme odds
                    if config.MIN_ODDS_SHOW <= home_odds <= config.MAX_ODDS_SHOW:
                        home_str = f"+{home_odds}" if home_odds > 0 else str(home_odds)
                        away_str = f"+{away_odds}" if away_odds > 0 else str(away_odds)
                        ml_str = f"ML: {away} {away_str} / {home} {home_str}"
                        if draw_odds:
                            draw_str = f"+{draw_odds}" if draw_odds > 0 else str(draw_odds)
                            ml_str += f" / Draw {draw_str}"
                        book_lines.append(ml_str)

            # spreads
            spreads = book_data.get("spreads", {})
            if spreads:
                home_s = spreads.get("home", {})
                away_s = spreads.get("away", {})
                if home_s and away_s:
                    hp = home_s.get("point", "")
                    ho = home_s.get("odds", "")
                    ap = away_s.get("point", "")
                    ao = away_s.get("odds", "")
                    if isinstance(hp, (int, float)) and isinstance(ho, int):
                        if config.MIN_ODDS_SHOW <= ho <= config.MAX_ODDS_SHOW:
                            sign_h = "+" if hp > 0 else ""
                            sign_a = "+" if isinstance(ap, (int, float)) and ap > 0 else ""
                            ho_str = f"+{ho}" if ho > 0 else str(ho)
                            ao_str = f"+{ao}" if isinstance(ao, int) and ao > 0 else str(ao)
                            book_lines.append(
                                f"Spread: {home} {sign_h}{hp} ({ho_str}) / {away} {sign_a}{ap} ({ao_str})"
                            )

            # totals
            totals = book_data.get("totals", {})
            if totals:
                over = totals.get("over", {})
                under = totals.get("under", {})
                if over and under:
                    op = over.get("point", "")
                    oo = over.get("odds", "")
                    uo = under.get("odds", "")
                    if isinstance(op, (int, float)) and isinstance(oo, int):
                        if config.MIN_ODDS_SHOW <= oo <= config.MAX_ODDS_SHOW:
                            oo_str = f"+{oo}" if oo > 0 else str(oo)
                            uo_str = f"+{uo}" if isinstance(uo, int) and uo > 0 else str(uo)
                            book_lines.append(f"Total: O/U {op} (Over {oo_str} / Under {uo_str})")

            if book_lines:
                lines.append(f"  {book_name}: {' | '.join(book_lines)}")

    return "\n".join(lines) if lines else "No games available."


def _parlay_american_odds(odds1: int, odds2: int) -> int:
    """Calculate combined American parlay odds from two individual odds."""
    def to_decimal(o: int) -> float:
        return 1 + o / 100 if o > 0 else 1 + 100 / abs(o)

    combined = to_decimal(odds1) * to_decimal(odds2)
    if combined >= 2.0:
        return round((combined - 1) * 100)
    else:
        return round(-100 / (combined - 1))


def _extract_pick_metadata(game: dict, pick_data: dict) -> Optional[DailyPick]:
    """Resolve a Claude pick against the actual game data."""
    market = pick_data.get("market", "h2h")
    bet_type = pick_data.get("bet_type", "home")
    book = pick_data.get("book", "")
    selection = pick_data.get("selection", "")
    reason = pick_data.get("reason", "")
    claude_odds = pick_data.get("odds")
    confidence = max(1, min(5, int(pick_data.get("confidence", 3))))

    # Use real odds from game data when available
    book_data = game.get("books", {}).get(book, {})
    market_data = book_data.get(market, {})
    side_data = market_data.get(bet_type, {})
    real_odds = side_data.get("odds", claude_odds)
    point = side_data.get("point")

    if real_odds is None:
        real_odds = claude_odds or 0

    return DailyPick(
        sport=game["sport"],
        game_id=game["game_id"],
        home_team=game["home_team"],
        away_team=game["away_team"],
        commence_time=game["commence_time"],
        book=book,
        selection=selection,
        market=market,
        bet_type=bet_type,
        point=float(point) if isinstance(point, (int, float)) else None,
        odds=int(real_odds),
        reason=reason,
        confidence=confidence,
    )


def _resolve_pick(pick_data: dict, game_map: dict, games: list[dict]) -> Optional[DailyPick]:
    """Match a single Claude pick dict to a real game and extract metadata."""
    game_id = pick_data.get("game_id", "")
    game = game_map.get(game_id)

    if not game:
        selection = pick_data.get("selection", "").lower()
        for g in games:
            if g["home_team"].lower() in selection or g["away_team"].lower() in selection:
                game = g
                pick_data["game_id"] = g["game_id"]
                break

    if not game:
        logger.warning(f"Could not match pick to a game: {pick_data.get('selection', '?')}")
        return None

    return _extract_pick_metadata(game, pick_data)


async def pick_daily_bets(
    games: list[dict],
) -> dict[str, dict]:
    """
    Call Claude to pick two bets per book from today's games, with confidence
    scores and parlay assessments.

    Returns:
    {
        "fanduel":    {"picks": [DailyPick, DailyPick], "parlay": ParlayAssessment},
        "draftkings": {"picks": [DailyPick, DailyPick], "parlay": ParlayAssessment},
    }
    """
    def _empty():
        return {
            "fanduel":    {"picks": [None, None], "parlay": None},
            "draftkings": {"picks": [None, None], "parlay": None},
        }

    if not games:
        logger.warning("No games to pick from")
        return _empty()

    if not config.OPENROUTER_API_KEY:
        logger.error("OPENROUTER_API_KEY not set")
        return _empty()

    games_text = _format_games_for_claude(games)
    now_str = datetime.now(timezone.utc).strftime("%A, %B %-d, %Y — %-I:%M %p ET")
    user_content = USER_PROMPT_TEMPLATE.format(now=now_str, games_text=games_text)

    payload = {
        "model": config.OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": user_content},
        ],
        "temperature": 0.3,
        "max_tokens": 1800,
    }
    headers = {
        "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/sports-value-bot",
        "X-Title": "Sports Value Bot",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                config.OPENROUTER_BASE_URL,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=config.AI_TIMEOUT_SECONDS),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()

        content = data["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            lines_list = content.split("\n")
            end = len(lines_list) - 1 if lines_list[-1].strip() == "```" else len(lines_list)
            content = "\n".join(lines_list[1:end])

        result = json.loads(content)

    except json.JSONDecodeError as e:
        logger.error(f"AI response parse error: {e}")
        return _empty()
    except Exception as e:
        logger.error(f"AI pick call failed: {e}")
        return _empty()

    game_map = {g["game_id"]: g for g in games}
    output: dict[str, dict] = {}

    for book_key in ("fanduel", "draftkings"):
        book_data = result.get(book_key, {})

        # Handle both old list format and new nested format (graceful compat)
        if isinstance(book_data, list):
            raw_picks = book_data
            raw_parlay = {}
        else:
            raw_picks = book_data.get("picks", [])
            raw_parlay = book_data.get("parlay", {})

        # Tolerate a single dict instead of a list
        if isinstance(raw_picks, dict):
            raw_picks = [raw_picks]
        while len(raw_picks) < 2:
            raw_picks.append(None)
        raw_picks = raw_picks[:2]

        resolved_picks = [
            _resolve_pick(p, game_map, games) if p else None
            for p in raw_picks
        ]

        # Build parlay assessment
        parlay: Optional[ParlayAssessment] = None
        p1, p2 = resolved_picks[0], resolved_picks[1]
        if p1 and p2 and raw_parlay:
            conf_pct = max(0, min(100, int(raw_parlay.get("confidence_pct", 50))))
            note = raw_parlay.get("note", "")
            parlay_odds = _parlay_american_odds(p1.odds, p2.odds)
            parlay = ParlayAssessment(
                confidence_pct=conf_pct,
                note=note,
                odds=parlay_odds,
            )
        elif p1 and p2:
            # Picks resolved but no parlay block — build a minimal one
            parlay = ParlayAssessment(
                confidence_pct=50,
                note="No parlay assessment available.",
                odds=_parlay_american_odds(p1.odds, p2.odds),
            )

        output[book_key] = {"picks": resolved_picks, "parlay": parlay}

    return output
