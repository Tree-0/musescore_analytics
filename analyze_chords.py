#!/usr/bin/env python3
"""Aggregate chord-symbol usage from a folder of MuseScore .mscz files."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re
import sys
from typing import Callable, Iterable, Sequence
import warnings

import ms3
import pandas as pd


CANONICAL_ROOTS = (
    "C",
    "Db",
    "D",
    "Eb",
    "E",
    "F",
    "Gb",
    "G",
    "Ab",
    "A",
    "Bb",
    "B",
)
FAMILY_SUFFIXES = ("^", "-", "+", "o", "0", "sus", "7")
DEFAULT_UNIVERSE = tuple(
    f"{root}{suffix}" for root in CANONICAL_ROOTS for suffix in FAMILY_SUFFIXES
)

ROOT_PITCH_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
ROOT_PATTERN = re.compile(r"^(?P<letter>[A-Ga-g])(?P<accidental>[#b♯♭]*)(?P<suffix>.*)$")
HALF_DIMINISHED_PATTERN = re.compile(
    r"^(?:0|ø|(?:-|m|min)7(?:b|♭)5)", re.IGNORECASE
)
DOMINANT_PATTERN = re.compile(r"^(?:7|9|11|13)(?:\D|$)")

SCORE_SYMBOL_COUNT_COLUMNS = ["score", "chord_symbol", "count"]
SCORE_ROOT_COUNT_COLUMNS = ["score", "chord_root", "count"]
UNIQUE_SCORE_SYMBOL_COLUMNS = ["score", "chord_symbol"]
GLOBAL_EXACT_COLUMNS = ["chord_symbol", "count"]
GLOBAL_EXACT_SCORE_COUNT_COLUMNS = ["chord_symbol", "score_count"]
GLOBAL_NORMALIZED_COLUMNS = ["chord_family", "count", "in_chord_universe"]
GLOBAL_NORMALIZED_SCORE_COUNT_COLUMNS = [
    "chord_family",
    "score_count",
    "in_chord_universe",
]
UNUSED_COLUMNS = ["chord_family"]
WARNING_COLUMNS = ["score", "chord_symbol", "warning"]


def empty_frame(columns: Sequence[str]) -> pd.DataFrame:
    """Return an empty DataFrame with a stable CSV schema."""
    return pd.DataFrame(columns=list(columns))


def parse_chord_root(symbol: str) -> tuple[str, str, str] | None:
    """Return (written_root, suffix, canonical_flat_root) for an absolute chord."""
    match = ROOT_PATTERN.match(symbol.strip())
    if match is None:
        return None

    letter = match.group("letter").upper()
    accidental = match.group("accidental")
    written_root = f"{letter}{accidental}"
    semitones = ROOT_PITCH_CLASSES[letter]
    for char in accidental:
        if char in ("#", "♯"):
            semitones += 1
        else:
            semitones -= 1
    return written_root, match.group("suffix"), CANONICAL_ROOTS[semitones % 12]


def normalize_chord_family(symbol: str) -> str | None:
    """Map a chord symbol to its root-plus-tonality comparison family.

    The raw symbol is intentionally not changed elsewhere. This function is only
    used for the normalized global aggregation and the unused-family comparison.
    """
    parsed = parse_chord_root(symbol)
    if parsed is None:
        return None

    _, suffix, canonical_root = parsed
    # A slash bass changes neither the chord root nor its quality.
    quality = suffix.split("/", 1)[0].strip()
    compact = re.sub(r"\s+", "", quality)
    lower = compact.casefold()

    # Check the more specific forms before their shorter prefixes.
    if HALF_DIMINISHED_PATTERN.match(compact):
        family = "0"
    elif "sus" in lower:
        family = "sus"
    elif compact.startswith("+") or lower.startswith("aug"):
        family = "+"
    elif compact.startswith(("o", "°")) or lower.startswith("dim"):
        family = "o"
    elif compact.startswith("-"):
        family = "-"
    elif lower.startswith("min"):
        family = "-"
    elif compact.startswith("m") and not lower.startswith("maj"):
        family = "-"
    elif lower.startswith("add9") or compact.startswith("6"):
        # Keep add9, 6, and 6/9 spellings distinct in exact counts, but treat
        # them as major-family extensions in normalized comparisons.
        family = "^"
    elif (
        compact == ""
        or compact.startswith("^")
        or compact.startswith("M")
        or lower.startswith("maj")
    ):
        family = "^"
    elif DOMINANT_PATTERN.match(compact):
        family = "7"
    else:
        return None

    return f"{canonical_root}{family}"


def load_chord_universe(path: Path) -> list[str]:
    """Load one chord family per line, ignoring blank lines and comments."""
    entries: list[str] = []
    seen: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        entry = raw_line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry not in seen:
            entries.append(entry)
            seen.add(entry)
    return entries


def find_score_files(input_dir: Path) -> list[Path]:
    """Find .mscz scores recursively, deterministically."""
    return sorted(
        (path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() == ".mscz"),
        key=lambda path: path.as_posix().casefold(),
    )


def parse_score_symbols(score_path: Path) -> list[str]:
    """Extract decoded absolute chord symbols from one MuseScore score."""
    # ms3 can emit extensive score-structure diagnostics that are not relevant to
    # extracting harmony labels. Parsing failures still raise and are recorded.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        score = ms3.Score(
            str(score_path), read_only=True, match_regex=[], level="CRITICAL"
        )
        labels = score.get_labels()
    if labels is None or "label" not in labels.columns:
        return []

    # ms3 marks MuseScore's encoded absolute (guitar/jazz) chords as layer 3.
    # Roman numerals and Nashville numbers occupy layers 1 and 2 respectively.
    if "harmony_layer" in labels.columns:
        labels = labels.loc[labels["harmony_layer"].astype("string").eq("3")]

    symbols: list[str] = []
    for value in labels["label"].dropna():
        symbol = str(value).strip()
        if symbol and parse_chord_root(symbol) is not None:
            symbols.append(symbol)
    return symbols


def build_tables(
    events: Iterable[dict[str, str]], chord_universe: Sequence[str]
) -> dict[str, pd.DataFrame]:
    """Build all requested aggregation tables from extracted chord events."""
    event_rows = list(events)
    event_df = pd.DataFrame(
        event_rows,
        columns=["score", "chord_symbol", "chord_root", "normalized_family"],
    )

    if event_df.empty:
        score_symbol_counts = empty_frame(SCORE_SYMBOL_COUNT_COLUMNS)
        score_root_counts = empty_frame(SCORE_ROOT_COUNT_COLUMNS)
        unique_score_symbols = empty_frame(UNIQUE_SCORE_SYMBOL_COLUMNS)
        global_exact_counts = empty_frame(GLOBAL_EXACT_COLUMNS)
        global_exact_score_counts = empty_frame(GLOBAL_EXACT_SCORE_COUNT_COLUMNS)
    else:
        score_symbol_counts = (
            event_df.groupby(["score", "chord_symbol"], as_index=False)
            .size()
            .rename(columns={"size": "count"})
            .sort_values(
                ["score", "count", "chord_symbol"],
                ascending=[True, False, True],
                kind="stable",
            )
        )
        score_root_counts = (
            event_df.groupby(["score", "chord_root"], as_index=False)
            .size()
            .rename(columns={"size": "count"})
            .sort_values(
                ["score", "count", "chord_root"],
                ascending=[True, False, True],
                kind="stable",
            )
        )
        unique_score_symbols = (
            event_df[["score", "chord_symbol"]]
            .drop_duplicates()
            .sort_values(["score", "chord_symbol"], kind="stable")
        )
        global_exact_counts = (
            event_df.groupby("chord_symbol", as_index=False)
            .size()
            .rename(columns={"size": "count"})
            .sort_values(["count", "chord_symbol"], ascending=[False, True], kind="stable")
        )
        global_exact_score_counts = (
            event_df[["score", "chord_symbol"]]
            .drop_duplicates()
            .groupby("chord_symbol", as_index=False)
            .size()
            .rename(columns={"size": "score_count"})
            .sort_values(
                ["score_count", "chord_symbol"],
                ascending=[False, True],
                kind="stable",
            )
        )

    normalized_counts = Counter(
        family
        for family in event_df.get("normalized_family", pd.Series(dtype="object")).dropna()
        if family
    )
    normalized_score_counts = Counter(
        event_df.loc[
            event_df["normalized_family"].astype(bool), ["score", "normalized_family"]
        ]
        .drop_duplicates()["normalized_family"]
    )
    universe_set = set(chord_universe)
    normalized_families = list(chord_universe)
    normalized_families.extend(
        family for family in sorted(normalized_counts) if family not in universe_set
    )
    global_normalized_counts = pd.DataFrame(
        [
            {
                "chord_family": family,
                "count": normalized_counts[family],
                "in_chord_universe": family in universe_set,
            }
            for family in normalized_families
        ],
        columns=GLOBAL_NORMALIZED_COLUMNS,
    ).sort_values(
        ["count", "chord_family"], ascending=[False, True], kind="stable"
    )
    global_normalized_score_counts = pd.DataFrame(
        [
            {
                "chord_family": family,
                "score_count": normalized_score_counts[family],
                "in_chord_universe": family in universe_set,
            }
            for family in normalized_families
        ],
        columns=GLOBAL_NORMALIZED_SCORE_COUNT_COLUMNS,
    ).sort_values(
        ["score_count", "chord_family"], ascending=[False, True], kind="stable"
    )
    unused_families = (
        global_normalized_counts.loc[
            (global_normalized_counts["in_chord_universe"])
            & (global_normalized_counts["count"] == 0),
            ["chord_family"],
        ]
        .sort_values("chord_family", kind="stable")
        .reset_index(drop=True)
    )

    return {
        "score_chord_symbol_counts": score_symbol_counts.reset_index(drop=True),
        "score_chord_root_counts": score_root_counts.reset_index(drop=True),
        "score_unique_chord_symbols": unique_score_symbols.reset_index(drop=True),
        "global_exact_chord_symbol_counts": global_exact_counts.reset_index(drop=True),
        "global_exact_chord_symbol_score_counts": global_exact_score_counts.reset_index(
            drop=True
        ),
        "global_normalized_chord_family_counts": global_normalized_counts.reset_index(
            drop=True
        ),
        "global_normalized_chord_family_score_counts": global_normalized_score_counts.reset_index(
            drop=True
        ),
        "unused_chord_families": unused_families,
    }


def write_tables(tables: dict[str, pd.DataFrame], output_dir: Path) -> None:
    """Write one CSV per result table."""
    for name, table in tables.items():
        table.to_csv(output_dir / f"{name}.csv", index=False)


def print_summary(tables: dict[str, pd.DataFrame], score_count: int, warning_count: int) -> None:
    """Print the requested concise usage summary."""
    normalized = tables["global_normalized_chord_family_counts"]
    used = normalized.loc[normalized["count"] > 0]
    print(f"Scanned {score_count} .mscz score(s).")
    if used.empty:
        print("No normalized chord families were found.")
    else:
        highest_count = used["count"].max()
        lowest_count = used["count"].min()
        most_used = used.loc[used["count"] == highest_count]
        least_used = used.loc[used["count"] == lowest_count]
        format_rows = lambda rows: ", ".join(
            f"{row.chord_family} ({row.count})" for row in rows.itertuples(index=False)
        )
        print(f"Most used normalized family/families: {format_rows(most_used)}")
        print(f"Least used normalized family/families: {format_rows(least_used)}")
    print(f"Unused chord families: {len(tables['unused_chord_families'])}")
    if warning_count:
        print(f"Warnings written: {warning_count}")


def run_analysis(
    input_dir: Path,
    output_dir: Path,
    parser: Callable[[Path], list[str]] = parse_score_symbols,
    universe_path: Path | None = None,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, int]:
    """Parse an input folder, write CSVs, and return tables, warnings, score count."""
    input_dir = input_dir.resolve()
    output_dir = output_dir.resolve()
    if not input_dir.is_dir():
        raise ValueError(f"Input folder does not exist or is not a directory: {input_dir}")

    score_files = find_score_files(input_dir)
    if not score_files:
        raise ValueError(f"No .mscz files found under: {input_dir}")

    if universe_path is None:
        universe_path = Path(__file__).with_name("chord_universe.txt")
    chord_universe = load_chord_universe(universe_path)
    if not chord_universe:
        raise ValueError(f"Chord universe is empty: {universe_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    successful_scores = 0

    for score_path in score_files:
        score_name = score_path.relative_to(input_dir).as_posix()
        try:
            symbols = parser(score_path)
        except Exception as error:
            warnings.append(
                {
                    "score": score_name,
                    "chord_symbol": "",
                    "warning": f"parse error: {error}",
                }
            )
            continue

        successful_scores += 1
        for raw_symbol in symbols:
            symbol = str(raw_symbol).strip()
            if not symbol:
                continue
            parsed = parse_chord_root(symbol)
            if parsed is None:
                continue
            written_root, _, _ = parsed
            normalized_family = normalize_chord_family(symbol)
            if normalized_family is None:
                warnings.append(
                    {
                        "score": score_name,
                        "chord_symbol": symbol,
                        "warning": "unrecognized chord family",
                    }
                )
            events.append(
                {
                    "score": score_name,
                    "chord_symbol": symbol,
                    "chord_root": written_root,
                    "normalized_family": normalized_family or "",
                }
            )

    tables = build_tables(events, chord_universe)
    write_tables(tables, output_dir)
    warning_df = pd.DataFrame(warnings, columns=WARNING_COLUMNS)
    warning_df.to_csv(output_dir / "warnings.csv", index=False)
    print_summary(tables, successful_scores, len(warning_df))
    return tables, warning_df, successful_scores


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Aggregate chord-symbol usage from MuseScore .mscz files."
    )
    parser.add_argument("input_folder", type=Path, help="Folder to scan recursively for .mscz files")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output/harmony"),
        help="Folder where CSV result files will be written (default: %(default)s)",
    )
    parser.add_argument(
        "--chord-universe",
        type=Path,
        default=Path(__file__).with_name("chord_universe.txt"),
        help="Editable one-family-per-line comparison list (default: chord_universe.txt)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run_analysis(
            args.input_folder,
            args.output_dir,
            universe_path=args.chord_universe,
        )
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
