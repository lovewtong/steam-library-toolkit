"""Post-hoc sensitivity to reference language, using exactly the same predictions and IDs."""
import hashlib
import json
import sys

if __package__:
    from . import benchmark_actions as bench
else:
    import benchmark_actions as bench


FIXTURE = bench.FIXTURE.with_name('classification-action-locales.json')


def compare(examples, ratings):
    paired = []
    for row in examples:
        if row['appid'] not in ratings:
            continue
        first, second = ratings[row['appid']]
        if first and first == second and row['reference']:
            paired.append((row, first))
    scores = {}
    for policy in ('roles', 'english', 'bilingual'):
        scores[policy] = {
            'en': sum(r['choices'][policy] == r['reference'] for r, _ in paired),
            'zh': sum(r['choices'][policy] == zh for r, zh in paired),
        }
    return {'with_chinese': sum(e['appid'] in ratings for e in examples), 'paired': len(paired),
            'correct': scores, 'different_references': [
                {'appid': r['appid'], 'en': r['reference'], 'zh': zh,
                 'prior': r['choices']['roles'], 'bilingual': r['choices']['bilingual']}
                for r, zh in paired if r['reference'] != zh]}


def read_ratings(path, source_digest, expected):
    """Bind a language supplement to the exact evidence file and eligible ID set."""
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    extra = json.loads(raw, object_pairs_hook=bench.core.calibration.unique_object)
    if (not isinstance(extra, dict) or set(extra) != {'source_sha256', 'ratings'}
            or extra['source_sha256'] != source_digest or not isinstance(extra['ratings'], list)):
        raise ValueError('Unexpected source or rating format')
    ratings = {}
    for item in extra['ratings']:
        if (not isinstance(item, list) or len(item) != 3 or not bench.core.fusion.holdout._valid_id(item[0])
                or item[0] not in expected or item[0] in ratings
                or not all(x is None or (isinstance(x, str) and x in bench.core.MAIN_TO_PRIMARY and x != '其他')
                           for x in item[1:])):
            raise ValueError('Invalid Chinese reference')
        ratings[item[0]] = item[1:]
    if ratings.keys() != expected:
        raise ValueError('Incomplete set of Chinese references')
    return ratings, hashlib.sha256(raw).hexdigest()


def sensitivity():
    frozen = bench.benchmark()
    examples = {g: frozen['groups'][g]['examples'] for g in bench.STRATA}
    expected = {e['appid'] for group in examples.values() for e in group
                if e.get('evidence', {}).get('zh_fields')}
    ratings, digest = read_ratings(FIXTURE, frozen['fixture_sha256'], expected)
    return {'source_sha256': frozen['fixture_sha256'], 'ratings_sha256': digest,
            'groups': {g: compare(rows, ratings) for g, rows in examples.items()}}


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(sensitivity(), ensure_ascii=False, indent=2))
