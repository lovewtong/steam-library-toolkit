"""The offline evaluation compares the same AppIDs even when a rule abstains."""
import copy
import io
import json
import unittest
from unittest.mock import patch

from steam_library_toolkit.classification.pipeline import classify_run
from steam_library_toolkit.classification.review_queue import review_queue
from steam_library_toolkit.sources.descriptions import parse_descriptions, record_descriptions
from steam_library_toolkit.web.view_model import normalized_games
from support import run_bundle
from tools.evaluate_description_preview import evaluate, main


def report(version):
    return {'kind': 'classification_review_queue',
            'description_preview': {'scope': 'full', 'advisory_only': True, 'rule_version': version},
            'items': [{'appid': i, 'table': {'main_category': 'RPG'},
                       'description_preview': {'decision': 'no_signal', 'confidence': 'none', 'candidate': None}}
                      for i in range(1, 7)]}


def versioned(data, version):
    result = copy.deepcopy(data)
    result['description_preview']['rule_version'] = version
    for item in result['items']:
        item['description_preview']['rule_version'] = version
    return result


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

    def test_only_adjacent_supported_versions_score_the_same_sample(self):
        expected = evaluate(self.old, self.new, self.a, self.b, self.sample)
        old = versioned(self.old, 'description-v2')
        new = versioned(self.new, 'description-v3')
        expected['versions'] = ['description-v2', 'description-v3']
        self.assertEqual(evaluate(old, new, self.a, self.b, self.sample), expected)
        for pair in ((self.old, new), (new, old), (old, old), (new, versioned(new, 'description-v4'))):
            with self.assertRaises(ValueError):
                evaluate(*pair, self.a, self.b, self.sample)
        for field, value in (('rule_version', 'description-v2'), ('decision', 'historical'),
                             ('source', 'store_api'), ('requested_language', 'english'), ('fields', {'x': 1})):
            changed = copy.deepcopy(new)
            changed['items'][3]['description_preview'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate(old, changed, self.a[:2], self.b[:2], self.sample[:2])

    def _with_inference(self):
        rows, audit = run_bundle('candidate', self.sample)
        metadata = audit['metadata'] = {'effective_fields': {}}
        for row in rows:
            i = row['appid']
            row['genres'] = ['RPG', 'Strategy']
            entry = dict(source='store_cache', fetched_at=1000, read_at=1100, identity_state='matched',
                         requested_appid=i, returned_appid=i, state='success')
            # AppID 2 has a high-confidence preview but no verified genre evidence.
            if i != 2:
                metadata['effective_fields'][str(i)] = {'genres': dict(entry, state='present')}
            text = 'Fixture' if i == 4 else '策略游戏'
            block = parse_descriptions(dict(short_description=text, about_the_game=text))
            record_descriptions(i, {'app_type': 'game', 'descriptions': block}, entry, metadata)

        def export(run):
            audit['run_id'] = run
            for row in rows:
                row['run_id'] = run
            table, games = classify_run(rows, {}, audit)
            queue = review_queue(rows, audit, table, normalized_games(games), {}, run, descriptions='full')
            return dict(queue, kind='classification_review_queue', run_id=run)

        new = export('candidate')
        old = versioned(new, 'description-v2')
        old['run_id'] = 'baseline'
        for row in old['items'][1:]:
            row['description_preview'].update(decision='no_signal', candidate=None, confidence='none', hits=[])
        audit['description_policy'] = 'description-v3'
        return old, new, export('separate')

    def test_applied_scores_actual_classes_with_the_original_denominators(self):
        old, new, actual = self._with_inference()
        actual['items'].reverse()
        result = evaluate(old, new, self.a, self.b, self.sample, applied=actual)
        applied = result.pop('applied')
        self.assertEqual(result, evaluate(old, new, self.a, self.b, self.sample))
        self.assertEqual(applied['applied'], 4)
        self.assertEqual(applied['preferred'], 3)
        self.assertEqual(applied['including_alternative'], 4)
        self.assertEqual(applied['vs_table'], {
            'changed': 2, 'improved': 1, 'regressed': 0, 'different_miss': 1, 'net': 1})
        self.assertEqual(applied['vs_baseline']['different_miss'], 1)
        self.assertEqual(applied['vs_candidate']['improved'], 1)
        subset = evaluate(old, new, self.a[:2], self.b[:2], self.sample[:2], applied=actual)
        self.assertEqual(subset['applied']['applied'], 1)
        self.assertEqual(subset['applied']['preferred'], 2)

    def test_applied_rejects_mixed_runs_and_invalid_changes_outside_sample(self):
        old, new, actual = self._with_inference()
        with self.assertRaises(ValueError):
            evaluate(self.old, self.new, self.a, self.b, self.sample, applied=actual)
        for change in (lambda r: r.update(run_id='candidate'),
                       lambda r: r['description_preview'].update(scope='short'),
                       lambda r: r['items'].pop(),
                       lambda r: r['items'].append(r['items'][0]),
                       lambda r: r['items'][5].update(name='Different game'),
                       lambda r: r['items'][5]['description_preview'].update(fetched_at=900),
                       lambda r: r['items'][5]['table'].update(main_category='模拟经营'),
                       lambda r: r['items'][5]['table']['primary_evidence'].update(source='genre_rules'),
                       lambda r: r['items'][5]['table']['primary_evidence'].update(description_source='store_api'),
                       lambda r: r['items'][5]['table']['primary_evidence'].update(hits=[]),
                       lambda r: r['items'][5]['table']['primary_evidence'].update(previous_category='其他'),
                       lambda r: r['items'][5]['picker']['analysis'].update(primary='其他'),
                       lambda r: r['items'][5]['picker']['evidence']['fields']['primary'].update(state='reviewed'),
                       lambda r: r['items'][3]['picker']['analysis'].update(primary='其他')):
            invalid = copy.deepcopy(actual)
            change(invalid)
            with self.assertRaises(ValueError):
                evaluate(old, new, self.a[:2], self.b[:2], self.sample[:2], applied=invalid)

    def test_applied_rejects_override_reviewed_and_lower_confidence_changes(self):
        for change in (lambda r: r.update(applied_override={'main_category': 'RPG'}),
                       lambda r: r['table']['primary_evidence'].update(state='reviewed'),
                       lambda r: r['picker']['evidence']['fields']['primary'].update(source='known_name'),
                       lambda r: r['picker']['evidence']['fields']['primary'].update(source='appid_override')):
            old, new, actual = self._with_inference()
            for data in (old, new, actual):
                change(data['items'][0])
            actual['items'][0]['table']['primary_evidence'].update(state='inferred')
            actual['items'][0]['picker']['evidence']['fields']['primary'].update(source='description_rules')
            with self.assertRaises(ValueError):
                evaluate(old, new, self.a, self.b, self.sample, applied=actual)
        old, new, actual = self._with_inference()
        new['items'][0]['description_preview']['confidence'] = 'medium'
        actual['items'][0]['table']['primary_evidence']['confidence'] = 'medium'
        with self.assertRaises(ValueError):
            evaluate(old, new, self.a, self.b, self.sample, applied=actual)

    def test_cli_keeps_reviewers_separate_and_reads_optional_export(self):
        old, new, actual = self._with_inference()
        data = dict(baseline=old, candidate=new, first=self.a, second=self.b, sample=self.sample, applied=actual)
        argv = [part for key in data for part in ('--' + key, key)]
        with patch('pathlib.Path.samefile', return_value=False), \
                patch('pathlib.Path.read_text', autospec=True, side_effect=lambda p, **kw: json.dumps(data[p.name])), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            main(argv)
            self.assertEqual(json.loads(output.getvalue())['applied']['applied'], 4)
        with patch('pathlib.Path.samefile', return_value=True), patch('sys.stderr', io.StringIO()), \
                self.assertRaises(SystemExit):
            main(argv)
