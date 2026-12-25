"""Description screening is a separate audit path, never a hard language claim."""
import unittest

from research.scripts import overlap_language as language


class LanguageScreenTests(unittest.TestCase):
    def test_short_or_weak_material_requires_inspection(self):
        self.assertEqual(language.counts('[title] [link] 240!'), [0, 0, 0])
        self.assertEqual(language.status(*language.counts('Find the exit.')), 'short')
        self.assertEqual(language.status(*language.counts('La aventura comienza en la oscuridad. ' * 8)), 'review')
        self.assertEqual(language.status(*language.counts('You can play the game with your friends. ' * 5)), 'supported')
        self.assertEqual(language.status(50, 3, 3), 'supported')
        self.assertEqual(language.status(51, 3, 3), 'review')
        self.assertEqual(language.status(50, 25, 1), 'review')
        # The Latin-letter screen accepted this English-interface Czech excerpt in P3-8.10.
        self.assertEqual(language.status(194, 11, 4), 'review')

    def test_inconsistent_word_counts_are_rejected(self):
        for item in ((-1, 0, 0), (10, True, 1), (10, 11, 3), (50, 0, 1), (90, 80, 0),
                     (90, 2, 3), (1000, 900, 800), (100, 4.0, 4)):
            with self.subTest(item=item), self.assertRaises(ValueError):
                language.status(*item)
