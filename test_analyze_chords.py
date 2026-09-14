"""Standard-library tests for the MuseScore chord-usage CLI."""

from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

import pandas as pd

import analyze_chords


class ChordNormalizationTests(unittest.TestCase):
    def test_root_extraction_keeps_written_root(self) -> None:
        self.assertEqual(analyze_chords.parse_chord_root("Bb^7")[0], "Bb")
        self.assertEqual(analyze_chords.parse_chord_root("Bb-7")[0], "Bb")
        self.assertEqual(analyze_chords.parse_chord_root("Bbo7")[0], "Bb")
        self.assertEqual(analyze_chords.parse_chord_root("C#7")[0], "C#")

    def test_normalizes_requested_aliases(self) -> None:
        cases = {
            "C": "C^",
            "C^": "C^",
            "CM": "C^",
            "Cmaj": "C^",
            "CMaj7": "C^",
            "C-": "C-",
            "Cm": "C-",
            "Cmin7": "C-",
            "CMin": "C-",
            "C+": "C+",
            "Caug": "C+",
            "Co": "Co",
            "Cdim7": "Co",
            "C0": "C0",
            "C07": "C0",
            "C-7b5": "C0",
            "Csus4": "Csus",
            "C7": "C7",
            "C9": "C7",
            "C11": "C7",
            "C13": "C7",
            "C7#9": "C7",
            "Dadd9": "D^",
            "C6": "C^",
            "F6/9": "F^",
            "Eb69": "Eb^",
            "C#7": "Db7",
        }
        for chord, expected in cases.items():
            with self.subTest(chord=chord):
                self.assertEqual(analyze_chords.normalize_chord_family(chord), expected)

    def test_unrecognized_quality_is_not_normalized(self) -> None:
        self.assertIsNone(analyze_chords.normalize_chord_family("Cweird"))

    def test_default_universe_has_all_84_unique_families(self) -> None:
        self.assertEqual(len(analyze_chords.DEFAULT_UNIVERSE), 84)
        self.assertEqual(len(set(analyze_chords.DEFAULT_UNIVERSE)), 84)


class AnalysisRunTests(unittest.TestCase):
    def test_recursive_run_writes_all_csvs_and_keeps_exact_symbols_distinct(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_dir = root / "input"
            nested_dir = input_dir / "nested"
            output_dir = root / "output"
            nested_dir.mkdir(parents=True)
            input_dir = input_dir.resolve()
            for path in (
                input_dir / "alpha.mscz",
                input_dir / "empty.mscz",
                nested_dir / "alpha.mscz",
                nested_dir / "broken.mscz",
                input_dir / "ignored.mscx",
            ):
                path.touch()

            def fake_parser(path: Path) -> list[str]:
                relative_path = path.relative_to(input_dir).as_posix()
                if relative_path == "alpha.mscz":
                    return [" C7 ", "C7", "Bb-7", "V7", "1"]
                if relative_path == "nested/alpha.mscz":
                    return ["C7#9", "C#7", "Csus4", "Cweird"]
                if relative_path == "empty.mscz":
                    return []
                raise RuntimeError("bad score")

            output = StringIO()
            with redirect_stdout(output):
                tables, warnings, successful_scores = analyze_chords.run_analysis(
                    input_dir, output_dir, parser=fake_parser
                )

            self.assertEqual(successful_scores, 3)
            self.assertIn("Most used normalized family/families: C7 (3)", output.getvalue())
            self.assertIn("Unused chord families: 80", output.getvalue())
            self.assertEqual(len(warnings), 2)

            expected_files = {
                "score_chord_symbol_counts.csv",
                "score_chord_root_counts.csv",
                "score_unique_chord_symbols.csv",
                "global_exact_chord_symbol_counts.csv",
                "global_exact_chord_symbol_score_counts.csv",
                "global_normalized_chord_family_counts.csv",
                "global_normalized_chord_family_score_counts.csv",
                "unused_chord_families.csv",
                "warnings.csv",
            }
            self.assertEqual({path.name for path in output_dir.iterdir()}, expected_files)

            exact_score_counts = pd.read_csv(output_dir / "score_chord_symbol_counts.csv")
            alpha_c7 = exact_score_counts.loc[
                (exact_score_counts["score"] == "alpha.mscz")
                & (exact_score_counts["chord_symbol"] == "C7")
            ]
            self.assertEqual(alpha_c7.iloc[0]["count"], 2)
            self.assertNotIn("V7", exact_score_counts["chord_symbol"].tolist())

            global_exact = pd.read_csv(output_dir / "global_exact_chord_symbol_counts.csv")
            self.assertEqual(set(global_exact["chord_symbol"]), {"C7", "Bb-7", "C7#9", "C#7", "Csus4", "Cweird"})
            global_score_counts = pd.read_csv(
                output_dir / "global_exact_chord_symbol_score_counts.csv"
            ).set_index("chord_symbol")["score_count"]
            self.assertEqual(global_score_counts["C7"], 1)
            self.assertEqual(global_score_counts["C7#9"], 1)

            normalized = pd.read_csv(output_dir / "global_normalized_chord_family_counts.csv")
            normalized_counts = normalized.set_index("chord_family")["count"].to_dict()
            self.assertEqual(len(normalized), 84)
            self.assertEqual(normalized_counts["C7"], 3)
            self.assertEqual(normalized_counts["Db7"], 1)
            self.assertEqual(normalized_counts["Bb-"], 1)
            self.assertEqual(normalized_counts["Csus"], 1)

            normalized_score_counts = pd.read_csv(
                output_dir / "global_normalized_chord_family_score_counts.csv"
            ).set_index("chord_family")["score_count"]
            self.assertEqual(len(normalized_score_counts), 84)
            # C7 appears twice in alpha.mscz and as C7#9 in nested/alpha.mscz.
            # All three events normalize to C7, but count once per score.
            self.assertEqual(normalized_score_counts["C7"], 2)
            self.assertEqual(normalized_score_counts["Db7"], 1)
            self.assertEqual(normalized_score_counts["Bb-"], 1)
            self.assertEqual(normalized_score_counts["Csus"], 1)

            unused = pd.read_csv(output_dir / "unused_chord_families.csv")
            self.assertEqual(len(unused), 80)
            warning_messages = pd.read_csv(output_dir / "warnings.csv")
            self.assertEqual(set(warning_messages["chord_symbol"].fillna("")), {"", "Cweird"})

            self.assertEqual(len(tables["score_chord_root_counts"]), 4)


if __name__ == "__main__":
    unittest.main()
