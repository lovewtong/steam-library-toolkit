"""Flag weak English-language evidence for manual inspection, without inferring a language."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from . import overlap_sample as sample
else:
    import overlap_sample as sample


SUPPLEMENT = sample.FIXTURE.with_name('classification-overlap-language.json')
WORDS = frozenset("""
    a an the and or but to of with for in into on by from is are was were be can will must
    it its this that these those you your yours they their he she we our which what who how
    when if through as at each every all not where while have has than no up out about
""".split())


def status(words, hits, unique):
    if (not all(type(x) is int for x in (words, hits, unique)) or not 0 <= unique <= hits <= words
            or unique > len(WORDS) or bool(hits) != bool(unique)):
        raise ValueError('Invalid description word counts')
    if words < 30:
        return 'short'
    return 'supported' if unique >= 3 and hits * 100 >= words * 6 else 'review'


def counts(text):
    """Only the three counts are retained. Never use the resulting flag for prediction."""
    clean = re.sub(r'\[(?:title|link)\]', '', text.casefold())
    words = re.findall(r'[^\W\d_]+', clean)
    hits = [w for w in words if w in WORDS]
    return [len(words), len(hits), len(set(hits))]


def report():
    rows, meta = sample.read()
    raw = SUPPLEMENT.read_bytes().replace(b'\r\n', b'\n')
    data = json.loads(raw, object_pairs_hook=sample.core.calibration.unique_object)
    if (not isinstance(data, dict) or set(data) != {'source_sha256', 'counts'}
            or data['source_sha256'] != meta['fixture_sha256'] or not isinstance(data['counts'], list)):
        raise ValueError('Invalid language supplement')
    expected = [r['appid'] for r in rows if r['state'] == 'available']
    flags = {}
    for aid, item in zip(expected, data['counts'], strict=True):
        if not isinstance(item, list) or len(item) != 4 or type(item[0]) is not int or item[0] != aid:
            raise ValueError('Language counts outside the expected sample order')
        flags[aid] = status(*item[1:])
    return {**meta, 'supplement_sha256': hashlib.sha256(raw).hexdigest(),
            'totals': dict(Counter(flags.values())),
            'inspect': [{'appid': aid, 'reason': flag} for aid, flag in flags.items() if flag != 'supported']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--text-file', type=Path, help='Inspect a local UTF-8 description without retaining it')
    args = parser.parse_args(argv)
    try:
        if args.text_file:
            words, hits, unique = counts(args.text_file.read_text(encoding='utf-8-sig'))
            result = dict(words=words, hits=hits, unique=unique, status=status(words, hits, unique))
        else:
            result = report()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
