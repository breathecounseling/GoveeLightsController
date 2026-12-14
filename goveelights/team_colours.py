"""Team colours for the Create screen's "Teams" palettes: the Game day teams first (their
colours as the score tracker last saw them, else the table below), then every NFL team.
Picking one sets a layer's own colours; nothing here is a stored palette, and the scene
format doesn't change."""
from __future__ import annotations

import re

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# ESPN abbreviation -> (name, colours). Team colours as published; the Create screen
# brightens dark ones (navy, deep green) so they read as colour on LED bulbs.
NFL = {
    "ARI": ("Cardinals", ["#97233f", "#ffffff"]), "ATL": ("Falcons", ["#a71930", "#a5acaf"]),
    "BAL": ("Ravens", ["#241773", "#9e7c0c"]), "BUF": ("Bills", ["#00338d", "#c60c30"]),
    "CAR": ("Panthers", ["#0085ca", "#bfc0bf"]), "CHI": ("Bears", ["#0b162a", "#c83803"]),
    "CIN": ("Bengals", ["#fb4f14", "#ffffff"]), "CLE": ("Browns", ["#ff3c00", "#311d00"]),
    "DAL": ("Cowboys", ["#003594", "#869397"]), "DEN": ("Broncos", ["#fb4f14", "#002244"]),
    "DET": ("Lions", ["#0076b6", "#b0b7bc"]), "GB": ("Packers", ["#203731", "#ffb612"]),
    "HOU": ("Texans", ["#03202f", "#a71930"]), "IND": ("Colts", ["#002c5f", "#ffffff"]),
    "JAX": ("Jaguars", ["#006778", "#d7a22a"]), "KC": ("Chiefs", ["#e31837", "#ffb81c"]),
    "LV": ("Raiders", ["#a5acaf", "#ffffff"]), "LAC": ("Chargers", ["#0080c6", "#ffc20e"]),
    "LAR": ("Rams", ["#003594", "#ffa300"]), "MIA": ("Dolphins", ["#008e97", "#fc4c02"]),
    "MIN": ("Vikings", ["#4f2683", "#ffc62f"]), "NE": ("Patriots", ["#002244", "#c60c30"]),
    "NO": ("Saints", ["#d3bc8d", "#ffffff"]), "NYG": ("Giants", ["#0b2265", "#a71930"]),
    "NYJ": ("Jets", ["#125740", "#ffffff"]), "PHI": ("Eagles", ["#004c54", "#a5acaf"]),
    "PIT": ("Steelers", ["#ffb612", "#ffffff"]), "SF": ("49ers", ["#aa0000", "#b3995d"]),
    "SEA": ("Seahawks", ["#002244", "#69be28"]), "TB": ("Buccaneers", ["#d50a0a", "#ff7900"]),
    "TEN": ("Titans", ["#0c2340", "#4b92db"]), "WSH": ("Commanders", ["#5a1414", "#ffb612"]),
}


LEAGUE_WORDS = {"nfl": "NFL", "nba": "NBA", "nhl": "NHL", "mlb": "MLB", "wnba": "WNBA", "mls": "MLS",
                "college-football": "college football", "mens-college-basketball": "college basketball",
                "womens-college-basketball": "college basketball"}


def team_palettes(game: dict | None, seen: dict | None = None) -> list[dict]:
    """[{"name", "colors", "mine"}]: the Game day teams (config "game" -> "teams") first,
    with the colours the tracker last saw (`seen`: "league:team" -> game info), then the
    other NFL teams by name."""
    out, have = [], set()
    for t in (game or {}).get("teams") or []:
        if not isinstance(t, dict):
            continue
        league, team = str(t.get("league") or ""), str(t.get("team") or "").upper()
        if not team:
            continue
        cols = ((seen or {}).get(f"{league}:{team}") or {}).get("colors") or []
        cols = [c.lower() for c in cols if isinstance(c, str) and _HEX.match(c)][:2]
        # "DEN (NBA)": the abbreviation alone is only clear for the NFL teams named below
        name = f"{team} ({LEAGUE_WORDS.get(league, league.upper())})" if league else team
        if league == "nfl" and team in NFL:
            name = NFL[team][0]
            cols = cols if len(cols) == 2 else NFL[team][1]
            have.add(team)
        if len(cols) == 2 and name not in {o["name"] for o in out}:
            out.append({"name": name, "colors": cols, "mine": True})
    for ab, (name, cols) in sorted(NFL.items(), key=lambda kv: kv[1][0]):
        if ab not in have:
            out.append({"name": name, "colors": list(cols), "mine": False})
    return out
