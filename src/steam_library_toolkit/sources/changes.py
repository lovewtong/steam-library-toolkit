"""Compare two verified collections. Only closed, non-identifying fields leave this module."""
from steam_library_toolkit.sources.membership import family_evidence_valid, verified_family_source
from steam_library_toolkit.sources.reconcile import app_type


_TYPE_SOURCES = ('client_library', 'family_library', 'licenses', 'license_file', 'web_api',
                 'store_api', 'store_cache', 'local_appinfo')
_EVENTS = ('added', 'absent', 'shared_to_account', 'account_to_shared', 'ownership_unknown',
           'ownership_conflict', 'ownership_incomparable', 'member_source_changed', 'app_type_changed',
           'app_type_resolved', 'app_type_unavailable', 'app_type_source_changed',
           'license_sources_changed', 'license_evidence_changed', 'unchanged')


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _present(row, name):
    evidence = _mapping(row.get('evidence'))
    return (_mapping(evidence.get(name)).get('present') is True
            and isinstance(row.get('sources'), list) and name in row['sources'])


def _family(row, audit):
    source = audit['sources'].get('family_library')
    if (audit['membership'] != 'accessible_snapshot' or not verified_family_source(source)
            or not source['count'] or not _present(row, 'family_library') or not family_evidence_valid(row)):
        return None
    proof = row['family_evidence']
    members = source['completeness'].get('member_count', 6)
    # A borrowed-only app cannot have the current account among its owners.
    minimum = proof['owner_count'] + int(not proof['own'])
    if type(members) is not int or not minimum <= members <= 6:
        return None
    return {key: proof[key] for key in ('own', 'shared', 'owner_count')}


def _licenses(row, audit):
    source = _mapping(audit['sources'].get('licenses'))
    proof = _mapping(row.get('license_evidence'))
    # PICS uses the source status and package completeness, not a client RPC verification flag.
    if (source.get('status') != 'ok' or source.get('state') != 'complete'
            or type(source.get('count')) is not int or source['count'] <= 0
            or not _present(row, 'licenses') or proof.get('complete', True) is not True
            or type(proof.get('own')) is not bool or type(proof.get('shared_only')) is not bool
            or proof['own'] == proof['shared_only']):
        return None
    # "shared" means some package is shared. It can coexist with an account license.
    shared = proof.get('shared')
    if shared is not None and (type(shared) is not bool or (proof['shared_only'] and not shared)):
        return None
    return {key: proof.get(key) if type(proof.get(key)) is bool else None
            for key in ('own', 'shared_only', 'shared', 'free_only', 'expiring_only')}


def _observation(row, audit):
    family, licenses = _family(row, audit), _licenses(row, audit)
    evidence = {name: proof for name, proof in (('family_library', family), ('licenses', licenses))
                if proof is not None}
    supported = {'account_license' if p['own'] else 'shared' for p in evidence.values()}
    saved = row.get('ownership')
    ownership = 'unknown'
    if (row.get('ownership_conflict') is True or len(supported) > 1
            or (supported and saved in ('shared', 'account_license') and saved not in supported)):
        reason = 'conflict'
    elif not supported:
        reason = 'missing_evidence'
    elif saved not in ('shared', 'account_license') or row.get('ownership_conflict', False) is not False:
        reason = 'unconfirmed'
    else:
        ownership, reason = saved, 'supported'
    member = row['membership']['source']
    source = _mapping(row.get('provenance')).get('app_type')
    return {'ownership': ownership, 'ownership_reason': reason, 'license_sources': list(evidence),
            'family_evidence': family, 'license_evidence': licenses,
            'membership_source': member if member in ('client_library', 'family_library') else 'unknown',
            'app_type': app_type(row.get('app_type')),
            'app_type_source': source if source in _TYPE_SOURCES else 'unknown'}


def _events(before, after):
    if before is None:
        return ['added']
    if after is None:
        return ['absent']
    events = []
    if 'conflict' in (before['ownership_reason'], after['ownership_reason']):
        events.append('ownership_conflict')
    elif 'unknown' in (before['ownership'], after['ownership']):
        events.append('ownership_unknown')
    elif not set(before['license_sources']).intersection(after['license_sources']):
        events.append('ownership_incomparable')
    elif before['ownership'] != after['ownership']:
        events.append('shared_to_account' if before['ownership'] == 'shared' else 'account_to_shared')
    if before['app_type'] != after['app_type']:
        if before['app_type'] == 'unknown':
            events.append('app_type_resolved')
        elif after['app_type'] == 'unknown':
            events.append('app_type_unavailable')
        else:
            events.append('app_type_changed')
    for field, event in (('membership_source', 'member_source_changed'),
                         ('app_type_source', 'app_type_source_changed'), ('license_sources', 'license_sources_changed')):
        if before[field] != after[field]:
            events.append(event)
    if any(before[key] and after[key] and before[key] != after[key]
           for key in ('family_evidence', 'license_evidence')):
        events.append('license_evidence_changed')
    return events or ['unchanged']


def _index(rows):
    result = {}
    for row in rows:
        key = row['appid']
        if type(key) is not int or not 0 < key <= 0xffffffff or key in result:
            raise ValueError('Invalid or duplicate AppID in collection')
        result[key] = row
    return result


def _record_coverage(coverage, before, after, events):
    """Keep observation changes distinct from changes in the underlying entitlement."""
    if 'license_sources_changed' in events:
        for source in ('licenses', 'family_library'):
            prior = source in before['license_sources']
            current = source in after['license_sources']
            if prior != current:
                coverage[source]['now_present' if current else 'now_missing'] += 1
    if 'ownership_unknown' in events:
        if before['ownership'] != 'unknown':
            key = 'now_unknown'
        elif after['ownership'] != 'unknown':
            key = 'resolved'
        else:
            key = 'both_unknown'
        coverage['ownership'][key] += 1


def evidence_notes(report):
    """Explain whole-library evidence differences even when the CLI selects one app."""
    coverage = report.get('evidence_coverage')
    if not coverage:
        return
    if (report.get('previous', {}).get('license_state') in ('partial', 'unavailable', 'invalid')
            and report.get('current', {}).get('license_state') == 'complete'):
        yield '上次未能完整读取许可清单，本次已恢复。'
    for source, label in (('licenses', '许可清单'), ('family_library', '家庭库')):
        counts = coverage[source]
        if counts['now_present']:
            yield f"本次有 {counts['now_present']} 项多了{label}证据。"
        if counts['now_missing']:
            yield f"本次有 {counts['now_missing']} 项少了{label}证据。"
    if report['counts']['license_sources_changed']:
        yield '仅凭来源增减无法判断许可是否转移。'
    ownership = coverage['ownership']
    if ownership['resolved']:
        yield f"有 {ownership['resolved']} 项上次归属未知，本次已确认。"
        yield '这些应用仍需核对两次采集之间的许可变化。'
    if ownership['now_unknown']:
        yield f"有 {ownership['now_unknown']} 项上次归属明确，本次证据不足。"
    if ownership['both_unknown']:
        yield f"有 {ownership['both_unknown']} 项两次都无法确认归属。"


def compare_rows(before_rows, before_audit, after_rows, after_audit, *, appid=None):
    """Caller verifies account, scope, chronology and both generations.

    Counts cover all apps even when filtering. Events overlap, except for the three
    ownership review reasons. Added/absent rows carry no inferred license change.
    """
    if appid is not None and (type(appid) is not int or not 0 < appid <= 0xffffffff):
        raise ValueError('Invalid AppID filter')
    old, new = _index(before_rows), _index(after_rows)
    counts = dict.fromkeys(_EVENTS, 0)
    counts.update(previous=len(old), current=len(new), retained=len(old.keys() & new.keys()))
    coverage = {name: {'now_present': 0, 'now_missing': 0} for name in ('licenses', 'family_library')}
    coverage['ownership'] = {'resolved': 0, 'now_unknown': 0, 'both_unknown': 0}
    changes = []
    for key in sorted(old.keys() | new.keys()):
        before = _observation(old[key], before_audit) if key in old else None
        after = _observation(new[key], after_audit) if key in new else None
        events = _events(before, after)
        if before is not None and after is not None:
            _record_coverage(coverage, before, after, events)
        for event in events:
            counts[event] += 1
        if key == appid or (appid is None and events != ['unchanged']):
            changes.append({'appid': key, 'events': events, 'before': before, 'after': after})
    return {'counts': counts, 'changes': changes, 'evidence_coverage': coverage}
