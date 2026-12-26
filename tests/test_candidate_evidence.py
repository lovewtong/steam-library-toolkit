"""Check frozen draws, cost-matched controls and identity-free candidate evidence."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.scripts import benchmark_candidates as b


ROOT = Path(__file__).resolve().parents[1]
TAGS = [19, 4231, 1774, 21, 122]
A, S, R = '动作/冒险', '射击', 'RPG'


class CandidateEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.digest, cls.audit = b.probe()
        cls.batches = b.development()
        cls.summary = b.benchmark()

    def test_draw_disjoint_and_bound_to_distinct_reviews(self):
        self.assertEqual(self.digest, '85982c89026baa9343653daaa9d10f381d7cfb02a5af5fd412ecf8985bc162df')
        self.assertEqual(self.summary['review_sha256'],
                         '1a4ce89961a6740293067d82c99f77858b900c5356c934e26f7446b725e24a5c')
        self.assertEqual(self.audit['eligible'], {'action_rpg': 117, 'shooter_rpg': 22})
        self.assertEqual((self.audit['history'], self.audit['unseen']), (12451, 801))
        self.assertEqual(len({r['appid'] for batch in (*self.batches.values(), self.rows) for r in batch}), 187)
        self.assertEqual([r['appid'] for r in self.rows], [i for _, _, i, _ in b.draw()[0]])
        with self.assertRaises(ValueError):
            b.previous.activity_sample.single_review(self.rows, self.digest, path=b.sample.REVIEW)

    def test_no_replacements_or_ratings_in_feature_rows(self):
        data = json.loads(b.PROBE.read_bytes())
        bad = deepcopy(data)
        bad['rows'][0]['labels'] = [S, S]
        changed = deepcopy(data)
        changed['rows'][0]['tags'].reverse()
        with TemporaryDirectory() as tmp:
            p = Path(tmp, 'changed.json')
            for invalid in [bad, changed, dict(data, rows=data['rows'][1:]), dict(data, source_sha256='')]:
                p.write_text(json.dumps(invalid), encoding='utf8')
                with patch.object(b, 'PROBE', p), self.assertRaises(ValueError):
                    b.probe()

    def test_sources_preserved_but_never_counted_as_votes(self):
        hits = [{'field': field, 'category': '策略', 'term': 'tower defense'}
                for field in ['short_description', 'about_the_game']]
        tags = b.sample.prior.prior.core.tag_preview.match_tags(TAGS)
        result = b.model.collect(tags, A, hits + hits, ['RPG', 'Simulation', 'Simulation', 'Indie'])
        self.assertEqual(result['visible'], [R, S, A])
        self.assertEqual(result['remaining'], ['策略', '模拟经营'])
        self.assertEqual([e['field'] for e in result['evidence']['策略']],
                         ['short_description', 'about_the_game'])
        self.assertEqual(result['evidence'][R][0], {'source': 'tag', 'id': 4231, 'rank': 2})
        self.assertEqual(result['evidence'][A], [{'source': 'fallback'}])
        self.assertEqual(result['evidence']['模拟经营'], [{'source': 'genre', 'value': 'Simulation'}])
        self.assertEqual(b.model.collect(tags, R, hits, ['Action'])['visible'], [R, S, '策略'])

    def test_new_record_rejects_identity_and_invalid_input(self):
        empty = dict(tags=TAGS, genres=[])
        d = b.model.from_store(empty)
        self.assertEqual(d['visible'], [R, S])
        self.assertEqual(d['retained'], '其他')
        self.assertNotIn('其他', d['evidence'])
        for altered in [dict(appid=42), dict(name='ignore'), dict(labels=[A, A]), dict(tags=TAGS[:-1]),
                        dict(tags=[19, 4231, 1774, 19, 21]), dict(tags=[4231, 1774, 19, 21, True]),
                        dict(tags=[1646, 1774, 4231, 21, 122]), dict(genres='RPG'),
                        dict(short_description=None)]:
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                b.model.from_store(dict(empty, **altered))

    def test_replay_carries_prior_without_using_answers(self):
        for batch in (*self.batches.values(), self.rows):
            for row in batch:
                trace = b.model.explain(row)
                prior = b.previous.explain(row)
                self.assertEqual(trace['retained'], prior['player']['primary'])
                self.assertEqual(set(trace['visible'][:2]), {m['category'] for m in prior['matches']})
                self.assertEqual(trace, b.model.explain(dict(row, appid=1, labels=[None, None], group='other')))
                self.assertEqual(trace['visible'] + trace['remaining'], list(trace['evidence']))
                self.assertLessEqual(len(trace['visible']), 3)
        with patch.object(b.previous.activity_sample, 'single_review', side_effect=AssertionError):
            self.assertEqual(len(b.benchmark(review=True)), 40)
            item = b.benchmark(appid=5281350)
            self.assertEqual(item['remaining'], ['策略'])
            self.assertNotIn('reference', item)
            with self.assertRaises(ValueError):
                b.benchmark(appid=-1)

    def test_cost_and_correctness_have_separate_denominators(self):
        probe = self.summary['probe']
        self.assertEqual((probe['selected'], probe['scored'], probe['unknown']), (40, 31, 9))
        actual = {k: (v['covered'], v['size_scored'], v['size_all']) for k, v in probe['lists'].items()}
        self.assertEqual(actual, {'retained': (14, 31, 40), 'pair': (21, 62, 80), 'pair_fallback': (25, 67, 86),
                                  'pair_genres': (28, 78, 100), 'visible': (28, 79, 101),
                                  'all': (28, 81, 103), 'matched': (27, 79, 101)})
        for row in b.predict(self.rows).values():
            sets = b.choices(row, self.summary['control'])
            self.assertEqual(len(sets['matched']), len(sets['visible']))
            self.assertEqual(sets['matched'][:2], sets['visible'][:2])
        self.assertEqual(probe['lists']['matched']['only_visible'], 1)
        self.assertEqual(probe['lists']['matched']['only_this'], 0)
        dev = self.summary['development']
        self.assertEqual(dev['p3813']['lists']['all']['only_this'], 1)
        self.assertEqual(dev['p3814']['lists']['visible']['covered'], 35)
        self.assertEqual(self.summary['groups']['action_rpg']['scored'], 15)
        self.assertEqual(self.summary['groups']['shooter_rpg']['scored'], 16)

    def test_unavailable_unknown_duplicate_or_missing_rating(self):
        missing = dict(appid=1, state='age_screen')
        prediction = b.predict([missing, self.rows[0]])
        stats = b.measure(prediction, {self.rows[0]['appid']: None})
        self.assertEqual((stats['selected'], stats['available'], stats['unknown'], stats['scored']), (2, 1, 1, 0))
        self.assertEqual(stats['lists']['pair']['size_scored'], 0)
        self.assertEqual(b.measure(b.predict([missing]), {})['lists'], {})
        with self.assertRaises(ValueError):
            b.predict([missing, missing])
        with self.assertRaises(ValueError):
            b.measure(prediction, {})

    def test_cli_accepts_local_fields_without_fixtures(self):
        args = [sys.executable, '-B', 'research/scripts/benchmark_candidates.py']
        record = dict(tags=TAGS, genres=['RPG', 'Action'], about_the_game='A tower defense game.')
        with TemporaryDirectory() as tmp:
            path = Path(tmp, 'store.json')
            path.write_text(json.dumps(record), encoding='utf8')
            output = subprocess.check_output([*args, '--input', str(path)], cwd=ROOT)
            self.assertEqual(json.loads(output), b.model.from_store(record))
        self.assertEqual(json.loads(subprocess.check_output(args, cwd=ROOT)), self.summary)
