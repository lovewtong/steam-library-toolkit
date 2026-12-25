"""Run product or offline research tests without importing the other suite."""
import argparse
from collections import Counter
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / 'tests'


def partition(directory):
    """Only reviewed research modules opt out of the default product group."""
    modules = set()
    for path in directory.rglob('test_*.py'):
        if path.parent != directory or not path.stem.isidentifier() or not path.is_file():
            raise ValueError(f'Unsupported test path: {path.relative_to(directory)}')
        modules.add(path.stem)
    entries = (directory / 'research_modules.txt').read_text(encoding='utf-8').splitlines()
    research = set(entries)
    if len(entries) != len(research):
        raise ValueError('Duplicate entry in research_modules.txt')
    if research - modules:
        raise ValueError(f'Unknown research modules: {sorted(research - modules)}')
    if not research or modules == research:
        raise ValueError('Both test groups must contain modules')
    return {'product': sorted(modules - research), 'research': sorted(research)}


def case_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from case_ids(item)
        else:
            yield item.id()


def verify(groups):
    """Check the full discovery contract without running test methods twice."""
    loader = unittest.TestLoader()
    split = Counter()
    for group, modules in groups.items():
        suite = loader.loadTestsFromNames(modules)
        ids = Counter(case_ids(suite))
        if not ids:
            raise ValueError(f'No tests in {group}')
        split.update(ids)
        print(f'{group}: {len(modules)} modules, {suite.countTestCases()} tests')
    full = Counter(case_ids(loader.discover(str(TESTS), pattern='test_*.py')))
    if loader.errors:
        raise ValueError('\n'.join(loader.errors))
    duplicates = [name for name, count in split.items() if count != 1]
    if split != full or duplicates:
        raise ValueError(f'Test ID mismatch: missing={full - split}, extra={split - full}, duplicate={duplicates}')
    print(f'Verified {len(full)} unique test IDs against unittest discovery.')


def check_imports(group, other):
    if group == 'product' and 'research' in sys.modules:
        raise ValueError('Product tests imported offline research code')
    leaked = [name for name in other if name in sys.modules or f'tests.{name}' in sys.modules]
    if leaked:
        raise ValueError(f'{group} imported tests from the other group: {leaked}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('group', choices=('product', 'research', 'verify'))
    args = parser.parse_args()
    # Match unittest discover -s tests, including imports of support and sibling tests.
    sys.path[:0] = [str(TESTS), str(ROOT)]
    groups = partition(TESTS)
    if args.group == 'verify':
        verify(groups)
        return 0
    modules = groups[args.group]
    suite = unittest.TestLoader().loadTestsFromNames(modules)
    if not suite.countTestCases():
        raise ValueError(f'No tests in {args.group}')
    other = groups['research' if args.group == 'product' else 'product']
    check_imports(args.group, other)
    print(f'{args.group}: {len(modules)} modules, {suite.countTestCases()} tests', flush=True)
    result = unittest.TextTestRunner().run(suite)
    check_imports(args.group, other)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
