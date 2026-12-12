"""Three-way merge of account-scoped browser corrections on derived libraries."""
import hashlib
import os

from steam_library_toolkit.sources.membership import trusted_current_membership
from steam_library_toolkit.storage.runs import manifest_path, read_generation


class BrowserRulesConflict(ValueError):
    def __init__(self, appids):
        ids = ', '.join(appids)
        super().__init__(f'BROWSER_RULES_CONFLICT：AppID {ids} 的来源和目标校正无法自动合并。'
                         '请使用新的输出路径，或先在两份库中核对并统一这些校正。')


def merge_apps(incoming, local, base):
    """A missing AppID is a value too: change versus deletion can conflict."""
    result = {}
    conflicts = []
    for appid in sorted(incoming.keys() | local.keys(), key=int):
        source_value = incoming.get(appid)
        target_value = local.get(appid)
        if source_value == target_value:
            value = source_value
        elif base is not None and target_value == base.get(appid):
            value = source_value
        elif base is not None and source_value == base.get(appid):
            value = target_value
        else:
            conflicts.append(appid)
            continue
        if value is not None:
            result[appid] = value
    if conflicts:
        raise BrowserRulesConflict(conflicts)
    return result


def prepare_derived_rules(source, output, audit):
    """Merge edits under both locks and return the prior audit only for the exact same input."""
    account = audit['steam_id']
    incoming = audit.get('browser_rules', {}).get('apps', {})
    source_run = audit['parent_run']['run_id']
    source_lineage = audit.get('browser_rules_lineage', source_run)
    source_pointer = manifest_path(source)
    pointer_key = hashlib.sha256(os.fsencode(os.path.normcase(source_pointer.resolve()))).hexdigest()
    manifest_hash = hashlib.sha256(source_pointer.read_bytes()).hexdigest()
    lineage = audit['run_id']
    merged = incoming
    previous = None
    same_input = None
    if manifest_path(output).is_file():
        _, payloads = read_generation(output)
        previous = payloads['steam_library.audit.json']
        if previous['steam_id'] != account:
            raise ValueError('ACCOUNT_MISMATCH：现有输出属于其他账号，请使用独立输出路径')
    if previous is not None and trusted_current_membership(previous):
        lineage = previous.get('browser_rules_lineage', previous['run_id'])
        local = previous.get('browser_rules', {}).get('apps', {})
        prior = previous.get('browser_rules_base')
        base = None
        if prior is not None:
            if (prior['source_manifest'] == manifest_hash
                    and previous.get('parent_run') == audit['parent_run']):
                same_input = previous
            if ((prior['source_key'] == pointer_key and prior['source_lineage'] == source_lineage)
                    or prior['source_manifest'] == manifest_hash):
                base = prior['apps']
        elif 'browser_rules' not in previous:
            # Older runs without this field have never retained a browser edit or undo.
            base = {}
        elif (previous.get('operation') in ('classification_rebuild', 'metadata_enrichment')
              and previous.get('parent_run') == audit['parent_run']):
            # The legacy destination directly names this exact verified source run.
            base = incoming
        merged = merge_apps(incoming, local, base)
    audit['browser_rules'] = {'steam_id': account, 'apps': merged}
    audit['browser_rules_lineage'] = lineage
    audit['browser_rules_base'] = {
        'steam_id': account, 'run_id': source_run, 'source_lineage': source_lineage,
        'source_key': pointer_key, 'source_manifest': manifest_hash, 'apps': incoming,
    }
    return same_input
