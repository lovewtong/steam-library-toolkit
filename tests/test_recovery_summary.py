"""Offline recovery hints for one explicitly selected collection attempt."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import sys
import unittest
from unittest.mock import patch

import test_collection_baseline as baseline
from steam_library_toolkit.cli import history
from steam_library_toolkit.sources.auth import AuthError
from steam_library_toolkit.storage.failures import diagnose
from steam_library_toolkit.storage.recovery import recovery_hint
from test_derived_corrections import correct
from test_steam_families import ACCOUNT, payload


class RecoverySummaryTests(unittest.TestCase):
    def setUp(self):
        self.case = baseline.CollectionBaselineTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.invoke(payload())

    def command(self, attempt, *, summary=True):
        before = self.case.pointer.read_bytes()
        args = ['history', 'diagnose', '--input', str(self.case.pointer), '--attempt', attempt]
        if summary:
            args.append('--summary')
        out = StringIO()
        with patch.object(sys, 'argv', args), redirect_stdout(out):
            history.main()
        self.assertEqual(self.case.pointer.read_bytes(), before)
        text = out.getvalue()
        for private in (str(self.case.output.parent), ACCOUNT, attempt, 'PRIVATE_RAW'):
            self.assertNotIn(private, text)
        return text

    def test_selected_family_failure_tracks_edits_but_not_recollection(self):
        attempt = self.case.failed_attempt()['run_id']
        report = diagnose(self.case.output, attempt)
        self.assertEqual(self.command(attempt, summary=False), json.dumps(report, ensure_ascii=False) + '\n')
        text = self.command(attempt)
        self.assertIn('同一采集基线', text)
        self.assertIn('FAMILY_SOURCE_FAILED', text)
        self.assertIn('家庭库', text)
        self.assertIn(recovery_hint(report), text)
        self.assertNotIn(report['baseline_run_id'], text)
        correct(self.case.output, 1, '策略')
        self.assertIn('本地校正或撤回', self.command(attempt))
        self.case.invoke(payload())
        old = self.command(attempt)
        self.assertIn('另一次采集', old)
        self.assertNotIn('同一采集基线', old)
        self.assertNotIn(recovery_hint(report), old)

    def test_offline_and_foreign_attempts_are_not_assigned_to_current_library(self):
        foreign = baseline.interrupted_family()
        foreign['steam_id'] = '76561198000000002'
        for data, expected in ((AuthError('NETWORK_UNAVAILABLE', 'PRIVATE_RAW'), '未确认账号身份'),
                               (foreign, '账号信息冲突')):
            record = self.case.failed_attempt(data, '--source', 'client')
            text = self.command(record['run_id'])
            self.assertIn(expected, text)
            self.assertIn('无法关联到当前库', text)
            self.assertNotIn('同一采集基线', text)
            self.assertNotIn(foreign['steam_id'], text)
            if isinstance(data, AuthError):
                self.assertIn('NO_USABLE_SOURCE', text)
                self.assertIn('网络', text)

    def test_unverified_record_exposes_no_free_form_fields_or_remediation(self):
        attempt = self.case.failed_attempt()['run_id']
        path = self.case.output.parent / '.games.failed-runs' / attempt / 'diagnostic.json'
        record = json.loads(path.read_bytes())
        record.update(stage='PRIVATE_RAW', error_code='PRIVATE_RAW', message=ACCOUNT)
        path.write_text(json.dumps(record), encoding='utf-8')
        text = self.command(attempt)
        self.assertIn('无法确认这次失败与当前库的关系', text)
        self.assertIn('COLLECTION_FAILED', text)
        self.assertNotIn('家庭库', text)

    def test_missing_diagnostic_has_a_fixed_error_and_no_path(self):
        attempt = '0123456789ab4def8123456789abcdef'
        err = StringIO()
        with self.assertRaises(SystemExit) as stopped, redirect_stderr(err):
            self.command(attempt)
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn('无法读取', err.getvalue())
        self.assertNotIn(str(self.case.output.parent), err.getvalue())
        self.assertNotIn(attempt, err.getvalue())
        self.assertFalse((self.case.output.parent / '.games.failed-runs').exists())

    def test_hints_use_fixed_text_and_do_not_relax_guards(self):
        for code, stage, phrase in (
                ('SUSPICIOUS_REMOVAL', 'comparison', '保护阈值'),
                ('FAMILY_SOURCE_FAILED', 'family', '家庭库'),
                ('HTTP_429', 'metadata', '限流'),
                ('NETWORK_UNAVAILABLE', 'sources', '网络'),
                ('NO_USABLE_SOURCE', 'membership', '数据源'),
                ('OUTPUT_BUSY', 'lock', '锁文件'),
                ('OUTPUT_CONFLICT', 'publish', '输出路径'),
                ('GENERATION_MISMATCH', 'publish', '当前指针'),
                ('COLLECTION_FAILED', 'publish', '磁盘空间'),
                ('PRIVATE_RAW', 'PRIVATE_RAW', '现有文件')):
            with self.subTest(code=code):
                hint = recovery_hint({'error_code': code, 'stage': stage, 'message': ACCOUNT})
                self.assertIn(phrase, hint)
                for private in ('PRIVATE_RAW', ACCOUNT, '--no-family', '--max-unexplained-removal-ratio',
                                '--allow-candidates', '--allow-candidate-membership'):
                    self.assertNotIn(private, hint)
