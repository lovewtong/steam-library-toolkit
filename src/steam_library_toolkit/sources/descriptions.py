"""Bounded public store text in cache, versioned gameplay signals in the audit."""
from html.parser import HTMLParser
import re

LANGUAGE = 'schinese'
LIMITS = {'short_description': 1024, 'about_the_game': 8192}


class _VisibleText(HTMLParser):
    """Ignore attributes, comments and non-visible markup in store descriptions."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'template', 'noscript'):
            self.hidden.append(tag)
        if tag in ('br', 'p', 'li', 'div', 'h1', 'h2', 'h3', 'hr'):
            self.parts.append(' . ')

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        if tag in ('p', 'li', 'div', 'h1', 'h2', 'h3'):
            self.parts.append(' . ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _parse(data, key, limit):
    if key not in data:
        return {'state': 'missing'}
    raw = data[key]
    if not isinstance(raw, str) or re.search(r'[\ud800-\udfff]', raw):
        return {'state': 'invalid'}
    parser = _VisibleText()
    try:
        parser.feed(raw[:131072])
        parser.close()
    except (AssertionError, ValueError):
        return {'state': 'invalid'}
    text = ' '.join(''.join(parser.parts).split()).strip(' .')
    clipped = len(text) > limit or len(raw) > 131072
    if not text:
        return {'state': 'invalid' if clipped else 'empty'}
    return {'state': 'present', 'text': text[:limit], 'truncated': clipped}


def parse_descriptions(data):
    return {'version': 1, 'requested_language': LANGUAGE,
            **{key: _parse(data, key, limit) for key, limit in LIMITS.items()}}


def valid_descriptions(block):
    if (not isinstance(block, dict) or set(block) != {'version', 'requested_language', *LIMITS}
            or type(block.get('version')) is not int or block['version'] != 1
            or block.get('requested_language') != LANGUAGE):
        return False
    for key, limit in LIMITS.items():
        field = block.get(key)
        if not isinstance(field, dict):
            return False
        if field.get('state') == 'present':
            text = field.get('text')
            if (set(field) != {'text', 'state', 'truncated'} or not isinstance(text, str)
                    or not text.strip() or len(text) > limit
                    or re.search(r'[\ud800-\udfff]', text) or type(field.get('truncated')) is not bool):
                return False
        elif set(field) != {'state'} or field['state'] not in ('missing', 'empty', 'invalid'):
            return False
    return True


def matched(appid, observation):
    return (observation.get('identity_state') == 'matched'
            and observation.get('source') in ('store_api', 'store_cache')
            and all(type(observation.get(k)) is int and observation[k] == appid
                    for k in ('requested_appid', 'returned_appid'))
            and all(type(observation.get(k)) in (int, float) and 0 < observation[k] < 1e12
                    for k in ('fetched_at', 'read_at')))


def record_descriptions(appid, details, entry, metadata):
    """Keep a single observation together. Never mix old and new fields."""
    from steam_library_toolkit.classification.descriptions import RULE_VERSION, extract_hits
    records = metadata.setdefault('description_evidence', {})
    key = str(appid)
    block = details.get('descriptions') if details else None
    if entry['state'] != 'success':
        state = entry['state']
    elif not matched(appid, entry):
        state = 'unverified'
    elif not details or details.get('app_type') != 'game':
        state = 'not_game'
    elif block is None:
        state = 'legacy_cache' if entry['cache_hit'] else 'unavailable'
    elif not valid_descriptions(block):
        state = 'invalid'
    else:
        state = 'observed'
    # The ordinary and dedicated caches age independently. A later read does
    # not make a cached response newer or undo a more recent failed refresh.
    previous = records.get(key)
    failures = metadata.setdefault('description_failures', {})
    observed_at = entry.get('fetched_at') or entry.get('read_at')
    if observed_at is not None and (
            (previous and observed_at < previous['fetched_at'])
            or (key in failures and observed_at <= failures[key])):
        entry['description_state'] = 'retained_newer'
        return
    entry['description_state'] = state
    if state != 'observed':
        if observed_at is not None:
            failures[key] = observed_at
        if key in records:
            records[key]['historical'] = True
        return
    failures.pop(key, None)

    fields = {name: {k: v for k, v in block[name].items() if k != 'text'} for name in LIMITS}
    texts = {name: block[name].get('text', '') for name in LIMITS}
    records[key] = {
        **{k: entry[k] for k in ('source', 'requested_appid', 'returned_appid',
                                 'identity_state', 'fetched_at', 'read_at')},
        'requested_language': LANGUAGE, 'rule_version': RULE_VERSION, 'historical': False,
        'fields': fields, 'hits': extract_hits(**texts),
    }
