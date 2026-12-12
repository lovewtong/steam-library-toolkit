"""Exercise the offline tag comparison on a verified synthetic generation."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.sources.descriptions import parse_descriptions, record_descriptions
from steam_library_toolkit.storage.runs import publish_run
from steam_library_toolkit.web.server import PickerLibrary
from support import run_bundle
from tools.evaluate_tag_preview import evaluate, main


class TagEvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = list(range(4006600, 4006608))
        rows, audit = run_bundle('synthetic-review', ids + [4006608])
        now = 1700000000
        observations = {}
        for n, row in enumerate(rows):
            row.update(genres=['Action'], name='Private Turn-Based' if n == 7 else 'Private title')
            aid = row['appid']
            text = 'A first-person shooter' if n in (2, 3) else 'A game'
            block = parse_descriptions({'about_the_game': 'A card game'} if n in (6, 7)
                                       else {'short_description': text})
            source = dict(state='success', requested_appid=aid, returned_appid=aid,
                          identity_state='matched', source='store_api', fetched_at=now, read_at=now)
            record_descriptions(aid, {'app_type': 'game', 'descriptions': block},
                                source, audit.setdefault('metadata', {}))
            observations[aid] = ({'state': 'missing', 'tag_ids': [], 'updated_at': None} if n in (3, 4)
                                 else {'state': 'present', 'tag_ids': [1664 if n == 2 else 1663], 'updated_at': now})
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'fixture.json'
            publish_run(path, rows, audit, overrides={
                '4006608': {'main_category': '动作/冒险', 'reason': 'Already reviewed'}})
            cls.plain = build_review(path, descriptions='full')[0]
            cls.plain_web = PickerLibrary(path).read()
            appinfo = path.with_name('appinfo.vdf')
            with patch('steam_library_toolkit.classification.tag_preview.time') as clock, \
                    patch('steam_library_toolkit.classification.tag_preview.read_appinfo_tags',
                          return_value=observations):
                clock.time.return_value = now
                cls.review = build_review(path, appinfo=appinfo)[0]
                cls.web = PickerLibrary(path, appinfo=appinfo).read()
        cls.sample = ids[:-1]
        cls.first = [{'appid': i, 'confidence': 'high', 'label': '动作/冒险' if n == 4 else '射击'}
                     for n, i in enumerate(cls.sample)]
        cls.second = copy.deepcopy(cls.first)
        cls.second[5]['label'] = 'RPG'
        cls.second[6].update(label=None, confidence='low')

    def test_table_tags_only_in_full_offline_tag_export(self):
        self.assertEqual(self.review['summary']['not_queued'], 1)
        stripped = copy.deepcopy(self.review)
        del stripped['tag_preview']
        for item in stripped['items']:
            del item['tag_preview']
            del item['table']['tags']
        self.assertEqual(stripped, self.plain)
        web = copy.deepcopy(self.web)
        self.assertEqual(web['run'].pop('tag_preview'), self.review['tag_preview'])
        by_id = {item['appid']: item['tag_preview'] for item in self.review['items']}
        for game in web['games']:
            if int(game['appid']) in by_id:
                saved = by_id[int(game['appid'])]
                self.assertEqual(game.pop('tag_preview'), {k: v for k, v in saved.items() if k != 'tag_ids'})
        self.assertEqual(web, self.plain_web)

    def test_description_support_cannot_supply_its_own_table_tags(self):
        bad = copy.deepcopy(self.review)
        guard, suggestion = bad['items'][-2:]
        self.assertEqual([row['table']['tags'] for row in (guard, suggestion)], [[], ['回合制']])
        self.assertEqual(guard['description_preview']['decision'], 'guarded')
        self.assertEqual(suggestion['description_preview']['support'], ['about_the_game', 'tag:回合制'])
        # Both tag decisions are conflicts. Swapping the two description results
        # preserves every count and reference but fabricates support for one game.
        self.assertTrue(all(row['tag_preview']['decision'] == 'conflict' for row in (guard, suggestion)))
        before, after = guard['description_preview'], suggestion['description_preview']
        guard['description_preview'] = dict(after, reference=before['reference'])
        suggestion['description_preview'] = dict(before, reference=after['reference'])
        with self.assertRaises(ValueError):
            evaluate(bad, self.first, self.second, self.sample)

    def test_checks_queue_totals_reasons_priority_and_saved_inputs_even_outside_sample(self):
        for alter in (lambda r: r['summary'].update(games=8),
                      lambda r: r['summary'].update(not_queued=True),
                      lambda r: r['summary'].update(not_queued=-1, games=7),
                      lambda r: r['summary'].update(reason_counts={}),
                      lambda r: r['reason_labels'].clear(),
                      lambda r: r['items'][-1].update(reasons=['primary_unknown']),
                      lambda r: r['items'][-1].update(priority=1),
                      lambda r: r['items'][-1]['picker']['analysis'].update(primary='其他'),
                      lambda r: r['items'][-1]['table'].pop('tags'),
                      lambda r: r['items'][-1]['table'].update(tags=[]),
                      lambda r: r['items'][0]['table'].update(tags=''),
                      lambda r: r['items'][0]['table'].update(tags=[1]),
                      lambda r: r['items'][0]['table'].update(tags=['单人', '单人']),
                      lambda r: r['tag_preview'].update(advisory_only=1),
                      lambda r: r['description_preview']['suggestion_confidence'].update(low=True)):
            bad = copy.deepcopy(self.review)
            alter(bad)
            with self.assertRaises(ValueError):
                evaluate(bad, self.first, self.second, self.sample)

    def test_shared_first_choices_keep_abstentions_and_measure_change_from_description(self):
        result = evaluate(self.review, self.first, self.second[::-1], self.sample[::-1])
        self.assertEqual([result[k] for k in ('assigned', 'scored', 'disagree', 'insufficient')], [7, 5, 1, 1])
        self.assertEqual(result['vs_baseline'], {'changed': 3, 'improved': 2, 'regressed': 1,
                                                 'different_miss': 0, 'net': 1})
        policies = result['metrics']['policies']
        self.assertEqual([policies[k]['correct'] for k in ('table', 'baseline', 'candidate')], [1, 3, 4])
        self.assertEqual(policies['candidate']['changes']['net'], 3)
        self.assertEqual(policies['candidate']['decisions']['scored']['counts']['conflict'], 1)
        self.assertEqual(policies['candidate']['by_confidence']['low']['scored'], 2)

    def test_no_consensus_returns_null_metrics(self):
        low = [dict(row, confidence='low') for row in self.second]
        result = evaluate(self.review, self.first, low, self.sample)
        self.assertEqual((result['scored'], result['insufficient'], result['vs_baseline']['net']), (0, 7, 0))
        self.assertIsNone(result['metrics']['policies']['candidate']['accuracy'])
        json.dumps(result, allow_nan=False)

    def test_rejects_changed_versions_reports_and_out_of_sample_entries(self):
        for alter in (lambda r: r.update(kind='other'), lambda r: r.update(description_policy='description-v3'),
                      lambda r: r['summary'].update(queued=7),
                      lambda r: r['description_preview'].update(scope='short'),
                      lambda r: r['description_preview'].update(rule_version='description-v2'),
                      lambda r: r['description_preview'].update(decisions={}),
                      lambda r: r['items'][-1]['description_preview'].update(reference='wrong'),
                      lambda r: r['items'][-1]['description_preview'].update(rule_version='description-v1'),
                      lambda r: r['items'][2]['description_preview'].update(candidate='RPG',
                                                                           picker_primary='角色扮演 (RPG)'),
                      lambda r: r['items'][-1]['tag_preview'].update(candidate='RPG'),
                      lambda r: r['items'][-1]['tag_preview'].update(tag_ids=[]),
                      lambda r: r['items'][-1].update(appid=r['items'][0]['appid']),
                      lambda r: r['tag_preview'].update(rule_version='future'),
                      lambda r: r['tag_preview'].update(decisions={})):
            bad = copy.deepcopy(self.review)
            alter(bad)
            with self.assertRaises(ValueError):
                evaluate(bad, self.first, self.second, self.sample)

    def test_rejects_swapped_tag_observations_even_for_equivalent_predictions(self):
        bad = copy.deepcopy(self.review)
        first, second = bad['items'][:2]
        first['tag_preview'], second['tag_preview'] = second['tag_preview'], first['tag_preview']
        with self.assertRaisesRegex(ValueError, 'TAG_IDENTITY_MISMATCH'):
            evaluate(bad, self.first, self.second, self.sample)

    def test_rejects_unpaired_duplicate_and_unrecognized_labels(self):
        for sample in (self.sample[:-1], self.sample[:-1] + self.sample[:1], [True] + self.sample[1:]):
            with self.assertRaises(ValueError):
                evaluate(self.review, self.first, self.second, sample)
        for labels in (self.first[:-1], self.first + self.first[:1], [dict(self.first[0], label='?')] + self.first[1:]):
            with self.assertRaises(ValueError):
                evaluate(self.review, labels, self.second, self.sample)

    def test_cli_anonymous_output_and_distinct_reviewer_files(self):
        with tempfile.TemporaryDirectory() as root:
            argv = []
            for key in ('review', 'first', 'sample', 'second'):
                path = Path(root) / key
                path.write_text(json.dumps(getattr(self, key)), encoding='utf-8-sig')
                argv += ['--' + key, str(path)]
            with patch('sys.stdout', new_callable=io.StringIO) as out:
                main(argv)
            self.assertEqual(json.loads(out.getvalue())['scored'], 5)
            for private in ('Private title', '4006600', '1700000000', 'appid', 'reference', 'synthetic-review',
                            'tag_ids', 'source_manifest_sha256', root):
                self.assertNotIn(private, out.getvalue())
            with patch('sys.stderr', new_callable=io.StringIO) as err:
                with self.assertRaises(SystemExit):
                    main(argv[:-1] + [str(Path(root) / 'first')])
                duplicate = '{"kind":"other",' + json.dumps(self.review)[1:]
                (Path(root) / 'review').write_text(duplicate, encoding='utf-8')
                with self.assertRaises(SystemExit):
                    main(argv)
                self.assertNotIn(root, err.getvalue())
