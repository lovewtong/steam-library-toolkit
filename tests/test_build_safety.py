"""Safety of incremental builds, with all filesystem mutations isolated."""
from pathlib import Path
import runpy
import tempfile
import unittest

prepare = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/build_safety.py'))['prepare_package_build']


class BuildSafetyTests(unittest.TestCase):
    def test_rebuild_removes_only_the_bounded_package_target(self):
        with tempfile.TemporaryDirectory() as name:
            source = Path(name)
            stale = source / 'build/lib/steam_library_toolkit/resources/stale.local.json'
            stale.parent.mkdir(parents=True)
            stale.write_text('private synthetic marker')
            other = source / 'build/lib/another_package'
            other.mkdir()
            (other / 'keep.txt').write_text('keep')
            prepare(source, 'build/lib')
            self.assertFalse(stale.parent.parent.exists())
            self.assertEqual((other / 'keep.txt').read_text(), 'keep')

    def test_custom_populated_build_and_source_tree_are_never_removed(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / 'source'
            source.mkdir()
            for build_lib in (root / 'external', source / 'src'):
                target = build_lib / 'steam_library_toolkit'
                target.mkdir(parents=True)
                marker = target / 'keep.txt'
                marker.write_text('keep')
                with self.subTest(build_lib=build_lib), self.assertRaisesRegex(ValueError, 'BUILD_OUTPUT_UNSAFE'):
                    prepare(source, build_lib)
                self.assertEqual(marker.read_text(), 'keep')

    def test_empty_custom_build_target_is_supported_without_deleting_parent(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source, destination = root / 'source', root / 'custom'
            source.mkdir()
            destination.mkdir()
            prepare(source, destination)
            self.assertTrue(destination.is_dir())

    def test_build_directory_symlink_cannot_redirect_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source, external = root / 'source', root / 'external'
            source.mkdir()
            external.mkdir()
            marker = external / 'keep.txt'
            marker.write_text('keep')
            try:
                (source / 'build').symlink_to(external, target_is_directory=True)
            except OSError:
                self.skipTest('Creating symlinks requires privileges on this platform')
            with self.assertRaisesRegex(ValueError, 'BUILD_OUTPUT_UNSAFE'):
                prepare(source, source / 'build/lib')
            self.assertEqual(marker.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
