"""Exact Chinese verb boundaries. Optional taggers are injected, never downloaded."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research.scripts import player_verbs as pv, benchmark_player_verbs as b, verb_review


ROOT = Path(__file__).resolve().parents[1]


def snippets(*texts):
    return [dict(lang='zh', text=t) for t in texts]


def answer(panel, votes):
    rows = [dict(index=j, vote=votes[i]) for j, i in enumerate(panel['order'])]
    return dict(panel['deck'], rows=rows)


class ChineseActions(unittest.TestCase):
    def test_negation_characters_in_objects_and_locations(self):
        for text, word in [('你与别人交换道具', '交换'), ('你与别的玩家交换道具', '交换'),
                           ('你把不锈钢板放入背包', '放入'), ('你在不远处收集木材', '收集'),
                           ('你向别处投掷石头', '投掷'), ('你在级别较高时打开大门', '打开')]:
            with self.subTest(text=text):
                self.assertEqual(text[slice(*pv.rules(text)[0]['span'])], word)

    def test_without_relations(self):
        for text, verb in [('你将陷阱拆下来。', '拆下来'), ('你从门口冲出去。', '冲出去'),
                           ('你可以搭一座桥。', '搭'), ('玩家把兽皮缝在斗篷里。', '缝'),
                           ('你用铁锤敲响铜钟。', '敲响'), ('你会游泳。', '游泳'),
                           ('你把敌人击倒来保护村民。', '击倒'), ('你向敌人射击。', '射击'),
                           ('你将石块捡起来。', '捡起来'), ('玩家可以在地图上拾取装备。', '拾取')]:
            with self.subTest(text=text):
                a = text.index(verb)
                self.assertEqual(pv.rules(text)[0]['span'], [a, a+len(verb)])

    def test_explicit_subject_and_no_continuation_leak(self):
        for text in ('你绝不使用钥匙来打开大门。', '敌人攻破城门，然后打开宝箱。',
                     '你既不能挖矿，也不能钓鱼。', '你已经无法再打开这扇门。',
                     '玩家的队友击败敌人。', '你收集木材，但该功能已取消。',
                     '村民使用钥匙打开宝箱。', '敌人就会收集木材来修建城墙。'):
            with self.subTest(text=text):
                self.assertEqual(pv.rules(text), [])
        self.assertEqual(pv.rules('敌人攻破城门，然后你打开宝箱。')[0]['span'], [10, 12])
        self.assertEqual(len(pv.rules('你按下开关后，敌人就会打开宝箱来获得奖励。')), 1)

    def test_unicode_and_repeated_predicates(self):
        text = '🧭你收集木材，然后你收集石料。'
        r = pv.inspect(snippets(text))['rows'][0]
        self.assertEqual([v['span'] for v in r['proposals']], [[2, 4], [10, 12]])
        self.assertEqual(r['proposals'][0]['actor'], [1, 2])
        self.assertEqual(r['picks']['rules'], [2, 4])
        self.assertNotIn('text', r)

    def test_tagged_nonactions_and_boundary_precedence(self):
        for text in ('你不应打开大门。', '你不能打开大门。', '你无法打开大门。'):
            result = pv.inspect(snippets(text), {'pos': lambda t: [[3, 5]]})['rows'][0]
            self.assertEqual(result['picks']['with_pos'], ['N'])
        result = pv.inspect(snippets('你捡起来。'), {'pos': lambda t: [[1, 2]]})['rows'][0]
        self.assertEqual(result['picks']['pos'], [1, 2])
        self.assertEqual(result['picks']['with_pos'], [1, 4])
        self.assertNotIn('pos', pv.inspect(snippets('你捡起来。'))['rows'][0]['picks'])

    def test_pos_fallback_respects_single_character_negation(self):
        for text, spans in (('你不收集木材。', [[2, 4]]), ('你别打开门。', [[2, 4]]),
                            ('你用钥匙别打开宝箱。', [[5, 7]]),
                            ('你请别使用钥匙打开宝箱。', [[3, 5], [7, 9]])):
            with self.subTest(text=text):
                r = pv.inspect(snippets(text), {'pos': lambda t: spans})['rows'][0]
                self.assertEqual(r['proposals'], [])
                self.assertEqual(r['comparisons']['pos'], [])
                self.assertEqual(r['picks']['with_pos'], ['N'])
        for text in ('你分别收集木材和石料。', '你不断收集木材。'):
            self.assertEqual(pv._segmented(text, [[3, 5]])[0]['span'], [3, 5])

    def test_stop_characters_do_not_hide_lexical_verbs(self):
        for text, span in (('你使用钥匙打开宝箱。', [1, 3]), ('你对抗敌人。', [1, 3]),
                           ('你对付怪物。', [1, 3]), ('你不得不使用钥匙。', [4, 6])):
            with self.subTest(text=text):
                r = pv.inspect(snippets(text), {'pos': lambda t: [span]})['rows'][0]
                self.assertEqual(r['proposals'][0]['origin'], 'lexicon')
                for method in ('rules', 'pos', 'with_pos'):
                    self.assertEqual(r['picks'][method], span)
        for text in ('你使敌人眩晕。', '你对敌人微笑。'):
            self.assertEqual(pv.rules(text), [])
            self.assertEqual(pv._segmented(text, [[1, 2]]), [])

    def test_mask_before_optional_tagger_and_never_send_source(self):
        seen = []
        data = pv.inspect(snippets('你收集木材。AppID=1234567'), {'test': lambda t: seen.append(t) or []})
        self.assertNotIn('1234567', seen[0])
        self.assertNotIn('木材', str(data))
        self.assertFalse(data['production_enabled'])
        for invalid in ([], snippets('字'*361), [dict(lang='en', text='Hello')], [dict(lang='zh', text='收集', id=7)]):
            with self.assertRaises(ValueError):
                pv.inspect(invalid)

    def test_direct_cli_from_private_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            data = subprocess.check_output([sys.executable, str(ROOT/'research/scripts/player_verbs.py'), '--input',
                                            str(ROOT/'examples/id2-verbs.json')], cwd=folder)
            self.assertEqual(json.loads(data)['rows'][0]['picks']['rules'], [5, 6])
            f = Path(folder)/'null.json'
            f.write_text('null', encoding='utf8')
            for flags in (['--archive-ids', str(f)], ['--a', str(f)], ['--jieba']):
                r = subprocess.run([sys.executable, str(ROOT/'research/scripts/benchmark_player_verbs.py'), *flags],
                                   cwd=folder, capture_output=True)
                self.assertEqual(r.returncode, 2)


class ChineseActionScores(unittest.TestCase):
    def test_frozen_cohorts(self):
        r = b.run(draws=25)
        first, second = r['overall'], r['replication']
        self.assertFalse(r['production_enabled'] or r['human_verified'] or r['provenance']['archive_verified'])
        self.assertEqual(r['provenance']['verified_exclusions'], 1361)
        self.assertEqual(r['provenance']['replication_exclusions'], 1541)
        self.assertEqual([first[k] for k in ('total', 'positives', 'negatives', 'outside')], [180, 92, 83, 35])
        self.assertEqual([second[k] for k in ('total', 'positives', 'negatives', 'outside')], [150, 79, 58, 39])
        self.assertEqual(first['methods']['rules']['outside_hits'], 4)
        self.assertEqual(second['methods']['jieba']['outside_hits'], 10)
        self.assertEqual(second['paired']['method'], 'jieba')
        self.assertEqual(r['paired']['method'], 'rules')
        self.assertEqual(r['no_event']['methods']['rules']['hits'], 28)
        self.assertEqual(r['contrast']['methods']['rules']['complete'], 11)
        self.assertEqual(r['contrast']['methods']['rules']['reviewed_complete'], 12)
        self.assertEqual(r['contrast']['changed_references'], 3)
        self.assertFalse(r['gates']['precision'] or second['gates']['precision'])
        for results in (first, second):
            for m in results['methods'].values():
                self.assertEqual(m['hits']+m['false_on_negative']+m['boundary_errors']+m['different'], m['predicted'])

    def test_exact_means_exact(self):
        rows = [b._row(1, 7, dict(test=[1, 2]), [[1, 3], [1, 3]], [False, False]),
                b._row(2, 7, dict(test=[1, 2]), [[1, 3], [1, 2]], [False, True]),
                b._row(3, 7, dict(test=[1, 2]), [['N'], ['N']], [None, None])]
        r = b.summarize(rows, ['test'])
        self.assertEqual(r['unresolved'], 1)
        result = r['methods']['test']
        self.assertEqual(result['boundary_errors'], 1)
        self.assertEqual(result['unverified'], 1)
        self.assertEqual(result['false_on_negative'], 1)
        self.assertEqual(result['hits'], 0)
        self.assertEqual(result['precision'], 0)

    def test_no_silent_mixed_votes_or_duplicate_game(self):
        for span in ([True, 2], [0, 13], [2, 2], [0, 18], None, ['?']):
            with self.assertRaises(ValueError):
                b._check(span, 15)
        with self.assertRaises(ValueError):
            b._row(1, 3, dict(test=['N']), [[1, 2], [1, 2]], [False, True])
        with self.assertRaises(ValueError):
            b.paired([dict(id=1), dict(id=1)])
        with self.assertRaises(ValueError):
            b.samples(list(range(1, 825)))

    def test_consistent_candidate_replay(self):
        item = next(r for r in b._load('frozen')['rows'] if r[5])
        b._audit(item)
        changed = deepcopy(item)
        changed[4]['rules'] = ['N']
        with self.assertRaises(ValueError):
            b._audit(changed)
        changed = deepcopy(item)
        changed[5].append(changed[5][0])
        with self.assertRaises(ValueError):
            b._audit(changed)

    def test_contrast_replay_checks_origin_and_later_candidates(self):
        rows = b._load('contrast')['rows']
        data = snippets(*(r[k] for r in rows for k in ('base', 'variant', 'negative')))
        for change in ('origin', 'extra'):
            report = pv.inspect(data)
            candidates = report['rows'][0]['proposals']
            if change == 'origin':
                candidates[0]['origin'] = 'slot'
            else:
                candidates.append(dict(span=[6, 7], origin='single'))
            with self.subTest(change=change), patch.object(pv, 'inspect', return_value=report):
                with self.assertRaisesRegex(ValueError, 'Contrast replay changed'):
                    b.contrast()

    def test_no_partial_credit_for_missing_answers(self):
        data = snippets('你收集木材。', '你收集石料。')
        panels = verb_review.panels(data)
        a = answer(panels['A'], [[1, 3], [1, 3]])
        right = answer(panels['B'], [[1, 3], None])
        self.assertIsNone(b.compare(data, a)['evaluation'])
        result = b.compare(data, a, right)
        self.assertEqual(result['panel']['agreed'], 1)
        self.assertEqual(result['evaluation']['total'], 2)
        self.assertEqual(result['evaluation']['unresolved'], 1)
        self.assertEqual(result['evaluation']['methods']['rules']['unverified'], 1)
        with self.assertRaises(ValueError):
            b.compare(data, a, a)
