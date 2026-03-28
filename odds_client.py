"""
odds_client.py — Fetch today's games from The Odds API.
Returns clean, structured game data ready for the AI picker to evaluate.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Optional

import aiohttp

import config

logger = logging.getLogger(__name__)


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
        json.dump(data, f, indent=2)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_fresh(fetched_at: str, ttl_hours: int = config.CACHE_TTL_HOURS) -> bool:
    try:
        dt = datetime.fromisoformat(fetched_at)
        return (datetime.now(timezone.utc) - dt) < timedelta(hours=ttl_hours)
    except Exception:
        return False


# ─── Quota Tracker ───────────────────────────────────────────────────────────────

class QuotaTracker:
    def __init__(self):
        today = datetime.now().strftime("%Y-%m-%d")
        data = _load_json(config.QUOTA_FILE, {})
        if data.get("date") != today:
            self._data = {"date": today, "used": 0, "remaining": 500, "calls": []}
        else:
            self._data = data

    def record_call(self, sport_key: str, remaining: int, used: int) -> None:
        self._data["remaining"] = remaining
        self._data["used"] = used
        self._data["calls"].append({"sport_key": sport_key, "remaining": remaining, "at": _now_iso()})
        _save_json(config.QUOTA_FILE, self._data)

    @property
    def remaining(self) -> int:
        return self._data.get("remaining", 500)

    @property
    def used(self) -> int:
        return self._data.get("used", 0)

    def get_data(self) -> dict:
        return dict(self._data)


# ─── Game Data Structure ──────────────────────────────────────────────────────────

def _format_odds(odds: Optional[int]) -> str:
    if odds is None:
        return "n/a"
    return f"+{odds}" if odds > 0 else str(odds)


def _is_reasonable_odds(odds: int) -> bool:
    """Filter out extreme lines we don't want to bet."""
    return config.MIN_ODDS_SHOW <= odds <= config.MAX_ODDS_SHOW


def parse_game(sport_name: str, game: dict) -> Optional[dict]:
    """
    Parse a raw API game response into a clean dict with lines from FD and DK.
    Returns None if not enough data to make a pick.
    """
    home = game.get("home_team", "")
    away = game.get("away_team", "")
    if not home or not away:
        return None

    commence_time = game.get("commence_time", "")
    game_id = game.get("id", "")

    # Collect lines from each book
    books_data = {}
    for bk in game.get("bookmakers", []):
        key = bk["key"]
        if key not in config.TARGET_BOOKMAKERS:
            continue

        markets = {}
        for market in bk.get("markets", []):
            mtype = market["key"]
            if mtype not in config.MARKET_TYPES:
                continue

            outcomes = {}
            for outcome in market.get("outcomes", []):
                name = outcome["name"]
                price = outcome.get("price")
                point = outcome.get("point")

                if not isinstance(price, int):
                    continue

                if mtype == "h2h":
                    side = "home" if name == home else ("away" if name == away else "draw")
                elif mtype == "spreads":
                    side = "home" if name == home else "away"
                elif mtype == "totals":
                    side = "over" if name.lower() == "over" else "under"
                else:
                    continue

                entry = {"odds": price}
                if point is not None:
                    entry["point"] = point
                outcomes[side] = entry

            if outcomes:
                markets[mtype] = outcomes

        if markets:
            books_data[key] = markets

    if not books_data:
        return None

    return {
        "sport": sport_name,
        "game_id": game_id,
        "home_team": home,
        "away_team": away,
        "commence_time": commence_time,
        "books": books_data,
    }


# ─── Main Client ─────────────────────────────────────────────────────────────────

class OddsClient:
    def __init__(self):
        self.quota = QuotaTracker()
        self._cache: dict = _load_json(config.ODDS_CACHE_FILE, {})

    def _save_cache(self) -> None:
        _save_json(config.ODDS_CACHE_FILE, self._cache)

    async def _get_active_sports(self, session: aiohttp.ClientSession) -> list[str]:
        """Free call — returns currently in-season sport keys."""
        url = f"{config.ODDS_API_BASE_URL}/{config.ODDS_API_VERSION}/sports"
        try:
            async with session.get(
                url,
                params={"apiKey": config.ODDS_API_KEY, "all": "false"},
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()
                return [s["key"] for s in data if s.get("active", False)]
        except Exception as e:
            logger.error(f"Active sports fetch failed: {e}")
            return []

    async def _get_sport_odds(self, session: aiohttp.ClientSession, sport_key: str) -> Optional[list]:
        """Fetch odds for one sport (costs 1 API request)."""
        url = f"{config.ODDS_API_BASE_URL}/{config.ODDS_API_VERSION}/sports/{sport_key}/odds"
        params = {
            "apiKey": config.ODDS_API_KEY,
            "regions": "us",
            "markets": ",".join(config.MARKET_TYPES),
            "bookmakers": ",".join(config.TARGET_BOOKMAKERS),
            "oddsFormat": "american",
        }
        try:
            async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                resp.raise_for_status()
                remaining = int(resp.headers.get("x-requests-remaining", self.quota.remaining))
                used = int(resp.headers.get("x-requests-used", self.quota.used + 1))
                self.quota.record_call(sport_key, remaining, used)
                logger.info(f"Fetched {sport_key} — quota remaining: {remaining}")
                return await resp.json()
        except Exception as e:
            logger.error(f"Odds fetch failed for {sport_key}: {e}")
            return None

    async def fetch_todays_games(self, cached_only: bool = False) -> list[dict]:
        """
        Fetch all games from active sports, return parsed game list.

        Returns a flat list of game dicts (each has sport, teams, time, book lines).
        Games are filtered to reasonable odds and sorted by sport priority.
        """
        import asyncio

        all_games: list[dict] = []

        if cached_only:
            # Use whatever is in cache
            for sport_name, sport_key in config.SPORT_KEYS.items():
                cached = self._cache.get(sport_key)
                if cached:
                    for raw_game in cached.get("data", []):
                        parsed = parse_game(sport_name, raw_game)
                        if parsed:
                            all_games.append(parsed)
            return all_games

        async with aiohttp.ClientSession() as session:
            # Free call: what's in season?
            active_keys = set(await self._get_active_sports(session))
            if not active_keys:
                logger.warning("No active sports returned — falling back to cache")
                active_keys = set(self._cache.keys())

            remaining_quota = self.quota.remaining

            # Build ordered list of sports to fetch
            # Priority sports first, then the rest
            ordered = []
            for name in config.PRIORITY_SPORTS:
                key = config.SPORT_KEYS.get(name)
                if key and key in active_keys:
                    ordered.append((name, key))
            for name, key in config.SPORT_KEYS.items():
                if name not in config.PRIORITY_SPORTS and key in active_keys:
                    ordered.append((name, key))

            # Throttle if quota is low
            if remaining_quota < config.QUOTA_CRITICAL_THRESHOLD:
                ordered = ordered[:4]
                logger.warning(f"Quota critical ({remaining_quota}) — only fetching top 4 sports")
            elif remaining_quota < config.QUOTA_LOW_THRESHOLD:
                ordered = ordered[:8]
                logger.warning(f"Quota low ({remaining_quota}) — only fetching top 8 sports")

            # Fetch, using cache for fresh entries
            to_fetch = []
            for name, key in ordered:
                cached = self._cache.get(key)
                if cached and _is_fresh(cached.get("fetched_at", "")):
                    for raw_game in cached["data"]:
                        parsed = parse_game(name, raw_game)
                        if parsed:
                            all_games.append(parsed)
                else:
                    to_fetch.append((name, key))

            # Fetch in batches of 5
            for i in range(0, len(to_fetch), 5):
                batch = to_fetch[i:i + 5]
                for name, key in batch:
                    data = await self._get_sport_odds(session, key)
                    if data is not None:
                        self._cache[key] = {"data": data, "fetched_at": _now_iso()}
                        for raw_game in data:
                            parsed = parse_game(name, raw_game)
                            if parsed:
                                all_games.append(parsed)
                if i + 5 < len(to_fetch):
                    await asyncio.sleep(0.5)

            self._save_cache()

        logger.info(f"Total games available: {len(all_games)}")
        return all_games
