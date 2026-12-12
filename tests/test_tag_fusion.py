"""Regression checks for selective conflict resolution and versioned review exports."""
from copy import deepcopy
import unittest

from steam_library_toolkit.classification import descriptions, tag_preview
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY


def queue(ids, short='', long='', *, current='动作/冒险', genres=('Action',), name='', age=0,
          source=None, override=None, version=tag_preview.RULE_VERSION):
    desc = descriptions.suggest(current, short, long, genres=genres, name=name)
    if desc['candidate']:
        desc['picker_primary'] = MAIN_TO_PRIMARY[desc['candidate']]
    item = {'appid': 1, 'table': {'main_category': current, 'primary_evidence': {}},
            'picker': {'evidence': {'fields': {'primary': {'source': source}}}},
            'applied_override': override, 'description_preview': desc}
    report = {'items': [item]}
    now = 1700000000
    observation = {'state': 'present', 'updated_at': now - age, 'tag_ids': ids}
    tag_preview.attach_tags(report, {1: observation}, read_at=now, version=version)
    tag_preview.validate_tag_report(report)
    return report


def preview(*args, **kwargs):
    return queue(*args, **kwargs)['items'][0]['tag_preview']


class FusionTests(unittest.TestCase):
    def test_specific_compatible_pair_restores_only_the_original_description_suggestion(self):
        cases = [
            ([1628, 5537, 5379, 1664], 'puzzle-platformer', '', {}, '休闲/益智', '平台'),
            ([5537, 1625], '平台解谜', '', {}, '休闲/益智', '平台'),
            ([9551, 11014], 'visual novel', '', {}, '独立/其他', '恋爱模拟'),
            ([3799, 9551], '視覺小說', '', {}, '独立/其他', '恋爱模拟'),
            ([21725, 14139, 17305], 'turn-based strategy', 'turn based tactics',
             {'current': 'RPG', 'genres': ('Strategy', 'RPG')}, '策略', 'RPG'),
            ([1741, 17305], '回合制策略', '回合制战术', {'genres': ('策略',)}, '策略', 'RPG'),
            ([1754, 353880], 'first-person shooter', 'looter shooter', {}, '射击', 'RPG'),
            ([353880, 4231], '第三人称射击', '第三人称射击', {}, '射击', 'RPG'),
        ]
        for ids, short, long, kwargs, expected, why in cases:
            with self.subTest(short=short):
                old = preview(ids, short, long, version=tag_preview.LEGACY_VERSION, **kwargs)
                self.assertEqual((old['decision'], old['candidate']), ('conflict', None))
                item = queue(ids, short, long, **kwargs)['items'][0]
                result = item['tag_preview']
                self.assertEqual(item['description_preview']['candidate'], expected)
                self.assertEqual((result['decision'], result['candidate'], result['picker_primary']),
                                 ('suggest', expected, MAIN_TO_PRIMARY[expected]))
                self.assertEqual((result['confidence'], result['basis']), ('medium', 'tags_and_description'))
                self.assertEqual(result['matches'], old['matches'])
                self.assertIn(why, result['reason'])

    def test_no_majority_or_guessing_from_a_partial_match(self):
        cases = [
            ([5537, 5379, 1663], 'puzzle platformer', ''),   # independent third class
            ([5537, 5379, 1646], 'puzzle platformer', ''),   # incompatible action within same class
            ([1664, 5379], 'puzzle platformer', ''),         # no specific tag
            ([1664, 5379, 19, 21, 492, 5537], 'puzzle platformer', ''),
            ([5537, 5379], 'puzzle game', ''),
            ([5537, 5379], 'puzzle platformer', 'a first-person shooter'),
            ([5537, 5379], '', 'puzzle platformer'),
            ([5537, 5379], '', ''),
            ([3799, 9551, 10235], 'visual novel', ''),
            ([3799, 9551], 'interactive movie', ''),
            ([3799, 1664], 'logic puzzles', 'logic puzzles'),
            ([14139, 21725], 'turn-based strategy', ''),
            ([14139, 21725, 4434], 'turn-based strategy', 'turn-based strategy'),
            ([14139, 21725], 'turn-based strategy', 'card game'),
            ([353880, 1754], 'fps', 'first-person shooter'),
            ([353880, 1754], '射击游戏', '射击游戏'),
            ([1663, 1754], 'first-person shooter', 'first-person shooter'),
        ]
        for ids, short, long in cases:
            with self.subTest(ids=ids, short=short, long=long):
                result = preview(ids, short, long, genres=('Action', 'Strategy', 'Casual'))
                self.assertEqual((result['decision'], result['candidate'], result['picker_primary']),
                                 ('conflict', None, None))
        item = queue([14139, 21725], 'turn-based strategy', 'turn-based strategy',
                     name='Turn-based strategy')['items'][0]
        self.assertEqual(item['description_preview']['confidence'], 'high')
        self.assertEqual(item['tag_preview']['decision'], 'conflict')

    def test_manual_protections_and_cache_age_take_precedence(self):
        args = ([9551, 3799], 'visual novel')
        for source in ('known_name', 'description_rules'):
            self.assertEqual(preview(*args, source=source)['decision'], 'conflict')
        self.assertEqual(preview(*args, override={'main_category': 'RPG'})['decision'], 'reviewed')
        self.assertEqual(preview(*args, current='独立/其他')['decision'], 'conflict')
        result = preview(*args, age=tag_preview.MAX_AGE + 1)
        self.assertEqual((result['state'], result['basis']), ('historical', 'description'))

    def test_replay_rejects_mixed_versions_and_loose_numeric_equality(self):
        report = queue([9551, 3799], 'visual novel')
        for change in (
            lambda s, t: s.update(rule_version='future'),
            lambda s, t: t.update(rule_version=tag_preview.LEGACY_VERSION),
            lambda s, t: (s.update(rule_version=tag_preview.LEGACY_VERSION),
                          t.update(rule_version=tag_preview.LEGACY_VERSION)),
            lambda s, t: t.update(reason='edited'),
            lambda s, t: t['matches'][0].update(rank=True),
            lambda s, t: t['matches'][0].update(rank=1.0),
            lambda s, t: t['matches'][0].update(tag_id=9551.0),
            lambda s, t: s.update(scope=True),
            lambda s, t: s['decisions'].update(suggest=True),
        ):
            modified = deepcopy(report)
            change(modified['tag_preview'], modified['items'][0]['tag_preview'])
            with self.assertRaises(ValueError):
                tag_preview.validate_tag_report(modified)
        with self.assertRaises(ValueError):
            tag_preview.attach_tags({'items': []}, {}, read_at=1, version='future')
