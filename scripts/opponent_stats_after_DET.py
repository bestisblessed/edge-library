#!/usr/bin/env python3
"""Analyze how Detroit Lions opponents perform in their next game.

The script reads the NFL game-level CSV, prints the analysis directly to the
terminal, and displays its charts in a Matplotlib window without writing
output files.

By convention in this dataset, ``spread_line`` is positive when the home team
is favored and negative when the away team is favored. Therefore:

    home ATS margin = (home score - away score) - spread_line

Examples:
    python scripts/opponent_stats_after_DET.py
    python scripts/opponent_stats_after_DET.py --seasons 2022 2023 2024 2025 2026
    python scripts/opponent_stats_after_DET.py --data /path/to/games.csv
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

import matplotlib.pyplot as plt


TEAM = "DET"
NON_GAME_TYPES = {"PRE"}
EPSILON = 1e-9


@dataclass(frozen=True)
class Game:
    game_id: str
    season: int
    week: int
    game_type: str
    played_on: date
    away_team: str
    away_score: float
    home_team: str
    home_score: float
    spread_line: float

    def contains(self, team: str) -> bool:
        return team in (self.away_team, self.home_team)

    def opponent_of(self, team: str) -> str:
        if team == self.home_team:
            return self.away_team
        if team == self.away_team:
            return self.home_team
        raise ValueError(f"{team} did not play in {self.game_id}")

    def team_score(self, team: str) -> float:
        return self.home_score if team == self.home_team else self.away_score

    def opponent_score(self, team: str) -> float:
        return self.away_score if team == self.home_team else self.home_score

    def team_margin(self, team: str) -> float:
        return self.team_score(team) - self.opponent_score(team)

    def team_ats_margin(self, team: str) -> float:
        home_ats_margin = (self.home_score - self.away_score) - self.spread_line
        return home_ats_margin if team == self.home_team else -home_ats_margin

    def venue_for(self, team: str) -> str:
        return "home" if team == self.home_team else "away"


@dataclass(frozen=True)
class PostLionsRow:
    season: int
    lions_game: Game
    opponent: str
    next_game: Game

    @property
    def su_margin(self) -> float:
        return self.next_game.team_margin(self.opponent)

    @property
    def ats_margin(self) -> float:
        return self.next_game.team_ats_margin(self.opponent)


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=repo_root / "data" / "games.csv",
        help="Game-level CSV (default: %(default)s)",
    )
    parser.add_argument(
        "--seasons",
        type=int,
        nargs="+",
        default=[2022, 2023, 2024, 2025, 2026],
        help="NFL seasons to analyze (default: 2022 2023 2024 2025 2026)",
    )
    parser.add_argument("--notebook", action="store_true", help="Display notebook tables and inline charts")
    return parser.parse_args()


def require_float(row: dict[str, str], field: str) -> float:
    value = row.get(field, "").strip()
    if not value:
        raise ValueError(f"missing {field}")
    return float(value)


def load_games(path: Path, seasons: set[int]) -> list[Game]:
    required = {
        "game_id", "season", "week", "game_type", "date", "away_team",
        "away_score", "home_team", "home_score", "spread_line",
    }
    games: list[Game] = []
    skipped_incomplete = 0

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = required.difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is missing required columns: {sorted(missing)}")

        for row_number, row in enumerate(reader, start=2):
            try:
                season = int(row["season"])
            except (TypeError, ValueError):
                continue
            if season not in seasons or row["game_type"].strip() in NON_GAME_TYPES:
                continue
            if not row.get("away_score", "").strip() or not row.get("home_score", "").strip():
                skipped_incomplete += 1
                continue
            try:
                games.append(
                    Game(
                        game_id=row["game_id"].strip(),
                        season=season,
                        week=int(row["week"]),
                        game_type=row["game_type"].strip(),
                        played_on=date.fromisoformat(row["date"].strip()),
                        away_team=row["away_team"].strip(),
                        away_score=require_float(row, "away_score"),
                        home_team=row["home_team"].strip(),
                        home_score=require_float(row, "home_score"),
                        spread_line=require_float(row, "spread_line"),
                    )
                )
            except ValueError as exc:
                raise ValueError(f"invalid completed row {row_number} in {path}: {exc}") from exc

    if not games:
        raise ValueError(f"no completed non-preseason games found for {sorted(seasons)}")
    ids = [game.game_id for game in games]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate game_id values found in selected completed games")
    if skipped_incomplete:
        print(f"Note: skipped {skipped_incomplete} incomplete/unlined selected-season rows.")
    return sorted(games, key=lambda game: (game.played_on, game.game_id))


def analyze(games: Sequence[Game], seasons: Sequence[int]) -> tuple[list[Game], list[PostLionsRow]]:
    games_by_team_season: dict[tuple[int, str], list[Game]] = defaultdict(list)
    for game in games:
        games_by_team_season[(game.season, game.away_team)].append(game)
        games_by_team_season[(game.season, game.home_team)].append(game)

    lions_games = [game for game in games if game.contains(TEAM)]
    rows: list[PostLionsRow] = []
    for lions_game in lions_games:
        opponent = lions_game.opponent_of(TEAM)
        next_games = [
            game
            for game in games_by_team_season[(lions_game.season, opponent)]
            if game.played_on > lions_game.played_on
        ]
        if next_games:
            rows.append(
                PostLionsRow(
                    season=lions_game.season,
                    lions_game=lions_game,
                    opponent=opponent,
                    next_game=min(next_games, key=lambda game: (game.played_on, game.game_id)),
                )
            )

    if not lions_games:
        raise ValueError(f"no completed Lions games found for seasons {sorted(seasons)}")
    return lions_games, rows


def outcome(margin: float, push_label: str = "T") -> str:
    if margin > EPSILON:
        return "W"
    if margin < -EPSILON:
        return "L"
    return push_label


def record(margins: Iterable[float], push_label: str = "T") -> tuple[int, int, int, str]:
    values = list(margins)
    wins = sum(value > EPSILON for value in values)
    losses = sum(value < -EPSILON for value in values)
    pushes = len(values) - wins - losses
    return wins, losses, pushes, f"{wins}-{losses}-{pushes}" if pushes else f"{wins}-{losses}"


def win_rate(margins: Iterable[float]) -> float:
    values = list(margins)
    decisions = sum(abs(value) > EPSILON for value in values)
    return sum(value > EPSILON for value in values) / decisions if decisions else math.nan


def format_score(value: float) -> str:
    return str(int(value)) if value.is_integer() else f"{value:g}"


def format_line_for_team(game: Game, team: str) -> str:
    team_line = -game.spread_line if team == game.home_team else game.spread_line
    return f"{team_line:+g}"


def summaries(
    seasons: Sequence[int], lions_games: Sequence[Game], rows: Sequence[PostLionsRow]
) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    for season in seasons:
        season_lions = [game for game in lions_games if game.season == season]
        season_rows = [row for row in rows if row.season == season]
        lions_su = record(game.team_margin(TEAM) for game in season_lions)[3]
        lions_ats = record((game.team_ats_margin(TEAM) for game in season_lions), "P")[3]
        post_su = record(row.su_margin for row in season_rows)[3]
        post_ats = record((row.ats_margin for row in season_rows), "P")[3]
        ats_rate = win_rate(row.ats_margin for row in season_rows)
        fade_rate = win_rate(-row.ats_margin for row in season_rows)
        output.append(
            {
                "season": str(season),
                "lions_games": str(len(season_lions)),
                "lions_su": lions_su,
                "lions_ats": lions_ats,
                "post_lions_games": str(len(season_rows)),
                "opponents_next_game_su": post_su,
                "opponents_next_game_ats": post_ats,
                "opponents_ats_win_rate_ex_pushes": f"{ats_rate:.1%}",
                "fade_opponents_ats_record": record((-row.ats_margin for row in season_rows), "P")[3],
                "fade_ats_win_rate_ex_pushes": f"{fade_rate:.1%}",
            }
        )
    if len(seasons) > 1:
        all_ats_rate = win_rate(row.ats_margin for row in rows)
        all_fade_rate = win_rate(-row.ats_margin for row in rows)
        output.append(
            {
                "season": "Combined",
                "lions_games": str(len(lions_games)),
                "lions_su": record(game.team_margin(TEAM) for game in lions_games)[3],
                "lions_ats": record((game.team_ats_margin(TEAM) for game in lions_games), "P")[3],
                "post_lions_games": str(len(rows)),
                "opponents_next_game_su": record(row.su_margin for row in rows)[3],
                "opponents_next_game_ats": record((row.ats_margin for row in rows), "P")[3],
                "opponents_ats_win_rate_ex_pushes": f"{all_ats_rate:.1%}",
                "fade_opponents_ats_record": record((-row.ats_margin for row in rows), "P")[3],
                "fade_ats_win_rate_ex_pushes": f"{all_fade_rate:.1%}",
            }
        )
    return output


def print_report(summary_rows: Sequence[dict[str, str]], detail_rows: Sequence[PostLionsRow]) -> None:
    print("\nDetroit Lions / post-Lions opponent analysis")
    print("=" * 82)
    print(f"{'Season':<10}{'DET SU':<12}{'DET ATS':<12}{'Opp next SU':<15}{'Opp next ATS':<16}{'Fade ATS':<12}")
    for row in summary_rows:
        print(
            f"{row['season']:<10}{row['lions_su']:<12}{row['lions_ats']:<12}"
            f"{row['opponents_next_game_su']:<15}{row['opponents_next_game_ats']:<16}"
            f"{row['fade_opponents_ats_record']:<12}"
        )
    print("\nPost-Lions next games")
    print("-" * 82)
    print(f"{'Season':<8}{'After DET':<12}{'Team':<7}{'Next game':<17}{'Score':<10}{'Line':<8}{'SU':<5}{'ATS':<5}")
    for row in sorted(detail_rows, key=lambda item: (item.season, item.lions_game.played_on)):
        game = row.next_game
        matchup = f"{row.opponent} vs {game.opponent_of(row.opponent)}" if game.venue_for(row.opponent) == "home" else f"{row.opponent} @ {game.opponent_of(row.opponent)}"
        score = f"{format_score(game.team_score(row.opponent))}-{format_score(game.opponent_score(row.opponent))}"
        print(
            f"{row.season:<8}{('W' + str(row.lions_game.week)):<12}{row.opponent:<7}{matchup:<17}"
            f"{score:<10}{format_line_for_team(game, row.opponent):<8}"
            f"{outcome(row.su_margin):<5}{outcome(row.ats_margin, 'P'):<5}"
        )


def show_charts(summary_rows: Sequence[dict[str, str]], rows: Sequence[PostLionsRow], *, notebook: bool = False) -> None:
    season_rows = [row for row in summary_rows if row["season"] != "Combined"]
    seasons = [row["season"] for row in season_rows]
    su_rates = []
    ats_rates = []
    for row in season_rows:
        su_w, su_l, *_ = map(int, row["opponents_next_game_su"].split("-"))
        ats_w, ats_l, *_ = map(int, row["opponents_next_game_ats"].split("-"))
        su_rates.append(su_w / (su_w + su_l) if su_w + su_l else math.nan)
        ats_rates.append(ats_w / (ats_w + ats_l) if ats_w + ats_l else math.nan)

    ordered_rows = sorted(rows, key=lambda row: (row.next_game.played_on, row.next_game.game_id))
    fade_units = []
    total = 0
    for row in ordered_rows:
        total += 1 if row.ats_margin < -EPSILON else -1 if row.ats_margin > EPSILON else 0
        fade_units.append(total)

    positions = list(range(len(seasons)))
    width = 0.36
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))

    axes[0].bar([x - width / 2 for x in positions], su_rates, width, label="SU", color="#35689a")
    axes[0].bar([x + width / 2 for x in positions], ats_rates, width, label="ATS", color="#d58b2b")
    axes[0].axhline(0.5, color="black", linestyle="--", linewidth=1)
    axes[0].set(
        title="Post-Lions Win Rates",
        xlabel="Season",
        ylabel="Win rate",
        ylim=(0, 1),
        xticks=positions,
        xticklabels=seasons,
    )
    axes[0].legend()

    axes[1].plot(range(1, len(fade_units) + 1), fade_units, marker="o", color="#35689a")
    axes[1].axhline(0, color="black", linewidth=1)
    axes[1].set(
        title="Cumulative ATS Units Fading Post-Lions Teams",
        xlabel="Post-Lions game",
        ylabel="Units",
    )

    fig.tight_layout()
    if notebook:
        plt.show()
    else:
        plt.show(block=True)


def show_notebook_tables(summary_rows: Sequence[dict[str, str]], rows: Sequence[PostLionsRow]) -> None:
    """Display the same calculated results as a summary and expandable game tables."""
    import pandas as pd
    import ipywidgets as widgets
    from IPython.display import display

    summary = pd.DataFrame([{
        "Season": row["season"], "Lions SU": row["lions_su"],
        "Lions ATS": row["lions_ats"], "Opponents Next SU": row["opponents_next_game_su"],
        "Opponents Next ATS": row["opponents_next_game_ats"],
        "Fade Opponents ATS": row["fade_opponents_ats_record"],
    } for row in summary_rows])
    display(summary.style.hide(axis="index"))

    details = pd.DataFrame([{
        "Season": row.season, "Week vs DET": row.lions_game.week,
        "Opponent": row.opponent, "Next Date": row.next_game.played_on,
        "Next Opponent": row.next_game.opponent_of(row.opponent),
        "Venue": row.next_game.venue_for(row.opponent).title(),
        "SU": outcome(row.su_margin), "ATS": outcome(row.ats_margin, "P"),
    } for row in rows], columns=["Season", "Week vs DET", "Opponent", "Next Date", "Next Opponent", "Venue", "SU", "ATS"])
    tables = [("All", details)] + [(str(season), details[details["Season"] == season]) for season in sorted(details["Season"].unique())]
    tabs = widgets.Tab(children=[widgets.HTML(value=f"<p>{len(table)} post-Lions games</p>" + table.to_html(index=False)) for _, table in tables])
    for index, (label, _) in enumerate(tables):
        tabs.set_title(index, label)
    accordion = widgets.Accordion(children=[tabs], selected_index=None)
    accordion.set_title(0, f"Post-Lions Detailed Games ({len(details)}) — click to expand")
    display(accordion)


def main() -> int:
    args = parse_args()
    seasons = sorted(set(args.seasons))
    games = load_games(args.data, set(seasons))
    lions_games, detail_rows = analyze(games, seasons)
    available_seasons = sorted(set(game.season for game in lions_games))
    missing_seasons = sorted(set(seasons).difference(available_seasons))
    if missing_seasons:
        print(
            "Note: no completed non-preseason Lions games found for "
            f"season(s): {', '.join(map(str, missing_seasons))}."
        )
    summary_rows = summaries(available_seasons, lions_games, detail_rows)

    if args.notebook:
        show_notebook_tables(summary_rows, detail_rows)
    else:
        print_report(summary_rows, detail_rows)
    show_charts(summary_rows, detail_rows, notebook=args.notebook)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
