"""The offline evaluation compares the same AppIDs even when a rule abstains."""
import copy
import unittest

from tools.evaluate_description_preview import evaluate


def report(version):
    return {'kind': 'classification_review_queue',
            'description_preview': {'scope': 'full', 'advisory_only': True, 'rule_version': version},
            'items': [{'appid': i, 'table': {'main_category': 'RPG'},
                       'description_preview': {'decision': 'no_signal', 'confidence': 'none', 'candidate': None}}
                      for i in range(1, 7)]}


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.old = report('description-v1')
        self.new = report('description-v2')
        self.sample = list(range(1, 7))
        self.a = [{'appid': i, 'label': label, 'confidence': 'high'} for i, label in enumerate(
            ['策略', 'RPG', '射击', 'RPG', 'RPG', 'RPG'], 1)]
        self.a[2]['alternative'] = '策略'
        self.b = copy.deepcopy(self.a)
        self.b[4]['label'] = '策略'
        self.b[5]['confidence'] = 'low'
        for i in (0, 1, 2, 4, 5):
            self.new['items'][i]['description_preview'] = {
                'decision': 'suggest', 'candidate': '策略', 'confidence': 'high', 'picker_primary': '策略/模拟'}
        self.old['items'][0]['description_preview'] = self.new['items'][0]['description_preview'].copy()
        for report_data in (self.old, self.new):
            for item in report_data['items']:
                item['description_preview'].update(
                    rule_version=report_data['description_preview']['rule_version'],
                    reference=f"https://store.steampowered.com/app/{item['appid']}/",
                    identity_state='matched', source='store_cache', requested_language='schinese',
                    fetched_at=1000, fields={})

    def test_pairing_abstentions_and_confidence_use_distinct_denominators(self):
        result = evaluate(self.old, self.new, self.a, self.b[::-1], self.sample)
        self.assertEqual([result[k] for k in ('assigned', 'scored', 'disagree', 'insufficient')], [6, 4, 1, 1])
        self.assertEqual(result['candidate']['suggestions'], 5)
        self.assertEqual(result['candidate']['preferred'], 2)
        self.assertEqual(result['candidate']['including_alternative'], 3)
        self.assertEqual(result['confidence']['high'], {
            'vs_baseline': {'changed': 2, 'improved': 0, 'regressed': 1, 'different_miss': 1, 'net': -1},
            'suggestions': 5, 'changed': 3, 'improved': 1, 'regressed': 1, 'different_miss': 1, 'net': 0})
        self.assertEqual(result['vs_baseline']['net'], -1)
        self.b[2]['alternative'] = '其他'
        self.assertEqual(evaluate(self.old, self.new, self.a, self.b, self.sample)['candidate']['including_alternative'], 2)

    def test_identical_unavailability_stays_in_denominator_but_mixed_eligibility_fails(self):
        for status in ('unavailable', 'historical', 'reviewed'):
            with self.subTest(status=status):
                before = copy.deepcopy(self.old)
                after = copy.deepcopy(self.new)
                before['items'][3]['description_preview']['decision'] = status
                with self.assertRaises(ValueError):
                    evaluate(before, after, self.a, self.b, self.sample)
                after['items'][3]['description_preview']['decision'] = status
                self.assertEqual(evaluate(before, after, self.a, self.b, self.sample)['scored'], 4)

    def test_reject_duplicates_missing_ids_and_mixed_exports(self):
        for rows in (self.a[:-1], self.a + self.a[:1], [dict(self.a[0], appid=True)] + self.a[1:]):
            with self.assertRaises(ValueError):
                evaluate(self.old, self.new, rows, self.b, self.sample)
        with self.assertRaises(ValueError):
            evaluate(self.old, self.new, self.a[:-1], self.b[:-1], self.sample)
        with self.assertRaises(ValueError):
            evaluate(self.new, self.old, self.a, self.b, self.sample)
        for change in (lambda r: r['description_preview'].update(scope='short'),
                       lambda r: r['items'][0]['description_preview'].update(fetched_at=900),
                       lambda r: r['items'][0]['description_preview'].update(rule_version='description-v1'),
                       lambda r: r['items'][0]['table'].update(main_category='射击'),
                       lambda r: r['items'][0]['description_preview'].update(decision='version_mismatch'),
                       lambda r: r['items'][0]['description_preview'].update(confidence='none')):
            example = copy.deepcopy(self.new)
            change(example)
            with self.assertRaises(ValueError):
                evaluate(self.old, example, self.a, self.b, self.sample)
