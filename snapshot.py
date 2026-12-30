"""Fetch a read-only Yahoo Fantasy NBA league snapshot into snapshot.json."""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Literal

import requests
from dotenv import load_dotenv
from yfpy.query import YahooFantasySportsQuery

from models import LeagueSnapshot, Player, TeamRoster

ROOT = Path(__file__).resolve().parent
OUTPUT_PATH = ROOT / "snapshot.json"
YAHOO_AUTH_URL = "https://api.login.yahoo.com/oauth2/request_auth"
YAHOO_TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
REDIRECT_URI = os.getenv("YAHOO_REDIRECT_URI", "https://localhost:8080")


def _text(value: object, default: str = "") -> str:
    """Decode yfpy byte-strings or None safely into plain str."""
    if value is None:
        return default
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _detect_scoring_type(raw_scoring_type: object) -> Literal["9-cat", "points"]:
    """Map Yahoo's scoring_type string to ScoutOps's two supported modes."""
    label = _text(raw_scoring_type).lower()
    return "points" if "point" in label else "9-cat"


def _to_player(raw: object) -> Player:
    """Convert a yfpy Player object into our validated Pydantic Player."""
    name_obj = getattr(raw, "name", None)
    full_name = _text(getattr(name_obj, "full", None) or name_obj)

    positions: list[str] = []
    for pos in getattr(raw, "eligible_positions", None) or []:
        label = _text(pos)
        if label:
            positions.append(label)

    raw_status = getattr(raw, "status", None)
    status = _text(raw_status) or None

    raw_owned = getattr(raw, "percent_owned", None)
    percent_owned = None
    if raw_owned is not None:
        value = getattr(raw_owned, "value", raw_owned)
        try:
            percent_owned = float(value)
        except (TypeError, ValueError):
            percent_owned = None

    return Player(
        player_key=_text(getattr(raw, "player_key", "")),
        name=full_name,
        team=_text(getattr(raw, "editorial_team_abbr", "")).upper(),
        positions=positions,
        status=status,
        percent_owned=percent_owned,
    )


def _bootstrap_oauth_token(consumer_key: str, consumer_secret: str) -> str:
    """One-time OAuth2 code exchange using https://localhost:8080 (Yahoo rejects 'oob')."""
    redirect_uri = os.getenv("YAHOO_REDIRECT_URI", REDIRECT_URI)
    params = urllib.parse.urlencode(
        {
            "client_id": consumer_key,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "fspt-r",
        }
    )
    auth_url = f"{YAHOO_AUTH_URL}?{params}"
    print("\nOpening Yahoo login in your browser...")
    print(f"If it doesn't open, visit:\n{auth_url}\n")
    webbrowser.open(auth_url)

    pasted = input(
        f"After approving, your browser will redirect to {redirect_uri}/?code=...\n"
        "Paste the FULL URL from your browser's address bar here: "
    ).strip()

    parsed = urllib.parse.urlparse(pasted)
    qs = urllib.parse.parse_qs(parsed.query)
    if "code" not in qs and ("error" in parsed.path or "msgId" in qs):
        raise SystemExit(
            f"Yahoo returned an OAuth error instead of a code: {pasted}\n"
            "Try opening the printed URL in an Incognito window signed into the same Yahoo account."
        )
    code = qs.get("code", [pasted])[0]

    basic = base64.b64encode(f"{consumer_key}:{consumer_secret}".encode()).decode()
    resp = requests.post(
        YAHOO_TOKEN_URL,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    resp.raise_for_status()
    token = resp.json()
    token["consumer_key"] = consumer_key
    token["consumer_secret"] = consumer_secret
    token["token_time"] = time.time()
    token["guid"] = token.get("xoauth_yahoo_guid", "")
    return json.dumps(token)


def build_query() -> YahooFantasySportsQuery:
    """Authenticate with Yahoo OAuth (read-only) using values from .env."""
    load_dotenv(ROOT / ".env")
    league_id = os.getenv("YAHOO_LEAGUE_ID")
    consumer_key = os.getenv("YAHOO_CONSUMER_KEY")
    consumer_secret = os.getenv("YAHOO_CONSUMER_SECRET")

    missing = [
        name
        for name, val in [
            ("YAHOO_LEAGUE_ID", league_id),
            ("YAHOO_CONSUMER_KEY", consumer_key),
            ("YAHOO_CONSUMER_SECRET", consumer_secret),
        ]
        if not val
    ]
    if missing:
        raise SystemExit(f"Missing required .env variables: {', '.join(missing)}")

    # Reuse saved tokens automatically; only prompt in the browser on first run.
    token_json = None
    if not (os.getenv("YAHOO_ACCESS_TOKEN") and os.getenv("YAHOO_REFRESH_TOKEN")):
        token_json = _bootstrap_oauth_token(consumer_key, consumer_secret)

    return YahooFantasySportsQuery(
        league_id=league_id,
        game_code="nba",
        yahoo_consumer_key=consumer_key,
        yahoo_consumer_secret=consumer_secret,
        yahoo_access_token_json=token_json,
        env_file_location=ROOT,
        save_token_data_to_env_file=True,
        browser_callback=False,
    )


def fetch_snapshot(query: YahooFantasySportsQuery, max_free_agents: int = 25) -> LeagueSnapshot:
    """Fetch league metadata, teams/rosters, and unrostered players."""
    meta = query.get_league_metadata()
    settings = query.get_league_settings()

    scoring_type = _detect_scoring_type(getattr(meta, "scoring_type", ""))
    scoring_categories: list[str] = []
    stat_cats = getattr(settings, "stat_categories", None)
    for stat in getattr(stat_cats, "stats", None) or []:
        display = _text(getattr(stat, "display_name", "") or getattr(stat, "name", ""))
        if display:
            scoring_categories.append(display)

    current_week = int(getattr(meta, "current_week", 1) or 1)
    teams: list[TeamRoster] = []
    rostered_keys: set[str] = set()

    for raw_team in query.get_league_teams() or []:
        team_id = int(getattr(raw_team, "team_id"))
        roster = query.get_team_roster_by_week(team_id=team_id, chosen_week=current_week)
        players = [_to_player(p) for p in getattr(roster, "players", None) or []]
        rostered_keys.update(p.player_key for p in players)

        teams.append(
            TeamRoster(
                team_key=_text(getattr(raw_team, "team_key", "")),
                team_name=_text(getattr(raw_team, "name", "")),
                is_user_team=bool(getattr(raw_team, "is_owned_by_current_login", 0)),
                players=players,
            )
        )

    # Pull a small pool of league players and keep those not on any roster.
    # Note: scans first 100 players; swap to an ownership-filtered endpoint if needed.
    free_agents: list[Player] = []
    for raw_player in query.get_league_players(player_count_limit=100, player_count_start=0) or []:
        player = _to_player(raw_player)
        if player.player_key and player.player_key not in rostered_keys:
            free_agents.append(player)
            if len(free_agents) >= max_free_agents:
                break

    return LeagueSnapshot(
        league_id=_text(getattr(meta, "league_id", "")),
        name=_text(getattr(meta, "name", "")),
        scoring_type=scoring_type,
        scoring_categories=scoring_categories,
        teams=teams,
        free_agents=free_agents,
    )


def main() -> None:
    query = build_query()
    snapshot = fetch_snapshot(query)
    OUTPUT_PATH.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")
    print(
        f"Saved {OUTPUT_PATH.name}: {snapshot.name} ({snapshot.scoring_type}), "
        f"{len(snapshot.teams)} teams, {len(snapshot.free_agents)} free agents."
    )


if __name__ == "__main__":
    main()
