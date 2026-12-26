"""The dual-language experiment is a read-only, paired research benchmark."""
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_bilingual as bench, bilingual_inference as cli, bilingual_model as model


def scores(c):
    return [int(k == c) for k in model.CLASSES]


def inputs(choices='RRRR'):
    evidence = {}
    for lang, (a, b) in zip(model.LANGUAGES, (choices[:2], choices[2:]), strict=True):
        values = {k: scores('A') for k in model.HEADS}
        values.update(mini_983=scores(a), e5_983=scores(b))
        evidence[lang] = dict(scores=values, cues=[])
    return evidence


class BilingualDecisions(TestCase):
    def test_four_votes_not_seven_heads(self):
        for original in model.CLASSES:
            for new in model.CLASSES:
                r = model.decide(original, False, inputs('?' + new * 3))
                self.assertEqual(r['votes'], {new: 3, '?': 1})
                self.assertEqual(r['labels']['vote'], new)
                self.assertIsNone(r['suggestion'])

    def test_veto_and_ties(self):
        for orig, locked in (('A', True), ('-', False), ('-', True)):
            r = model.decide(orig, locked, inputs())
            self.assertEqual(set(r['labels'].values()), {orig})
            self.assertFalse(r['eligible'])
        r = model.decide('P', False, inputs('ARAR'))
        self.assertEqual(r['choices']['en']['blend'], '?')
        self.assertEqual(r['labels']['en_blend'], 'P')
        self.assertEqual(r['winner'], '?')
        self.assertEqual(r['labels']['vote'], 'P')

    def test_sport_requires_action_vote_and_no_management(self):
        for votes, hints, target in [('DAAT', ['ball'], 'D'), ('DAAT', [], 'P'),
                                     ('DAAA', ['ball'], 'A'), ('TAAT', ['circuit'], 'P')]:
            ev = inputs(votes)
            ev['en']['cues'] = hints
            self.assertEqual(model.decide('P', False, ev)['labels']['sport'], target)
            ev['zh']['cues'] = ['management']
            r = model.decide('P', False, ev)
            self.assertEqual(r['labels']['sport'], r['labels']['vote'])
            self.assertFalse(r['sport'])

    def test_activity_boundaries(self):
        for text, key in [('Drive on a racing circuit.', 'circuit'), ('赛车漂移过弯。', 'circuit'),
                          ('Kick the soccer ball.', 'ball'), ('在足球场上射门。', 'ball')]:
            self.assertEqual(model.cues(text), [key])
        for text in ('A golf story. Swing between trees.', 'A football Kickstarter project.',
                     'In this football story you tackle complex themes.',
                     'Racing against time to solve a puzzle.', 'No need to drive a race car.',
                     '可选足球小游戏中射门', '在篮球场散步。点击投篮。', '并非赛车漂移'):
            self.assertEqual(model.cues(text), [], text)
        for text in ('Manage a football club without limits. Watch players score goals in football.',
                     '管理足球俱乐部无需付费。足球明星射门。'):
            self.assertIn('management', model.cues(text))

    def test_malformed_or_contaminated_evidence(self):
        for lang, value in [('en', dict(label='A')), ('zh', dict(cues=['fake'])),
                            ('en', dict(cues=['ball', 'ball'])), ('zh', dict(scores={}))]:
            ev = inputs()
            ev[lang].update(value)
            with self.assertRaises(ValueError):
                model.decide('A', False, ev)
        for x in (True, float('nan'), float('inf'), -101):
            ev = inputs()
            ev['en']['scores']['mini_854'][0] = x
            with self.assertRaises(ValueError):
                model.decide('A', False, ev)


class Replay(TestCase):
    def test_readers_never_opened_for_review(self):
        read = bench._read

        def blind(part):
            self.assertNotIn('assessment', part)
            return read(part)

        with patch.object(bench, '_read', side_effect=blind):
            rows = bench.predict()
            for view in bench.VIEWS:
                queue = bench.review(rows, view)
                self.assertTrue(queue)
                if view == 'reverse':
                    votes = [q['rpg_votes'] for q in queue]
                    self.assertEqual(votes, sorted(votes, reverse=True))
                for q in queue:
                    row = rows[q['appid']]
                    self.assertFalse(row['related'])
                    self.assertTrue(row['result']['eligible'])
                    self.assertIsNone(q['suggestion'])
                    if view != 'all':
                        self.assertIn(view, q['flags'])
                    if view == 'reverse':
                        self.assertNotEqual(q['current'], 'R')

    def test_attrition_by_source(self):
        rows = bench.predict()
        counts = bench.sampling(rows)
        self.assertEqual(sum(c['sampled'] for c in counts.values()), 130)
        self.assertEqual(sum(c['included'] + c['related'] for c in counts.values()), len(rows))
        self.assertEqual(counts['targeted']['included'], 22)
        sample = bench._read('sampling')
        for data in (sample + [sample[0]], sample[1:],
                     [[*sample[0][:-1], 'en_no_english'], *sample[1:]]):
            with patch.object(bench, '_read', return_value=data):
                with self.assertRaises(ValueError):
                    bench.sampling(rows)

    def test_identity_and_binding(self):
        base = bench.old.model.risk.previous.prior.previous.BASE
        with patch.object(base.sample, '_read', return_value=({'source': 'other'}, bench.DIGESTS['assessment'])):
            with self.assertRaises(ValueError):
                bench._read('assessment')
        rows = bench.predict()
        refs = bench.assess(rows)
        with patch.object(bench, '_read', return_value=list(reversed(refs.items()))):
            with self.assertRaises(ValueError):
                bench.assess(rows)
        row = bench._read('holdout')[0]
        history = bench.old._read('holdout')[0][0]
        for invalid in ([row, row], [[history, *row[1:]]]):
            with patch.object(bench, '_read', return_value=invalid):
                with self.assertRaises(ValueError):
                    bench.predict()

    def test_uncertainty_is_never_a_correct_agreement(self):
        rows = {1: dict(result=model.decide('P', False, inputs('????')), related=False)}
        m = bench.measure(rows, {1: 'R'})['heads']['blend']
        self.assertEqual((m['n'], m['ties'], m['same'], m['other_miss']), (1, 1, 0, 1))
        self.assertIsNone(bench.measure(rows, {1: '?'})['heads']['blend']['en']['macro_f1'])
        for refs in ({}, {1: 'Z'}):
            with self.assertRaises(ValueError):
                bench.measure(rows, refs)
        rows[1]['related'] = True
        with self.assertRaises(ValueError):
            bench.measure(rows, {1: 'P'})

    def test_review_is_not_a_relaxed_decision(self):
        rows = {1: dict(result=model.decide('A', False, inputs('RSRT')), related=False),
                2: dict(result=model.decide('A', False, inputs()), related=False),
                3: dict(result=model.decide('R', False, inputs()), related=False),
                4: dict(result=model.decide('T', True, inputs()), related=False)}
        m = bench.measure(rows, {1: 'R', 2: '?', 3: 'R', 4: 'A'})
        self.assertEqual(m['reverse_review']['2'], dict(queued=2, rpg=1, other=0, unknown=1))
        self.assertEqual(m['policies']['vote']['reverse']['fn'], 1)
        self.assertEqual(m['policies']['vote']['reverse']['changed_unresolved'], 1)

    def test_paired_conservation_and_risk(self):
        panels = bench.report()['panels']
        self.assertEqual(set(panels), set(bench.GROUPS))
        for group, panel in panels.items():
            for m in [panel['consensus'], *panel['readers'].values()]:
                retain = m['policies']['retain']['hits']
                for a in m['policies'].values():
                    self.assertEqual(a['hits'] - retain, a['gains'] - a['losses'])
                    self.assertLessEqual(a['unknown'], m['rows'] - m['known'])
                    reverse = a['reverse']
                    self.assertEqual(sum(reverse[k] for k in ('tp', 'fp', 'tn', 'fn')), reverse['known'])
                    self.assertEqual(reverse['known'] + reverse['unresolved'], reverse['eligible'])
                q = m['reverse_review']['3']
                rev = m['policies']['vote']['reverse']
                self.assertEqual((q['rpg'], q['other'], q['unknown']),
                                 (rev['tp'], rev['fp'], rev['changed_unresolved']))
                for h in m['heads'].values():
                    self.assertEqual(h['n'], m['known'])
                    self.assertEqual(h['same'], h['both_correct'] + h['same_wrong'])
                    self.assertEqual(h['same'] + h['en_only'] + h['zh_only'] + h['other_miss'], h['n'])
                    for lang in model.LANGUAGES:
                        self.assertEqual(h[lang]['hits'], h['both_correct'] + h[lang + '_only'])
                        for base in ('english_854', 'english_983'):
                            changes = h[lang]['vs_' + base]
                            self.assertEqual(h[lang]['hits'] - m['heads'][base][lang]['hits'],
                                             changes['gains'] - changes['losses'])


class LocalInference(TestCase):
    entry = dict(current='A', protected=False, en='Play   a game of tennis.',
                 zh='操控球员在网球场上发球，在对手回击前选择落点。击球得分并赢得锦标赛。')

    def test_input_contract_preserves_subword_boundaries(self):
        self.assertEqual(cli.parse(self.entry)['en'], self.entry['en'])
        self.assertEqual(len(cli.parse(dict(self.entry, en='word' * 300))['en']), 900)
        for kwargs in (dict(appid=1), dict(protected=1), dict(zh='english' * 15), dict(en=None)):
            with self.assertRaises(ValueError):
                cli.parse(dict(self.entry, **kwargs))

    def test_manifest_and_private_errors(self):
        pins = cli.manifest()
        self.assertEqual(set(pins), {f'{name}/{f}' for name in model.ENCODERS
                                    for f in ('model.onnx', 'tokenizer.json', '854.npy', '983.npy')})
        with patch.object(Path, 'read_bytes', return_value=b'bad'):
            with self.assertRaises(ValueError):
                cli.load_head(Path('.'), 'mini')
        stderr = StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit):
            cli.main(['--input', 'PRIVATE_MISSING_PATH', '--models', '.'])
        self.assertNotIn('PRIVATE_MISSING_PATH', stderr.getvalue())

    def test_local_predictions_use_same_policy_without_model_dependencies(self):
        def fake(root, name):
            return lambda t: {name + '_' + n: scores('D') for n in ('854', '983')}

        with patch.object(cli, 'load_head', side_effect=fake):
            entry = deepcopy(self.entry)
            self.assertEqual(cli.inspect_local(entry, Path('.'))['labels']['vote'], 'D')
            entry['protected'] = True
            self.assertEqual(cli.inspect_local(entry, Path('.'))['labels']['vote'], 'A')
