"""Check the P3-8.11 exclusion set using only pre-existing public fixtures."""
import hashlib
import json
import unittest
from unittest.mock import Mock, patch

from research.scripts import overlap_history as history


def fixture(name):
    folder = (history.REVIEW_FIXTURES if name == 'store-tags' or name in history._REVIEWS
              else history.puzzle_sample.FIXTURE.parent)
    return json.loads((folder / f'classification-{name}.json').read_bytes())


def digest(ids):
    return hashlib.sha256(','.join(str(i) for i in sorted(ids)).encode()).hexdigest()


class OverlapHistoryTests(unittest.TestCase):
    def test_all_windows_and_reviews_including_unsampled_and_unavailable_ids(self):
        seen = {r['appid'] for r in fixture('store-tags')}
        for name in ('tag-holdout', 'fusion', 'calibration', 'core-gameplay', 'gameplay-roles',
                     'bilingual-actions', 'ablation'):
            for page in fixture(name)['windows'].values():
                seen.update(page if name == 'tag-holdout' else (item[0] for item in page))
        self.assertEqual(len(seen), 6053)
        puzzle = fixture('puzzle')
        windows = [aid for page in puzzle['windows'].values() for aid, _ in page]
        self.assertEqual((len(windows), len(set(windows)), len(set(windows) - seen)), (4506, 3883, 2308))
        seen.update(windows)
        reviews = history._review_ids()
        self.assertEqual((len(seen), len(reviews), len(reviews - seen)), (8361, 415, 305))
        excluded = history.excluded()
        self.assertEqual(excluded, seen | reviews)
        self.assertEqual(len(excluded), 8666)
        self.assertEqual(digest(excluded), '5c11f86955e268f1c69e4aabc2a1ddc3efcac90ad0570a397c9cd8d600ab1e6d')
        self.assertTrue({10, 1568880, 1294420, 1199030, 2719290} <= excluded)

    def test_historical_override_keys_and_supplemental_reviews_are_covered(self):
        # At ab261f0 these five reviewed games had no built-in override. Rebuild
        # the frozen apps keys and verify their hash independently of future edits.
        keys = history._review_ids() - {230410, 1199030, 1598780, 2719290, 3167020}
        self.assertEqual(len(keys), 410)
        self.assertEqual(digest(keys), '0896be825c40c08ebfc1b6bce1cb20481eec4bcd1b320dc8ea99a839cd58236d')
        excluded = history.excluded()
        self.assertTrue(keys <= excluded)
        for name in ('action-locales', 'ablation-locales', 'puzzle-locales'):
            self.assertTrue({aid for aid, *_ in fixture(name)['ratings']} <= excluded)
        self.assertTrue({aid for aid, _ in fixture('puzzle-development')['records']} <= excluded)
        self.assertTrue({row['appid'] for row in fixture('bilingual-actions')['development']} <= excluded)

    def test_puzzle_hash_accepts_crlf_but_rejects_changed_bytes(self):
        raw = history.puzzle_sample.FIXTURE.read_bytes().replace(b'\r\n', b'\n')
        with patch.object(history.puzzle_sample, 'FIXTURE') as path:
            path.read_bytes.return_value = raw.replace(b'\n', b'\r\n')
            self.assertEqual(len(history.excluded()), 8666)
            path.read_bytes.return_value = raw + b' '
            with self.assertRaises(ValueError):
                history.excluded()

    def test_invalid_duplicate_or_replaced_review_ids_fail_closed(self):
        data = fixture('batch-01')
        original = history.REVIEW_FIXTURES
        first = Mock()
        with patch.object(history, 'REVIEW_FIXTURES') as paths:
            def lookup(name):
                return first if name == 'classification-batch-01.json' else original / name

            paths.__truediv__.side_effect = lookup
            first.read_bytes.return_value = b'{"samples": [], ' + json.dumps(data).encode()[1:]
            with self.assertRaises(ValueError):
                history.excluded()
            for aid in (True, 0, -1, 2**32, '7670', 7670., None, 8850, 10):
                data['samples'][0]['appid'] = aid
                first.read_bytes.return_value = json.dumps(data).encode()
                with self.subTest(aid=aid), self.assertRaises(ValueError):
                    history.excluded()

    def test_final_membership_is_pinned_even_when_size_is_unchanged(self):
        prior = history.puzzle_sample.excluded()
        prior.remove(60)
        prior.add(4294967295)
        with patch.object(history.puzzle_sample, 'excluded', return_value=prior):
            with self.assertRaises(ValueError):
                history.excluded()
