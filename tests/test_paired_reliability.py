from itertools import product
import unittest

from research.scripts.paired_reliability import stratified


class PairedReliabilityTests(unittest.TestCase):
    def test_empty_has_no_inference(self):
        result = stratified([])
        self.assertEqual(result, {
            "n": 0, "groups": {}, "draws": 5000, "seed": 314,
            "improved": 0, "worsened": 0, "hit_delta": 0, "utility_delta": 0,
            "hit_ci95": None, "utility_ci95": None, "mcnemar_p": None,
        })

    def test_utility_relative_to_current(self):
        for current, before, after in product("ASR", repeat=3):
            def utility(label):
                gain = current != "A" and label == "A"
                loss = current == "A" and label != "A"
                return gain - 2 * loss

            with self.subTest(current=current, before=before, after=after):
                result = stratified([(1, "g", current, before, after, "A")], draws=5)
                delta = utility(after) - utility(before)
                self.assertEqual(result["utility_delta"], delta)
                self.assertEqual(result["utility_ci95"], [delta, delta])
                self.assertEqual(result["hit_delta"], (after == "A") - (before == "A"))

    def test_no_discordance_including_wrong_to_wrong(self):
        result = stratified([(1, "g", "T", "T", "T", "T"), (2, "g", "P", "M", "N", "D")])
        self.assertEqual((result["improved"], result["worsened"]), (0, 0))
        self.assertEqual(result["hit_ci95"], [0, 0])
        self.assertEqual(result["utility_ci95"], [0, 0])
        self.assertEqual(result["mcnemar_p"], 1)

    def test_strata_preserve_their_sizes_and_ties_do_not_enter_mcnemar(self):
        rows = [(i, "gain", "S", "R", "A", "A") for i in range(1, 8)]
        rows += [(8, "loss", "A", "A", "T", "A"), (9, "tie", "T", "T", "T", "T")]
        result = stratified(rows)
        self.assertEqual(result["groups"], {"gain": 7, "loss": 1, "tie": 1})
        self.assertEqual((result["improved"], result["worsened"]), (7, 1))
        self.assertEqual((result["hit_delta"], result["hit_ci95"]), (6, [6, 6]))
        self.assertEqual((result["utility_delta"], result["utility_ci95"]), (5, [5, 5]))
        self.assertEqual(result["mcnemar_p"], 2 * (1 + 8) / 256)

    def test_balanced_discordance_is_resampled_in_pairs(self):
        rows = [(1, "g", "S", "S", "A", "A"), (2, "g", "A", "A", "S", "A")]
        result = stratified(rows)
        self.assertEqual((result["hit_delta"], result["utility_delta"]), (0, -1))
        self.assertEqual(result["mcnemar_p"], 1)
        self.assertEqual(result["hit_ci95"], [-2, 2])
        self.assertEqual(result["utility_ci95"], [-4, 2])
        # Any single paired draw has score = 3 * hit / 2 - 1 for these games.
        for seed in range(20):
            one = stratified(rows, seed=seed, draws=1)
            self.assertEqual(one, stratified(rows[::-1], seed=seed, draws=1))
            self.assertEqual(one["utility_ci95"], [3 * x // 2 - 1 for x in one["hit_ci95"]])

    def test_rejects_invalid_rows_and_parameters(self):
        valid = (1, "g", "A", "S", "R", "T")
        for i, value in [(0, 0), (0, True), (0, "1"), (1, " "), (1, None),
                         (2, "AS"), (3, ""), (4, []), (5, "?"), (5, None)]:
            with self.subTest(index=i, value=value), self.assertRaises(ValueError):
                stratified([valid[:i] + (value,) + valid[i + 1:]])
        with self.assertRaises(ValueError):
            stratified([valid[:-1]])
        with self.assertRaises(ValueError):
            stratified([valid, (1, "other", "A", "S", "R", "T")])
        for kwargs in ({"draws": 0}, {"draws": 2.5}, {"draws": True}, {"seed": None}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                stratified([], **kwargs)
