from fractions import Fraction
import unittest

import pandas as pd

from analyze_rhythm import score_profile, summarize, tempo_band


class RhythmTests(unittest.TestCase):
    def test_pickup_duplicate_marks_and_midbar_change(self):
        measures = pd.DataFrame({
            "mc": [1, 2, 3, 4], "timesig": ["4/4", "4/4", "6/8", "4/4"],
            "act_dur": [Fraction(1, 4), 1, Fraction(3, 4), 1],
        })
        events = pd.DataFrame({
            "event": ["Tempo"] * 3, "mc": [2, 2, 2],
            "mc_onset": [0, 0, Fraction(1, 2)], "Tempo/tempo": ["2", "2", "1.5"],
        })
        self.assertEqual(score_profile(measures, events), {
            ("4/4", "Unmarked"): 1, ("4/4", 120): 2, ("4/4", 90): 6, ("6/8", 90): 3,
        })

    def test_conflict_lasts_until_next_mark(self):
        measures = pd.DataFrame({"mc": [1], "timesig": ["4/4"], "act_dur": [1]})
        events = pd.DataFrame({
            "event": ["Tempo"] * 4, "mc": [1] * 4,
            "mc_onset": [0, 0, 0, Fraction(3, 4)], "Tempo/tempo": [2, 3, 2, 3],
        })
        self.assertEqual(score_profile(measures, events), {("4/4", "Conflicting"): 3, ("4/4", 180): 1})

    def test_repeated_band_counts_once_per_score(self):
        profile = pd.DataFrame({
            "score": ["a", "a", "b"], "tempo_band": [tempo_band(v) for v in (100, 119.9, 120)],
            "quarter_notes": [4, 8, 12],
        })
        table = summarize(profile, ["tempo_band"]).set_index("tempo_band")
        self.assertEqual(table.loc["100–<120", "score_count"], 1)
        self.assertEqual(table.loc["120–<140", "quarter_note_pct"], 50)
