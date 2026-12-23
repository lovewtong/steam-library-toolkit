"""Explain RPG support per language. Never assign a production genre or transfer evidence."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import play_relations as relations, relation_links
else:
    import play_relations as relations
    import relation_links


prior = relations.prior
LANGS = prior.LANGS
FLAGS = ('element', 'added', 'head', 'character', 'skill', 'other', 'gear', 'effect', 'optional')
ACTIVITIES = frozenset(prior.LOOPS)
_BUILD = frozenset({'growth', 'build', 'choice'})
_ACTIONS = {'management', 'cards', 'strategy', 'puzzle', 'shooting', 'survival'}
_NOT_HEAD = re.compile(r'\b(?:blend|mixture|mix|combines?|combining|featuring|elements? of|touch of)\b'
                       r'|融合|混合|结合|融入|带有', re.I)


def signals(text, prior_row, facts):
    """Distinguish 'X with RPG elements' from 'RPG with X elements'."""
    flags = set()
    mentions = [m for m in facts['declarations'] if m['kind'] != 'self']
    if len(mentions) != len(facts['declarations']):
        flags.add('head')
    if mentions:
        flags.add('element')
    if any(m['kind'] == 'added' for m in mentions):
        flags.add('added')
    seen = {m['mention'][1] for m in mentions}
    for start, end in prior_row['frames']:
        if end not in seen and not _NOT_HEAD.search(text[start:end]):
            flags.add('head')
    events = facts['events']
    kinds = {e['mechanism'] for e in events}
    if kinds & {'build', 'growth'} or 'choice' in prior_row['features']:
        flags.add('character')
    if 'choice' in kinds:
        flags.add('skill')
    if 'gear' in kinds:
        flags.add('gear')
    if kinds & _ACTIONS or ACTIVITIES.intersection(prior_row['features']):
        flags.add('other')
    if any(e['mechanism'] in _BUILD and (e['goal'] or e['result']) for e in events):
        flags.add('effect')
    if facts['optional']:
        flags.add('optional')
    return [x for x in FLAGS if x in flags]


def decide(baseline, scope, flags):
    """Deterministic replay from compact observations. No other language or labels needed."""
    if baseline not in ('C', 'S', 'N') or scope not in (baseline, 'C'):
        raise ValueError('Invalid original decision')
    if not isinstance(flags, list) or flags != [x for x in FLAGS if x in flags]:
        raise ValueError('Expected unique ordered gameplay signals')
    if 'added' in flags and 'element' not in flags:
        raise ValueError('Missing element evidence')
    if 'effect' in flags and not {'character', 'skill'}.intersection(flags):
        raise ValueError('Missing player action')
    direct = 'head' in flags
    conflict = 'element' in flags and scope == 'C'
    role = scope
    reason = 'prior_scope'
    if 'added' in flags:
        if baseline == 'C' and direct:
            reason = 'two_roles'
        else:
            role, reason = 'S', 'explicit_attachment'
    elif 'element' in flags and scope == 'N':
        role, reason = 'S', 'element_only'
    surface = role
    if role == 'N':
        if 'character' in flags and {'effect', 'gear', 'other', 'skill'}.intersection(flags):
            role, reason = 'S', 'character_in_activity'
        elif 'skill' in flags and {'gear', 'effect'}.intersection(flags):
            role, reason = 'S', 'linked_ability'
    cautions = []
    if conflict:
        cautions.append('conflicting_declarations')
    if 'optional' in flags:
        cautions.append('optional_path')
    if role == 'N':
        cautions.append('lack_of_evidence')
    elif role == 'S' and 'added' not in flags:
        cautions.append('indirect_secondary')
    elif role == 'C' and not direct:
        cautions.append('indirect_core')
    return dict(scope=scope, surface=surface, relation=role, reason=reason, cautions=cautions)


def reconcile(channels):
    """One queue per game. A disagreement never overwrites either proposal."""
    if channels.keys() != set(LANGS):
        raise ValueError('Both languages are required')
    votes = {x['relation'] for x in channels.values()}
    reasons = sorted({r for row in channels.values() for r in row['cautions']})
    if len(votes) > 1:
        reasons.append('language_disagreement')
    if 'conflicting_declarations' in reasons or 'indirect_secondary' in reasons:
        votes.update(('C', 'S'))
    return dict(candidates=sorted(votes - {'N'}), review=reasons, suggestion=None)


def analyze(pair):
    channels = {}
    for lang, row in prior.extract(pair).items():
        text = pair[lang][:relations.WINDOW]
        facts = relations.extract(text, lang)
        base = 'C' if 'explicit' in row['features'] else (
            'S' if set(row['features']) & {'hybrid', 'system'} else 'N')
        scope = prior.declaration_scope.scoped(base, row['frames'])
        bits = signals(text, row, facts)
        channels[lang] = dict(baseline=base, flags=bits, frames=row['frames'],
                              competing=row['competitors'], **facts, **decide(base, scope, bits))
    return dict(channels=channels, **reconcile(channels))


_REMOVED = re.compile(
    r'^(?:[ ,]*(?:are |is |were |was |have been |has been |now |all |completely |will be ){0,4}'
    r'(?:removed|gone|absent|disabled|cut|unavailable|missing)\b'
    r'|[ ,，]*(?:但|现|已|完全|全部|均|现已|已经|不再){0,5}(?:移除|去除|删除|取消|禁用|不存在|不再提供|不再支持))', re.I)


def explain(pair):
    """Resolve links after scoring, without promoting co-occurrence to causation."""
    result = analyze(pair)
    for lang, channel in result['channels'].items():
        text = pair[lang][:relations.WINDOW]
        channel['links'] = relation_links.trace(text, lang, channel['events'])
        # Extra review cue only. Do not revise the frozen study's predictions.
        if any(_REMOVED.match(text[item['evidence'][1]:]) for item in channel['declarations']):
            channel['cautions'].append('possible_removal')
            if 'possible_removal' not in result['review']:
                result['review'].append('possible_removal')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True, type=Path, help='Array of anonymous en/zh descriptions')
    args = p.parse_args()
    try:
        batch = prior.choices.prior.runtime.read_entry(args.input)
        if not isinstance(batch, list) or not batch:
            raise ValueError('Empty input')
        print(json.dumps([explain(pair) for pair in batch], indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, RecursionError):
        p.error('Check input length and supply anonymous bilingual descriptions only')


if __name__ == '__main__':
    main()
