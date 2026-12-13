"""Summarize written meters and numeric tempo markings across MuseScore files."""

import argparse
from collections import defaultdict
from math import isfinite
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
import warnings
from zipfile import ZipFile

import ms3
import pandas as pd

from analyze_chords import find_score_files


def read_score(path):
    # Work in a temporary directory so the source folder can be read-only.
    with TemporaryDirectory() as folder, ZipFile(path) as archive:
        masters = [n for n in archive.namelist() if "/" not in n and n.lower().endswith(".mscx")]
        if len(masters) != 1:
            raise ValueError("expected one top-level master .mscx file")
        xml = Path(folder) / "score.mscx"
        with archive.open(masters[0]) as source, xml.open("wb") as dest:
            copyfileobj(source, dest)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            score = ms3.Score(str(xml), read_only=True, match_regex=[], level="CRITICAL").mscx
            return score.measures(), score.events()


def score_profile(measures, events):
    """Accumulate quarter notes for each simultaneously active meter and tempo."""
    changes = defaultdict(dict)
    if "Tempo/tempo" in events:
        marks = events.loc[events.event.eq("Tempo")].dropna(subset=["Tempo/tempo"])
        for mc, onset, value in marks[["mc", "mc_onset", "Tempo/tempo"]].itertuples(index=False, name=None):
            bpm = round(float(value) * 60, 3)
            if not isfinite(bpm) or bpm <= 0:
                raise ValueError(f"invalid tempo in measure {mc}")
            offset = 4 * onset
            if changes[mc].get(offset, bpm) != bpm:
                bpm = "Conflicting"
            changes[mc][offset] = bpm

    durations = defaultdict(float)
    tempo = "Unmarked"
    for measure in measures.itertuples():
        position = 0
        end = 4 * measure.act_dur
        meter = str(measure.timesig)
        for offset, new_tempo in sorted(changes.pop(measure.mc, {}).items()):
            if not 0 <= offset <= end:
                raise ValueError(f"tempo outside measure {measure.mc}")
            if offset > position:
                durations[meter, tempo] += float(offset - position)
            position, tempo = offset, new_tempo
        if end > position:
            durations[meter, tempo] += float(end - position)
    if changes or not durations:
        raise ValueError("incomplete measure timeline")
    return durations


def tempo_band(bpm):
    if isinstance(bpm, str):
        return bpm
    lower = int(bpm // 20) * 20
    return f"{lower}–<{lower + 20}"


def summarize(profile, keys):
    table = profile.groupby(keys, as_index=False).agg(
        score_count=("score", "nunique"), quarter_notes=("quarter_notes", "sum")
    )
    table["score_pct"] = 100 * table.score_count / profile.score.nunique()
    table["quarter_note_pct"] = 100 * table.quarter_notes / profile.quarter_notes.sum()
    return table.sort_values(["score_count", "quarter_notes", *keys],
                             ascending=[False, False, *([True] * len(keys))])


def run_analysis(input_dir, output_dir):
    paths = find_score_files(input_dir)
    if not paths:
        raise ValueError(f"no .mscz files found in {input_dir}")
    rows, errors = [], []
    for path in paths:
        name = path.relative_to(input_dir).as_posix()
        try:
            durations = score_profile(*read_score(path))
        except Exception as exc:
            errors.append((name, str(exc)))
            continue
        total = sum(durations.values())
        for (meter, bpm), length in durations.items():
            rows.append((name, meter, bpm, tempo_band(bpm), length, 100 * length / total))

    profile = pd.DataFrame(rows, columns=["score", "time_signature", "quarter_bpm", "tempo_band",
                                          "quarter_notes", "pct_of_score"])
    output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(errors, columns=["score", "warning"]).to_csv(output_dir / "rhythm_warnings.csv", index=False)
    profile.to_csv(output_dir / "score_rhythm_profiles.csv", index=False, float_format="%.6f")
    mixed = profile.groupby("score").time_signature.nunique().gt(1).sum()
    print(f"{profile.score.nunique()} scores analyzed, {mixed} with multiple meters, {len(errors)} skipped.")
    for name, keys in [
        ("time_signatures", ["time_signature"]), ("tempos", ["quarter_bpm"]),
        ("tempo_bands", ["tempo_band"]), ("meter_tempos", ["time_signature", "quarter_bpm"]),
        ("meter_tempo_bands", ["time_signature", "tempo_band"]),
    ]:
        table = summarize(profile, keys)
        table.to_csv(output_dir / f"{name}.csv", index=False, float_format="%.6f")
        if name in ("time_signatures", "tempo_bands", "meter_tempo_bands"):
            print(f"\n{name}\n{table.head(5).round(1).to_string(index=False)}")
    if profile.empty:
        raise ValueError(f"no usable scores; see {output_dir / 'rhythm_warnings.csv'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_folder", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        run_analysis(args.input_folder, args.output_dir)
    except ValueError as exc:
        parser.exit(2, f"error: {exc}\n")
