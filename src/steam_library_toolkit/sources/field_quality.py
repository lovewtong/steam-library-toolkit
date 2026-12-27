"""Field coverage for one collection. No extra network calls or ownership inference."""
from collections import Counter
from pathlib import Path

from steam_library_toolkit.sources.membership import trusted_current_membership
from steam_library_toolkit.sources.playtime_quality import describe_playtime
from steam_library_toolkit.sources.reconcile import app_type, known_name

_DETAIL_STATES = frozenset({
    'present', 'empty_common', 'missing_common', 'no_cache', 'server_unknown',
    'empty_body', 'empty_body_token', 'empty_body_metadata', 'empty_body_http',
})
_FIELDS = (('name', 'names'), ('app_type', 'types'))


def _known(row, key):
    if key == 'name':
        return known_name(row.get(key), row['appid'])
    return app_type(row.get(key)) != 'unknown'


def fill_local_details(library, path):
    """Fill only unresolved fields on existing rows. Never modify the client snapshot."""
    from steam_library_toolkit.sources.appinfo_tags import read_appinfo_details

    gaps = {row['appid'] for row in library if any(not _known(row, key) for key, _ in _FIELDS)}
    entries = read_appinfo_details(Path(path), gaps)
    result = {'requested': len(gaps), 'states': dict(Counter(x['state'] for x in entries.values())),
              'names': 0, 'types': 0}
    for row in library:
        entry = entries.get(row['appid'])
        if not entry or entry['state'] != 'present':
            continue
        applied = []
        for key, label in _FIELDS:
            if not _known(row, key) and entry[key] is not None:
                row[key] = entry[key]
                row['provenance'][key] = 'local_appinfo'
                result[label] += 1
                applied.append(key)
        if applied:
            row['evidence']['local_appinfo'] = {'updated_at': entry['updated_at'], 'fields': applied}
    return result


def _detail(record):
    value = record.get('pics_detail')
    return value if isinstance(value, str) and value in _DETAIL_STATES else 'unreported'


def collection_quality(library, results, report, appinfo=None):
    """Measure usable fields after all fallbacks, separately from transport success."""
    quality = {}
    if appinfo is not None:
        if trusted_current_membership(report):
            quality['local_appinfo'] = fill_local_details(library, appinfo)
        else:
            quality['local_appinfo'] = {'state': 'unverified_membership'}
    for key, label in _FIELDS:
        quality[label] = dict(Counter(row['provenance'].get(key, 'unattributed')
                                      if _known(row, key) else 'unresolved' for row in library))

    quality['playtime'] = describe_playtime(library, results)
    source = next((r for r in results if r.source == 'licenses'), None)
    if not source or source.state != 'complete':
        quality['pics'] = {'state': source.state if source else 'not_requested'}
        return quality

    # source.records are validated and deduplicated. Don't count DLC outside
    # the published library as unresolved member fields.
    records = {r['appid']: r for r in source.records}
    retained = [(row, records[row['appid']]) for row in library if row['appid'] in records]
    pics = quality['pics'] = {
        'state': 'complete', 'license_apps': len(records), 'retained_apps': len(retained),
        'details': dict(Counter(_detail(record) for record in records.values())),
        'final_frame_empty': sum(record.get('pics_final_empty') is True and _detail(record).startswith('empty_body')
                                 for record in records.values()),
        'retained_details': dict(Counter(_detail(record) for _, record in retained)),
    }
    for key, label in _FIELDS:
        pics['license_missing_' + label] = sum(not _known(r, key) for r in records.values())
        gaps = [row for row, record in retained if not _known(record, key)]
        providers = Counter(row['provenance'][key] for row in gaps if _known(row, key))
        pics['missing_' + label] = len(gaps)
        pics['resolved_' + label] = providers.total()
        pics[label + '_from'] = dict(providers)
    return quality
