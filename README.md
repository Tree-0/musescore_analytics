# MuseScore chord usage

I write a lot of music and feel like what I'm writing is getting redundant.
I wanted to analyze my compositions and see what harmonies I use frequently,
and if there are any I never use. Apparently I'm a sucker for D-, Bb-, and C- chords.

Install ms3, then run the command against a folder of `.mscz` scores (nested sub-folders are ok):

```sh
python -m pip install -r requirements.txt
python analyze_chords.py INPUT_FOLDER --output-dir OUTPUT_FOLDER
```

The command writes separate CSV files for per-score exact chord counts, per-score root counts, unique symbols, global exact occurrence counts, global exact score-presence counts, global normalized chord-family occurrence counts, global normalized chord-family score-presence counts, unused families, and warnings. In `global_exact_chord_symbol_score_counts.csv`, an exact chord symbol is counted at most once per score. In `global_normalized_chord_family_score_counts.csv`, every symbol that normalizes to the same chord family counts once per score. Edit `chord_universe.txt` to inspect or change the list of accepted chords, particularly for determining which ones have not been used in the provided list of compositions.

Some heatmaps for my most commonly used chords and tonalities can be found in `notebooks/chord_root_tonality_heatmap.ipynb`.

Run the standard-library test suite with:

```sh
python -m unittest -v
```
