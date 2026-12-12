"""Offline diagnostics only see saved decisions and explicitly designated development text."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import run_bundle
from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.storage.runs import manifest_path, publish_run
from tools import analyze_description_gaps as gaps


class DescriptionGapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / 'cache'
        self.source = self.root / 'original.json'
        self.target = self.root / 'enriched.json'
        self.split = self.root / 'cohorts.json'
        self.ids = list(range(900001, 900008))
        rows, audit = run_bundle('source', self.ids)
        for row in rows:
            row.update(name='PRIVATE TITLE', genres=['Action'])
        publish_run(self.source, rows, audit, overrides={})
        summaries = ['PRIVATE TEXT', 'not a puzzle game', '从前', 'alpha', 'beta', 'puzzle game', '']

        def respond(url, params, **kwargs):
            aid = params['appids']
            data = {'steam_appid': aid, 'type': 'game', 'genres': [{'description': 'Action'}],
                    'short_description': summaries[self.ids.index(aid)], 'about_the_game': ''}
            return Mock(status_code=200, json=Mock(return_value={str(aid): {'success': True, 'data': data}}))

        with patch('steam_library_toolkit.sources.store.get_response', side_effect=respond):
            enrich(self.source, self.target, cache_dir=self.cache, descriptions_only=True)
        self.groups = {'dev': self.ids[:2] + self.ids[5:], 'holdout': [900003],
                       'reserve': [900004], 'deferred': [900005]}
        self.split.write_text(json.dumps(self.groups), encoding='utf-8')
        self.digest = hashlib.sha256(self.split.read_bytes()).hexdigest()

    def profile(self):
        return gaps.analyze(self.target, cohorts=self.split, cache_dir=self.cache, cohorts_sha256=self.digest)

    def test_script_counts_are_independent_of_the_requested_locale(self):
        for text in ('a漢', '\U00020000', '\uf900'):
            self.assertEqual(gaps._script(text), 'contains_han')
        self.assertEqual(gaps._script('é'), 'latin_without_han')
        self.assertEqual(gaps._script('\u4dc0'), 'other')

    def test_metadata_only_separates_unavailable_and_suggestions_from_no_signal(self):
        with patch.object(gaps, '_read_cache', side_effect=AssertionError):
            result = gaps.analyze(manifest_path(self.target))
        self.assertEqual(result['queued'], 7)
        self.assertEqual(result['decisions'], {'no_signal': 5, 'suggest': 1, 'unavailable': 1})
        self.assertEqual(result['categories'], {'动作/冒险': 5})
        self.assertEqual(result['queued_categories'], {'动作/冒险': 7})
        self.assertEqual(result['genre_counts'], {1: 5})
        self.assertEqual(result['fields']['about_the_game']['states'], {'empty': 5})
        self.assertNotIn('development_text', result)
        with self.assertRaises(ValueError):
            gaps.analyze(self.target, cache_dir=self.cache)

    def test_development_only_no_text_export_no_refresh_or_file_changes(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        before = snapshot()
        with patch.object(gaps, '_read_cache', wraps=gaps._read_cache) as reader, \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            result = self.profile()
        self.assertEqual({c.args[1] for c in reader.call_args_list}, {900001, 900002})
        self.assertEqual(result['cohorts']['dev'], {'queued': 4, 'no_signal': 2})
        self.assertEqual(result['cohorts']['reserve'], {'queued': 1, 'no_signal': 1})
        profile = result['development_text']
        self.assertEqual(profile['reasons'], {'no_phrase': 1, 'context_filtered': 1})
        self.assertEqual(profile['scripts']['short_description'], {'latin_without_han': 2})
        self.assertEqual(profile['scripts']['about_the_game'], {'absent': 2})
        self.assertEqual(before, snapshot())
        output = io.StringIO()
        with redirect_stdout(output):
            gaps.main(['--input', str(self.target), '--cohorts', str(self.split),
                       '--cohorts-sha256', self.digest, '--cache-dir', str(self.cache)])
        self.assertEqual(json.loads(output.getvalue()), json.loads(json.dumps(result)))
        self.assertNotIn('PRIVATE', output.getvalue())
        self.assertNotIn('appid', output.getvalue().lower())
        self.assertNotIn('puzzle game', output.getvalue())

    def test_invalid_partition_fails_before_cache_reads(self):
        with patch.object(gaps, '_read_cache', side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, 'digest'):
                gaps.analyze(self.target, cohorts=self.split, cache_dir=self.cache)
            for group in ([True], [], [900001], ['900004'], [123], [900004, 900004]):
                with self.subTest(group=group), self.assertRaises(ValueError):
                    self.split.write_text(json.dumps({**self.groups, 'reserve': group}), encoding='utf-8')
                    gaps.analyze(self.target, cohorts=self.split, cache_dir=self.cache,
                                 cohorts_sha256=hashlib.sha256(self.split.read_bytes()).hexdigest())
            swapped = {**self.groups, 'reserve': self.groups['dev'], 'dev': self.groups['reserve']}
            self.split.write_text(json.dumps(swapped), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'digest'):
                self.profile()
            self.split.write_text(json.dumps(self.groups) + ' ', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'digest'):
                self.profile()

    def test_reject_unpaired_or_ambiguous_cache(self):
        path = self.cache / 'descriptions-v1' / '900001.json'
        original = path.read_bytes()
        for key, value in [('returned_appid', 900004), ('fetched_at', 1), ('requested_appid', True)]:
            path.write_text(json.dumps({**json.loads(original), key: value}), encoding='utf-8')
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.profile()
        for text in ('puzzle game', 'other text'):
            entry = json.loads(original)
            entry['details']['descriptions']['short_description']['text'] = text
            path.write_text(json.dumps(entry), encoding='utf-8')
            if text == 'other text':
                (self.cache / path.name).write_bytes(original)
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.profile()

    def test_preceding_rule_version_is_not_a_gap(self):
        older = self.root / 'legacy.json'
        with patch('steam_library_toolkit.classification.descriptions.RULE_VERSION', 'description-v1'), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            enrich(self.source, older, cache_dir=self.cache, descriptions_only=True)
        with patch.object(gaps, '_read_cache', side_effect=AssertionError):
            result = gaps.analyze(older, cohorts=self.split, cache_dir=self.cache, cohorts_sha256=self.digest)
        self.assertEqual(result['decisions'], {'version_mismatch': 7})
        self.assertEqual(result['development_text']['rows'], 0)

    def test_ordinary_cache_and_text_drift_without_new_hits(self):
        dedicated = self.cache / 'descriptions-v1' / '900001.json'
        ordinary = self.cache / dedicated.name
        before = self.profile()['development_text']
        dedicated.rename(ordinary)
        self.assertEqual(before, self.profile()['development_text'])
        record = json.loads(ordinary.read_bytes())
        record['details']['descriptions']['short_description']['text'] = '昨天'
        ordinary.write_text(json.dumps(record), encoding='utf-8')
        after = self.profile()['development_text']
        self.assertNotEqual(before['text_sha256'], after['text_sha256'])
        self.assertEqual(after['scripts']['short_description'], {'latin_without_han': 1, 'contains_han': 1})
        self.assertEqual(before['reasons'], after['reasons'])

    def test_aliased_cache_cannot_read_another_cohort(self):
        alias = self.cache / '900001.json'
        alias.hardlink_to(self.cache / 'descriptions-v1' / '900003.json')
        with patch.object(gaps, '_read_cache', side_effect=AssertionError), \
                self.assertRaisesRegex(ValueError, 'regular cache file'):
            self.profile()

    def test_no_partial_summary_after_switch_or_cli_error(self):
        original = gaps._profile
        def switched(*args):
            result = original(*args)
            pointer = manifest_path(self.target)
            pointer.write_bytes(pointer.read_bytes() + b' ')
            return result
        with patch.object(gaps, '_profile', side_effect=switched), self.assertRaisesRegex(ValueError, 'changed'):
            self.profile()
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            gaps.main(['--input', str(self.target), '--cache-dir', str(self.cache)])
        self.assertEqual(output.getvalue(), '')
