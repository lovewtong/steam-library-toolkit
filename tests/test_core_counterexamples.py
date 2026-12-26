"""Replay public development cases. AppIDs select rows, never model inputs."""
import unittest

from research.scripts import benchmark_calibration as calibration
from research.scripts import benchmark_core as core


class CoreCounterexamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fitted = calibration.model.fit(calibration.development()[0])
        cls.mixed = {r['appid']: r for r in calibration._read(calibration.FIXTURE)[0]['rows']
                     if r['group'] == 'mixed' and r['state'] == 'available'}
        cls.earlier = {r['appid']: r for r in calibration._read(calibration.fusion.FIXTURE)[0]['rows']}

    def compare(self, row):
        # The public P3-8.4 and P3-8.5 snapshots did not record actions.
        return core.compare(row['genres'], row['tags'], row['hits'], [], self.fitted)

    def test_all_eight_weighted_regressions_in_p3_8_5_mixed(self):
        regressions = {
            1015920: ('动作/冒险', '休闲/益智'),
            1264280: ('策略', '休闲/益智'),
            2214500: ('动作/冒险', '射击'),
            1330890: ('动作/冒险', '休闲/益智'),
            38740: ('动作/冒险', '休闲/益智'),
            4033120: ('RPG', '独立/其他'),
            2678640: ('RPG', '策略'),
            553310: ('体育/竞速', '动作/冒险'),
        }
        actual = {}
        for appid, row in self.mixed.items():
            truth = calibration._reference(row)
            result = self.compare(row)
            if truth and result['v2'] == truth and result['weighted'] != truth:
                actual[appid] = (truth, result['weighted'])
            if appid in regressions:
                with self.subTest(appid=appid):
                    self.assertEqual(row['hits'], [])
                    self.assertEqual(calibration._case(row).v2['decision'], 'conflict')
                    self.assertEqual((truth, result['weighted']), regressions[appid])
                    for policy in ('v2', 'description', 'corroborated', 'conservative', 'action_backed'):
                        self.assertEqual(result[policy], regressions[appid][0], policy)
        self.assertEqual(actual, regressions)

    def test_existing_wrong_v2_suggestion_is_not_a_new_regression(self):
        row = self.earlier[2578110]
        case = calibration._case(row)
        self.assertEqual(row['labels'], ['动作/冒险'] * 2)
        self.assertEqual((case.table, case.v2['decision']), ('独立/其他', 'suggest'))
        result = self.compare(row)
        for policy in ('v2', 'description', 'weighted', 'corroborated', 'conservative', 'action_backed'):
            self.assertEqual(result[policy], '休闲/益智', policy)

    def test_abstention_can_keep_a_miss_and_relaxing_it_can_still_miss(self):
        for appid, truth, baseline, proposal in (
                (3440580, '射击', '动作/冒险', '射击'),       # Short FPS signal only.
                (2322560, '独立/其他', 'RPG', '模拟经营')):  # Long life simulation signal only.
            with self.subTest(appid=appid):
                row = self.earlier[appid]
                self.assertEqual(row['labels'], [truth] * 2)
                self.assertEqual(calibration._case(row).v2['decision'], 'conflict')
                result = self.compare(row)
                for policy in ('v2', 'conservative', 'action_backed'):
                    self.assertEqual(result[policy], baseline, policy)
                for policy in ('description', 'weighted', 'corroborated'):
                    self.assertEqual(result[policy], proposal, policy)

    def test_conflicting_text_or_no_matching_tag_keeps_correct_v2(self):
        for appid, decision, desc in ((1767700, 'conflict', '动作/冒险'), (388750, 'suggest', '独立/其他')):
            with self.subTest(appid=appid):
                row = self.earlier[appid]
                case = calibration._case(row)
                self.assertEqual(row['labels'], ['动作/冒险'] * 2)
                self.assertEqual((case.v2['decision'], case.description['decision']), ('conflict', decision))
                result = self.compare(row)
                self.assertEqual(result['description'], desc)
                for policy in ('v2', 'weighted', 'corroborated', 'conservative', 'action_backed'):
                    self.assertEqual(result[policy], '动作/冒险', policy)
