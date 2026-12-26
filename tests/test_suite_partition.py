"""Synthetic suites exercise selection without loading real research modules."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools import run_tests


class TestPartition(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tests = root / 'tests'
        self.tests.mkdir()
        self.manifest = self.tests / 'research_modules.txt'
        self.manifest.write_text('test_experiment\n', encoding='utf-8')
        self.sample = """import unittest
class Example(unittest.TestCase):
    def test_ok(self):
        pass
"""
        for name in ('test_product', 'test_experiment'):
            self.module(name, self.sample)
        (root / 'tools').mkdir()
        self.script = root / 'tools/run_tests.py'
        shutil.copyfile(run_tests.__file__, self.script)

    def module(self, name, body):
        (self.tests / f'{name}.py').write_text(body, encoding='utf-8')

    def invoke(self, group):
        return subprocess.run([sys.executable, '-I', '-B', self.script, group],
                              cwd=self.tests.parent, capture_output=True, text=True, timeout=20)

    def test_new_module_runs_with_product_and_stale_entries_fail(self):
        self.module('test_new', self.sample)
        self.assertEqual(run_tests.partition(self.tests), {
            'product': ['test_new', 'test_product'], 'research': ['test_experiment']})
        for invalid in ('', 'test_missing', '../../outside', 'test_experiment\ntest_experiment',
                        'test_product\ntest_experiment\ntest_new'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.manifest.write_text(invalid, encoding='utf-8')
                run_tests.partition(self.tests)

    def test_unhandled_test_layout_fails_instead_of_losing_cases(self):
        (self.tests / 'nested').mkdir()
        self.module('nested/test_extra', self.sample)
        with self.assertRaisesRegex(ValueError, 'Unsupported test path'):
            run_tests.partition(self.tests)

    def test_each_group_ignores_import_errors_in_the_other(self):
        for group, other in (('product', 'test_experiment'), ('research', 'test_product')):
            with self.subTest(group=group):
                self.module(other, 'raise RuntimeError("not selected")\n')
                result = self.invoke(group)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Ran 1 test', result.stderr)
                failed = self.invoke('verify')
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn('not selected', failed.stderr)
                self.module(other, self.sample)

    def test_cross_import_and_duplicate_case_ids_fail(self):
        self.module('test_experiment', 'from test_product import Example\n')
        for group, error in (('research', 'other group'), ('verify', 'duplicate=')):
            with self.subTest(group=group):
                result = self.invoke(group)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)

    def test_qualified_and_late_cross_imports_fail(self):
        for source in ('import tests.test_experiment\n' + self.sample,
                       self.sample.replace('pass', 'import test_experiment')):
            with self.subTest(source=source):
                self.module('test_product', source)
                result = self.invoke('product')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('other group', result.stderr)

    def test_product_cannot_depend_on_offline_research_code(self):
        package = self.tests.parent / 'research'
        package.mkdir()
        (package / '__init__.py').touch()
        self.module('test_product', self.sample.replace('pass', 'import research'))
        result = self.invoke('product')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('imported offline research code', result.stderr)

    def test_verify_checks_discovery_and_execution_propagates_failure(self):
        self.module('testhelpers', 'raise RuntimeError("outside test_*.py")\n')
        self.module('test_experiment', self.sample.replace('pass', 'self.fail("expected failure")'))
        verified = self.invoke('verify')
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn('Verified 2 unique test IDs', verified.stdout)
        failed = self.invoke('research')
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('expected failure', failed.stderr)
