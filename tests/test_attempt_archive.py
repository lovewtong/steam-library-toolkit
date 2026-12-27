"""Only synthetic, isolated collection attempts. Never read a library or credentials."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli import history
from steam_library_toolkit.storage import attempts as log, attempt_archive as archive


class AttemptArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.library = self.home / 'source.json'
        self.folder = log.directory(self.library)
        self.folder.mkdir()
        self.file = self.home / 'attempts.jsonl'
        self.restored = self.home / 'restored'
        when = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        self.row = dict(version=1, run_id='0' * 12 + '40008000' + '0' * 12, scope='client_snapshot',
                        started_at=when, finished_at=when, duration_ms=0, stage='publish',
                        outcome='ok', target='current', error_code=None, post_publish_issue=False,
                        sources={'client_library': 'complete'})
        self.first = self.save(self.row)

    def save(self, row):
        path = self.folder / (row['run_id'] + '.json')
        path.write_text(json.dumps(row, indent=2), encoding='utf-8')
        return path

    def cli(self, *args):
        out = StringIO()
        with patch.object(sys, 'argv', ['history', *map(str, args)]), redirect_stdout(out):
            history.main()
        return out.getvalue() if '--summary' in args else json.loads(out.getvalue())

    def test_preview_archive_query_restore_and_read_without_library(self):
        previous = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
        self.save(dict(self.row, run_id='1' + self.row['run_id'][1:], started_at=previous, finished_at=previous,
                       stage='sources', outcome='failed', target='not_reached', sources={}, error_code='HTTP_TIMEOUT'))
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        create = ('archive-attempts', '--input', self.home / 'source.current.json', '--to', self.file)
        self.assertEqual(self.cli(*create)['state'], 'preview')
        self.assertFalse(self.file.exists())
        result = self.cli(*create, '--apply')
        self.assertEqual(result['state'], 'archived')
        self.assertEqual(result['archive']['records'], 2)
        self.assertNotIn(b'source.json', self.file.read_bytes())
        query = ('verify-attempts', '--input', self.file)
        short = self.cli(*query)
        self.assertEqual(short['archive'], result['archive'])
        self.assertEqual(short['integrity'], 'sha256_match')
        self.assertEqual(short['samples'], [self.row])
        self.assertIn('摘要不证明', self.cli(*query, '--summary'))
        long = self.cli(*query, '--days', '60', '--limit', '1')
        self.assertEqual(len(long['samples']), 1)
        self.assertEqual(long['by_scope']['client_snapshot']['current_rate'], 0.5)
        self.assertEqual(long['errors'], {'HTTP_TIMEOUT': 1})
        restore = ('restore-attempts', '--input', self.file, '--to', self.restored)
        self.assertEqual(self.cli(*restore)['state'], 'preview')
        self.assertFalse(self.restored.exists())
        result = self.cli(*restore, '--apply')
        target = self.restored / 'games.json'
        self.assertEqual(result['library_input'], str(target))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.restored.iterdir()), [log.directory(target)])
        restored = self.cli('attempts', '--input', target, '--days', 60, '--limit', 1)
        for key in ('counts', 'by_scope', 'errors', 'samples'):
            self.assertEqual(restored[key], long[key])
        self.assertEqual({p: p.read_bytes() for p in self.folder.iterdir()}, before)

    def test_independent_scan_and_record_limits(self):
        self.save(dict(self.row, run_id='1' + self.row['run_id'][1:]))
        self.assertGreaterEqual(archive.MAX_RECORDS, 4097)
        with patch.object(log, 'MAX_FILES', 1):
            self.assertEqual(log.attempts(self.library)['state'], 'limit_exceeded')
            archive.archive_attempts(self.library, self.file, apply=True)
            self.assertEqual(archive.verify_attempts(self.file)['counts']['ok'], 2)
        with patch.object(archive, 'MAX_RECORDS', 1), self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.home / 'copy')
        with patch.object(archive, 'MAX_RECORDS', 1), self.assertRaises(ValueError):
            archive.verify_attempts(self.file)
        for days, limit in [(0, 1), (366, 1), (1, 101)]:
            with self.assertRaises(ValueError):
                archive.verify_attempts(self.file, days=days, limit=limit)

    def test_apply_must_be_explicit(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli('archive-attempts', '--input', self.library, '--to', self.file, '--a')
        self.assertFalse(self.file.exists())
        archive.archive_attempts(self.library, self.file, apply=True)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            self.cli('restore-attempts', '--input', self.file, '--to', self.restored, '--appl')
        self.assertFalse(self.restored.exists())

    def test_summary_reserves_zero_and_full_percent_for_exact_endpoints(self):
        report = log.attempts(self.library)
        for n, total, expected in ((0, 4096, '0.0%'), (1, 4096, '<0.1%'), (1, 1000, '0.1%'),
                                   (999, 1000, '99.9%'), (4095, 4096, '>99.9%'), (4096, 4096, '100.0%')):
            with self.subTest(n=n, total=total):
                report['counts'].update(ok=n, failed=total - n)
                report['by_scope']['client_snapshot'].update(current=n, eligible=total, current_rate=n / total)
                text = '\n'.join(history.attempts_summary(report))
                self.assertIn(f'{n}/{total}（{expected}，', text)

    def test_never_accept_incomplete_sensitive_or_invalid_records_even_if_rehashed(self):
        unfinished = dict(outcome='unfinished', stage='lock', target='not_reached', duration_ms=None,
                          finished_at=None, sources={})
        for changes in (unfinished, dict(token='PRIVATE'), dict(sources={'PRIVATE': 'complete'}),
                        dict(finished_at='2999-01-01T00:00:00+00:00'), dict(version=True)):
            row = dict(self.row, **changes)
            self.save(row)
            with self.assertRaises(ValueError):
                archive.archive_attempts(self.library, self.file, apply=True)
            self.assertFalse(self.file.exists())
            self.file.write_bytes(archive._line(archive._header([row])) + archive._line(row))
            with self.assertRaises(ValueError):
                archive.restore_attempts(self.file, self.restored, apply=True)
            self.assertFalse(self.restored.exists())
            self.file.unlink()
        self.first.write_bytes(b' ' * (log.MAX_BYTES + 1))
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file)
        self.save(self.row)
        (self.folder / 'unrelated.tmp').touch()
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file)

    def test_corruption_duplicate_and_oversized_lines(self):
        archive.archive_attempts(self.library, self.file, apply=True)
        raw = self.file.read_bytes()
        pair = [self.row, self.row]
        for payload in (raw.replace(b'"duration_ms":0', b'"duration_ms":1'), raw[:-1],
                        raw.replace(b'"version":1', b'"version":1,"version":1'),
                        archive._line(archive._header(pair)) + archive._line(self.row) * 2,
                        raw + b' ' * (log.MAX_BYTES + 1), raw + b'\n'):
            self.file.write_bytes(payload)
            with self.assertRaises(ValueError):
                archive.verify_attempts(self.file)

    def test_preexisting_or_reserved_destinations(self):
        for target in (self.library, self.folder / 'stray', self.home / 'source.audit.json',
                       self.home / 'x.current.json', self.home / 'x.collect.lock', self.home / '.x.runs',
                       self.home / '.x.failed-runs', self.home / '.x.attempts', self.home / 'missing' / 'name'):
            with self.subTest(name=target.name), self.assertRaises(ValueError):
                archive.archive_attempts(self.library, target, apply=True)
            self.assertFalse(target.exists())
        archive.archive_attempts(self.library, self.file, apply=True)
        raw = self.file.read_bytes()
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file, apply=True)
        self.assertEqual(self.file.read_bytes(), raw)
        self.restored.mkdir()
        for target in (self.restored, self.folder / 'stray', self.home / 'x.current.json'):
            with self.assertRaises(ValueError):
                archive.restore_attempts(self.file, target, apply=True)
        self.assertFalse(list(self.restored.iterdir()))

    def test_hard_links_and_junctions(self):
        alias = self.home / 'alias'
        alias.hardlink_to(self.first)
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file)
        alias.unlink()
        archive.archive_attempts(self.library, self.file, apply=True)
        alias.hardlink_to(self.file)
        with self.assertRaises(ValueError):
            archive.verify_attempts(self.file)
        with patch.object(Path, 'is_junction', lambda p: p == self.home):
            with self.assertRaises(ValueError):
                archive.archive_attempts(self.library, self.restored)

    def test_current_and_candidate_inputs_protect_each_others_exports_before_creation(self):
        candidate = self.home / 'source.candidates.json'
        log.directory(candidate).mkdir()
        (log.directory(candidate) / self.first.name).write_bytes(self.first.read_bytes())
        for source in (self.library, candidate, self.home / 'source.current.json',
                       self.home / 'source.candidates.current.json'):
            for name in ('source.candidates.audit.json', 'SOURCE.Candidates.AUDIT.JSON', 'source.CANDIDATES.JSON',
                         'Source.AUDIT.JSON', 'SOURCE.json', 'source.snapshot.JSON', 'Source.Candidates.snapshot.JSON',
                         'source.CURRENT.JSON', 'source.candidates.current.JSON', 'source.CANDIDATES.COLLECT.LOCK'):
                target = self.home / name
                with self.subTest(source=source.name, name=name), self.assertRaises(ValueError):
                    archive.archive_attempts(source, target, apply=True)
                self.assertFalse(target.exists())

    def test_symlinks(self):
        alias = self.home / 'alias'
        try:
            alias.symlink_to(self.folder, target_is_directory=True)
        except OSError:
            self.skipTest('Symlink creation unavailable')
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, alias / 'stray', apply=True)
        elsewhere = self.home / 'outside'
        self.first.rename(elsewhere)
        self.first.symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file, apply=True)
        self.assertFalse(self.file.exists())

    def test_changed_source_and_late_destination_conflict(self):
        real = archive._load

        def changed(*args):
            result = real(*args)
            self.save(dict(self.row, duration_ms=1))
            return result

        with patch.object(archive, '_load', changed), self.assertRaises(ValueError):
            archive.archive_attempts(self.library, self.file, apply=True)
        self.assertFalse(self.file.exists())

        def occupied(*args):
            result = real(*args)
            self.file.write_bytes(b'other')
            return result

        with patch.object(archive, '_load', occupied), self.assertRaises(OSError):
            archive.archive_attempts(self.library, self.file, apply=True)
        self.assertEqual(self.file.read_bytes(), b'other')
        self.assertEqual(set(self.home.iterdir()), {self.file, self.folder})

    def test_restore_rechecks_staged_records_and_source(self):
        archive.archive_attempts(self.library, self.file, apply=True)
        real = archive._snapshot

        def changed(*args):
            result = real(*args)
            self.file.write_bytes(b'corrupt')
            return result

        with patch.object(archive, '_snapshot', return_value=([], [])), self.assertRaises(ValueError):
            archive.restore_attempts(self.file, self.restored, apply=True)
        self.assertFalse(self.restored.exists())
        with patch.object(archive, '_snapshot', changed), self.assertRaises(ValueError):
            archive.restore_attempts(self.file, self.restored, apply=True)
        self.assertFalse(self.restored.exists())
