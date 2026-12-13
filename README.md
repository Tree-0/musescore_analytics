# MuseScore chord usage

I write a lot of music and feel like what I'm writing is getting redundant.
I wanted to analyze my compositions and see what harmonies I use frequently,
and if there are any I never use. Apparently I'm a sucker for D-, Bb-, and C- chords.

Install ms3, then run the command against a folder of `.mscz` scores (nested sub-folders are ok):

```sh
python -m pip install -r requirements.txt
python analyze_chords.py INPUT_FOLDER
```

Harmony reports go to `output/harmony/` by default. Use `--output-dir FOLDER` to choose another destination.

The command writes separate CSV files for per-score exact chord counts, per-score root counts, unique symbols, global exact occurrence counts, global exact score-presence counts, global normalized chord-family occurrence counts, global normalized chord-family score-presence counts, unused families, and warnings. In `global_exact_chord_symbol_score_counts.csv`, an exact chord symbol is counted at most once per score. In `global_normalized_chord_family_score_counts.csv`, every symbol that normalizes to the same chord family counts once per score. Edit `chord_universe.txt` to inspect or change the list of accepted chords, particularly for determining which ones have not been used in the provided list of compositions.

Some heatmaps for my most commonly used chords and tonalities can be found in `notebooks/chord_root_tonality_heatmap.ipynb`.

Run the standard-library test suite with:

```sh
python -m unittest -v
```

## Meter and tempo

Run the rhythm analysis on the folder containing your compositions:

```sh
python analyze_rhythm.py INPUT_FOLDER --output-dir output/rhythm
```

Start with `meter_tempo_bands.csv` to see which combinations recur. Each row
counts the scores where that meter and tempo range occur together. Compare
`score_pct` (how widespread the combination is) with `quarter_note_pct` (how
much of the written music it occupies). A score can contribute to several rows.
Each file counts as one score, including alternate arrangements.

- `time_signatures.csv`, `tempos.csv`, and `tempo_bands.csv` rank each dimension separately.
- `meter_tempos.csv` gives the combinations at individual tempos.
- `score_rhythm_profiles.csv` gives the written quarter notes and percentage of each score spent in each combination.
- `rhythm_warnings.csv` lists files skipped due to parsing or timeline errors.

Tempo is expressed in quarter notes per minute across meters. For example,
dotted-quarter = 120 in 6/8 is 180 quarter BPM. Numeric tempo marks are rounded
to three decimal places and carried forward from their written position, including
mid-measure changes. The 20-BPM ranges include their lower bound and exclude
their upper bound. `Unmarked` covers music before the first numeric mark.
`Conflicting` covers simultaneous disagreeing numeric marks until the next mark.

Duration uses the written length of each measure, including pickups and each
written ending once. Repeats are not unfolded. These reports describe discrete
tempo markings and do not estimate gradual tempo curves or elapsed playback time.
