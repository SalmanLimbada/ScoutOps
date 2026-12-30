from typing import Literal
from pydantic import BaseModel, Field


class Player(BaseModel):
    player_key: str
    name: str
    team: str
    positions: list[str]
    status: str | None = None
    percent_owned: float | None = None
    stats: dict[str, float] = Field(default_factory=dict)


class TeamRoster(BaseModel):
    team_key: str
    team_name: str
    is_user_team: bool = False
    players: list[Player] = Field(default_factory=list)


class LeagueSnapshot(BaseModel):
    league_id: str
    name: str
    scoring_type: Literal["9-cat", "points"]
    scoring_categories: list[str] = Field(default_factory=list)
    teams: list[TeamRoster] = Field(default_factory=list)
    free_agents: list[Player] = Field(default_factory=list)