"""One queue for the browser and CLI, based only on one verified generation."""
from collections import Counter
from copy import deepcopy

from steam_library_toolkit.classification.description_preview import attach_previews
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.sources.membership import trusted_current_membership, verified_membership_row
from steam_library_toolkit.sources.reconcile import select_for_classification


REASONS = {
    'primary_disagreement': '表格与 picker 主类不同',
    'primary_unknown': '主类未知',
    'evidence_missing': '主类依据缺失或旧格式',
    'name_heuristic': '主类依赖名称规则',
    'primary_unreviewed': '主类尚未人工确认',
}


def primary_evidence(game, field):
    evidence = game.get('classification_evidence')
    fields = evidence.get('fields') if isinstance(evidence, dict) else None
    result = fields.get(field) if isinstance(fields, dict) else None
    return result if isinstance(result, dict) else {}


def review_priority(main_category, table_evidence, picker_primary, five_evidence):
    """Derive queue membership, priority and reasons from the two saved classifications."""
    reasons = []
    if picker_primary != MAIN_TO_PRIMARY[main_category]:
        reasons.append('primary_disagreement')
    if ((picker_primary == '其他' and five_evidence.get('state') != 'reviewed')
            or (main_category == '其他' and table_evidence.get('state') != 'reviewed')
            or any(e.get('state') == 'unknown' for e in (five_evidence, table_evidence))):
        reasons.append('primary_unknown')
    if any(e.get('state') not in ('reviewed', 'inferred', 'unknown') or not e.get('source')
           for e in (five_evidence, table_evidence)):
        reasons.append('evidence_missing')
    if five_evidence.get('source') == 'known_name':
        reasons.append('name_heuristic')
    if any(e.get('state') != 'reviewed' for e in (five_evidence, table_evidence)):
        reasons.append('primary_unreviewed')
    if not reasons:
        return None, reasons
    urgent = any(r in reasons for r in ('primary_disagreement', 'primary_unknown', 'evidence_missing'))
    priority = 1 if urgent else 2 if 'name_heuristic' in reasons else 3
    return priority, reasons


def validate_review_inputs(rows, audit, table, games, rules, run):
    """Check the review artifacts even when the run predates description evidence."""
    if (not audit.get('steam_id') or not trusted_current_membership(audit)
            or audit.get('status') not in ('ok', 'degraded')
            or any(not verified_membership_row(r, audit) for r in rows)):
        raise ValueError('REVIEW_UNVERIFIED_MEMBERSHIP')
    if not isinstance(table, list) or any(not isinstance(r, dict) for r in table):
        raise ValueError('REVIEW_TABLE_INVALID')
    if audit['run_id'] != run or any(r.get('run_id') != run for r in rows + table + games):
        raise ValueError('REVIEW_RUN_MISMATCH')
    selected = {r['appid']: r for r in select_for_classification(rows)}
    if (any(type(r.get('appid')) is not int or not isinstance(r.get('main_category'), str)
            or r['main_category'] not in MAIN_TO_PRIMARY for r in table)
            or len(table) != len(selected) or {r['appid'] for r in table} != set(selected)
            or len(games) != len(selected) or {int(g['appid']) for g in games} != set(selected)
            or not set(rules) <= {str(a) for a in selected}):
        raise ValueError('REVIEW_MEMBERSHIP_MISMATCH')
    return selected


def review_queue(rows, audit, table, games, rules, run, *, descriptions=None, appinfo=None):
    """Use the saved table, normalized picker data and frozen rules together."""
    selected = validate_review_inputs(rows, audit, table, games, rules, run)
    tables = {r['appid']: r for r in table}
    items = []
    for game in games:
        aid = int(game['appid'])
        row, tab = selected[aid], tables[aid]
        table_primary = MAIN_TO_PRIMARY[tab['main_category']]
        five_evidence = primary_evidence(game, 'primary')
        table_evidence = primary_evidence(tab, 'main_category')
        priority, reasons = review_priority(tab['main_category'], table_evidence,
                                            game['analysis']['primary'], five_evidence)
        if not reasons:
            continue
        items.append({'appid': aid, 'name': row['name'], 'priority': priority, 'reasons': reasons,
                      'genres': deepcopy(row.get('genres', [])),
                      'table': {'main_category': tab['main_category'], 'mapped_primary': table_primary,
                                'primary_evidence': deepcopy(table_evidence)},
                      'picker': {'analysis': deepcopy(game['analysis']),
                                 'evidence': deepcopy(game['classification_evidence'])},
                      'applied_override': deepcopy(rules.get(str(aid)))})
    items.sort(key=lambda item: (item['priority'], item['appid']))
    report = {'summary': {'games': len(games), 'queued': len(items), 'not_queued': len(games) - len(items),
                          'reason_counts': dict(Counter(r for item in items for r in item['reasons']))},
              'reason_labels': REASONS.copy(), 'items': items}
    if appinfo is not None:
        if descriptions not in (None, 'full'):
            raise ValueError('TAG_PREVIEW_REQUIRES_FULL_SCOPE')
        descriptions = 'full'
    if descriptions is not None:
        attach_previews(report, audit.get('metadata'), descriptions, tables=tables)
    if appinfo is not None:
        from steam_library_toolkit.classification.tag_preview import attach_appinfo
        # Offline replay needs the description rule's original input, separate
        # from the support it selected and from Steam's numeric tag observations.
        for item in items:
            item['table']['tags'] = deepcopy(tables[item['appid']].get('tags', []))
        attach_appinfo(report, appinfo)
    return report
