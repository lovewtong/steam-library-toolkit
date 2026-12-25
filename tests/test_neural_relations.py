"""No downloads. Opt in to the integration check with two local model paths."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research.scripts import neural_relations as nr


PAIR = dict(en='Build a deck and play cards. ' * 34, zh='建造防御塔并保护村庄。' * 90)


class NeuralRelationsTests(unittest.TestCase):
    def test_frozen_prompts(self):
        self.assertEqual((nr.WINDOW, nr.CLASSES, nr.ENCODERS), (900, 'CSN', ('mini', 'e5')))
        digest = hashlib.sha256(json.dumps(nr.HYPOTHESES, sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, '26a87d728b58312adbaa6a8d9014ab9cf3d2bbef8dcfe08123a556bfc4ff63d8')

    def test_rejects_metadata_before_loading_optional_dependencies(self):
        for bad in (None, [], {'en': 'only one'}, dict(PAIR, title='private'), dict(PAIR, appid=1),
                    dict(PAIR, tags=[]), dict(PAIR, zh=None), dict(PAIR, en=' ' * 900 + 'tail')):
            with self.subTest(bad=type(bad)), patch.object(nr, 'load_method') as load:
                with self.assertRaises(ValueError):
                    nr.score_panel({0: bad}, models=Path('.'))
                load.assert_not_called()
        with self.assertRaises(ValueError):
            nr.score_panel({0: PAIR})
        with self.assertRaises(ValueError):
            nr.load_method('unknown', Path('.'))
        with self.assertRaises(ValueError):
            nr.entailment.load(Path('.'), {})

    def test_slicing_is_independent_and_exact(self):
        expected = {k: t[:900] for k, t in PAIR.items()}
        self.assertEqual(nr.windows(PAIR), expected)
        self.assertEqual(nr.windows({k: v+'🧩' for k, v in expected.items()}), expected)
        self.assertEqual(nr.windows(dict(PAIR, en='new'))['zh'], expected['zh'])

    def test_token_boundary_rechecks_right_context(self):
        class Tokenizer:
            def encode(self, text, pair):
                # "abcd" uses more tokens in isolation. The prefix and hypothesis do not count.
                return SimpleNamespace(overflowing=text in ('Qabcdef', 'Qabcd'),
                                       offsets=[(0, 5), (0, 55)], sequence_ids=[0, 1])

        parts = list(nr._chunks('abcdef', Tokenizer(), prefix='Q', pair='hypothesis'))
        self.assertEqual(parts, ['abc', 'def'])
        self.assertEqual(''.join(parts), 'abcdef')

    def test_independent_scores_are_weighted_by_characters(self):
        def score(part):
            return dict(C0=1, C1=0, C2=0.5, S0=0, S1=0, S2=0, N0=float(part == 'b'))

        self.assertEqual(nr._aggregate(['aaa', 'b'], score), {'C': .5, 'S': 0, 'N': .25})

    def test_optional_roots_and_opaque_keys(self):
        def load(method, folder):
            def infer(entry):
                self.assertEqual(entry, nr.windows(PAIR))
                langs = ('en',) if method == 'nli' else ('en', 'zh')
                return {lang: dict(C=.5, S=.25, N=.1) for lang in langs}
            return infer

        with patch.object(nr, 'load_method', side_effect=load):
            both = nr.score_panel({'opaque': PAIR}, Path('models'), Path('nli'))['opaque']
            self.assertEqual(set(both['en']), {'mini', 'e5', 'nli'})
            self.assertEqual(set(both['zh']), {'mini', 'e5'})
            self.assertEqual(set(nr.score_panel({0: PAIR}, nli=Path('nli'))[0]), {'en'})
            with patch.object(nr.runtime, 'read_entry', return_value=PAIR), redirect_stdout(StringIO()) as out:
                nr.main(['--input', 'unused', '--models', 'models', '--nli', 'nli'])
            self.assertEqual(json.loads(out.getvalue()), both)
        with patch.object(nr.runtime, 'read_entry', return_value=dict(PAIR, title='hidden')):
            with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
                nr.main(['--input', 'unused', '--nli', 'nli'])
            self.assertNotIn('hidden', err.getvalue())

    @unittest.skipUnless(os.getenv('STEAM_RELATIONS_MODELS') and os.getenv('STEAM_RELATIONS_NLI'),
                         'requires local pinned model directories')
    def test_local_replay_and_channel_isolation(self):
        try:
            import numpy, onnxruntime, tokenizers  # noqa: F401
        except ImportError:
            self.skipTest('optional inference dependencies unavailable')
        entries = {'base': PAIR, 'trimmed': nr.windows(PAIR), 'other-en': dict(PAIR, en='A role-playing game.'),
                   'other-zh': dict(PAIR, zh='一款角色扮演游戏。')}
        results = nr.score_panel(entries, Path(os.environ['STEAM_RELATIONS_MODELS']),
                                 Path(os.environ['STEAM_RELATIONS_NLI']))
        self.assertEqual(results['base'], results['trimmed'])
        self.assertEqual(results['base']['en'], results['other-zh']['en'])
        self.assertEqual(results['base']['zh'], results['other-en']['zh'])
        self.assertNotEqual(results['base']['en'], results['other-en']['en'])
        self.assertNotEqual(results['base']['zh'], results['other-zh']['zh'])
        for lang, scores in results['base'].items():
            self.assertEqual(set(scores), {'mini', 'e5', 'nli'} if lang == 'en' else {'mini', 'e5'})
            for method, row in scores.items():
                self.assertEqual(set(row), set('CSN'))
                self.assertTrue(all((0 if method == 'nli' else -1) <= x <= 1 for x in row.values()))
