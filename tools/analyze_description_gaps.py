"""Count unrecognized gameplay descriptions without publishing titles, AppIDs or text."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import stat
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from steam_library_toolkit.classification.descriptions import (
    RULE_VERSION, extract_hits, has_description_phrase,
)
from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.sources.descriptions import LIMITS
from steam_library_toolkit.sources.store import _read_cache


GROUPS = ('dev', 'holdout', 'reserve', 'deferred')


def _partition(path, appids, expected_hash):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected_hash is not None and expected_hash.lower() != digest:
        raise ValueError('Cohort digest mismatch')
    groups = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(groups, dict) or set(groups) != set(GROUPS):
        raise ValueError('Invalid cohorts')
    indexed = {}
    for group in GROUPS:
        if not isinstance(groups[group], list):
            raise ValueError('Expected an AppID list')
        for appid in groups[group]:
            if type(appid) is not int or appid not in appids or appid in indexed:
                raise ValueError('Invalid or repeated AppID')
            indexed[appid] = group
    if indexed.keys() != appids:
        raise ValueError('Cohorts do not cover the current queue')
    return indexed, digest


def _matching_text(cache, item):
    """Replay the saved observation. Never refresh or fall back to a different date."""
    appid = item['appid']
    preview = item['description_preview']
    matches = []
    for directory in (cache, cache / 'descriptions-v1'):
        path = directory / f'{appid}.json'
        if path.resolve() != path:
            raise ValueError('Unexpected cache path alias')
        try:
            meta = path.stat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError('Expected a private regular cache file')
        entry = _read_cache(path, appid)
        if not entry or entry['status'] != 'success' or entry['fetched_at'] != preview['fetched_at']:
            continue
        block = entry['details'].get('descriptions')
        if not block:
            continue
        states = {k: {s: v for s, v in block[k].items() if s != 'text'} for k in LIMITS}
        texts = {k: block[k].get('text', '') for k in LIMITS}
        if states != preview['fields'] or extract_hits(**texts) != preview['hits']:
            raise ValueError('Cached description does not reproduce saved evidence')
        matches.append(texts)
    if not matches or any(texts != matches[0] for texts in matches[1:]):
        raise ValueError('Missing or ambiguous cached description')
    return matches[0]


def _script(text):
    # A requested locale is not proof of the language of the response.
    if not text:
        return 'absent'
    latin = False
    for char in text:
        name = unicodedata.name(char, '')
        if name.startswith(('CJK UNIFIED IDEOGRAPH-', 'CJK COMPATIBILITY IDEOGRAPH-')):
            return 'contains_han'
        if char.isalpha() and name.startswith('LATIN '):
            latin = True
    return 'latin_without_han' if latin else 'other'


def _profile(items, cache):
    scripts = {k: Counter() for k in LIMITS}
    reasons = Counter()
    digest = hashlib.sha256()
    for item in items:
        texts = _matching_text(cache, item)
        # An audit records the evidence, not a hash of the original prose.
        # Pin the replay input so later diagnostics can detect text drift.
        digest.update(json.dumps([item['appid'], texts], sort_keys=True).encode('ascii'))
        for key, text in texts.items():
            scripts[key][_script(text)] += 1
        matched = any(has_description_phrase(text) for text in texts.values())
        reasons['context_filtered' if matched else 'no_phrase'] += 1
    return {'rows': len(items), 'scripts': scripts, 'reasons': reasons,
            'text_sha256': digest.hexdigest()}


def analyze(source, *, cohorts=None, cohorts_sha256=None, cache_dir=None):
    """Use a verified generation and restrict optional text analysis to the development group."""
    if cohorts is None and (cache_dir is not None or cohorts_sha256 is not None):
        raise ValueError('Explicit cohorts required')
    if cache_dir is not None and cohorts_sha256 is None:
        raise ValueError('Frozen cohort digest required for text analysis')
    report, pointer, before, _ = build_review(source, descriptions='full')
    summary = report['description_preview']
    rows = report['items']
    gaps = [row for row in rows if row['description_preview']['decision'] == 'no_signal']
    genre_counts = Counter()
    for row in gaps:
        genres = row['genres']
        if genres is not None and (not isinstance(genres, list) or not all(isinstance(g, str) for g in genres)):
            raise ValueError('Invalid genre list')
        genre_counts[len(genres or [])] += 1
    fields = {}
    for key in LIMITS:
        states = [row['description_preview']['fields'][key] for row in gaps]
        fields[key] = {'states': Counter(field['state'] for field in states),
                       'truncated': sum(field.get('truncated', False) for field in states)}
    result = {
        'rule_version': RULE_VERSION, 'scope': 'full',
        'source_manifest_sha256': report['source_manifest_sha256'],
        'queued': len(rows), 'decisions': summary['decisions'], 'no_signal': len(gaps),
        'queued_categories': Counter(row['table']['main_category'] for row in rows),
        'categories': Counter(row['table']['main_category'] for row in gaps),
        'genre_counts': genre_counts,
        'fields': fields,
    }
    if cohorts is not None:
        membership, digest = _partition(Path(cohorts), {row['appid'] for row in rows}, cohorts_sha256)
        counts = Counter(membership[row['appid']] for row in gaps)
        sizes = Counter(membership.values())
        result['cohorts_sha256'] = digest
        result['cohorts'] = {group: {'queued': sizes[group], 'no_signal': counts[group]} for group in GROUPS}
        if cache_dir is not None:
            dev = [row for row in gaps if membership[row['appid']] == 'dev']
            result['development_text'] = _profile(dev, Path(cache_dir).resolve())
    if pointer.read_bytes() != before:
        raise ValueError('Current generation changed during analysis')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='Verified library or its current pointer')
    parser.add_argument('--cohorts', type=Path, help='JSON with disjoint dev, holdout, reserve and deferred AppID lists')
    parser.add_argument('--cohorts-sha256', help='Expected SHA-256 of the cohort file, required with --cache-dir')
    parser.add_argument('--cache-dir', type=Path, help='Read only matching development descriptions offline')
    args = parser.parse_args(argv)
    try:
        result = analyze(args.input, cohorts=args.cohorts, cohorts_sha256=args.cohorts_sha256,
                         cache_dir=args.cache_dir)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        parser.error('Check the verified run, cohort lists, digest and matching local description cache')
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
