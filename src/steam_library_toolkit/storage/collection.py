"""Provenance of a published membership observation, separate from later edits."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import re

from steam_library_toolkit.sources.auth import valid_steam_id64
from steam_library_toolkit.sources.membership import trusted_current_membership, verified_membership_row
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.sources.reconcile import AccountMismatchError, records_hash

RUN_ID = re.compile(r'[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}')
BROWSER = ('browser_classification_edit', 'browser_classification_undo')
STAGES = ('lock', 'baseline', 'sources', 'family', 'membership', 'metadata', 'comparison', 'history', 'publish')
SCOPES = ('client_snapshot', 'accessible_snapshot')
OBSERVATION_FILES = ('steam_library.json', 'steam_library.audit.json',
                     'classified.json', 'steam_library_classified.json')


def observation_reference(pointer):
    """Pin a bounded set of hashes from the exact manifest already checked by read_generation."""
    manifest = json.loads(pointer)
    files = manifest['files']
    if all(name in files for name in OBSERVATION_FILES):
        return {'run_id': manifest['run_id'], 'files': {name: files[name] for name in OBSERVATION_FILES}}
    return None


def baseline(rows, audit, run_id):
    """Bind only collection facts. Classification, metadata and row run IDs can change."""
    scope = audit['membership']
    sources = audit['sources']
    names = ['client_library'] + (['family_library'] if scope == 'accessible_snapshot' else [])
    times = [sources.get(name, {}).get('fetched_at') for name in names]
    client_count = sources.get('client_library', {}).get('count')
    binding = audit.get('account_binding')
    if (not trusted_current_membership(audit) or audit['status'] not in ('ok', 'degraded')
            or not valid_steam_id64(audit['steam_id'])
            or not isinstance(binding, dict) or binding.get('verified') is not True
            or binding.get('reason') != 'authenticated_client'
            or not RUN_ID.fullmatch(run_id) or not utc_timestamp(audit.get('generated_at'))
            or not all(map(utc_timestamp, times)) or type(client_count) is not int
            or not all(verified_membership_row(row, audit) for row in rows)
            or client_count != sum(row['membership']['source'] == 'client_library' for row in rows)):
        raise ValueError('SCHEMA_INVALID：采集基线缺少可信成员证据')
    members = sorted((row['appid'], row['membership']['source'], row.get('family_evidence')) for row in rows)
    return {'run_id': run_id, 'generated_at': audit['generated_at'], 'membership': scope,
            'evidence_sha256': records_hash([run_id, audit['steam_id'], scope, audit['generated_at'], times, members])}


def validate_baseline(rows, audit):
    saved = audit.get('collection_baseline')
    if saved is None:
        return  # Older generations stay readable. Never infer a collection from parent_run.
    operation = audit.get('operation')
    raw = operation == 'collection'
    origin = saved['run_id']
    parent = audit.get('parent_run')
    original = audit.get('original_collection')
    previous = audit.get('previous_collection')
    # Older writers preserve unknown audit keys while deriving a run. Validate
    # their contents, but the comparison reader only uses a reference in its own
    # context (previous on a collection, original on a browser edit or undo).
    if original and (raw or original['run_id'] != origin
                     or original['files']['steam_library.audit.json'] != saved.get('origin_audit_sha256')):
        raise ValueError('SCHEMA_INVALID：网页校正的原始采集引用不一致')
    if previous and (previous['run_id'] == origin or not RUN_ID.fullmatch(previous['run_id'])):
        raise ValueError('SCHEMA_INVALID：前次采集引用无效')
    if (not RUN_ID.fullmatch(audit['run_id'])
            or (raw and (origin != audit['run_id'] or 'parent_run' in audit or 'origin_audit_sha256' in saved))
            or (not raw and (operation not in (*BROWSER, 'metadata_enrichment', 'classification_rebuild')
                             or origin == audit['run_id'] or not isinstance(parent, dict)
                             or not isinstance(parent.get('run_id'), str) or not RUN_ID.fullmatch(parent['run_id'])
                             or audit['run_id'] == parent['run_id']))
            or baseline(rows, audit, origin) != {k: v for k, v in saved.items() if k != 'origin_audit_sha256'}):
        raise ValueError('SCHEMA_INVALID：运行与采集基线不一致')


def _local_origin(directory, audit):
    """A copied baseline alone cannot establish that this target has the original collection."""
    saved = audit.get('collection_baseline')
    if not saved:
        return None
    if audit.get('operation') == 'collection':
        return saved['run_id']
    if audit.get('operation') not in BROWSER or 'origin_audit_sha256' not in saved:
        return None
    from steam_library_toolkit.storage.runs import _verified_bytes
    origin = directory.parent / saved['run_id']
    try:
        if origin.is_symlink() or origin.is_junction():
            return None
        parent = json.loads(_verified_bytes(origin, 'steam_library.audit.json', saved['origin_audit_sha256']))
        if (isinstance(parent, dict) and parent.get('operation') == 'collection'
                and parent.get('run_id') == saved['run_id'] and parent.get('steam_id') == audit['steam_id']
                and parent.get('collection_baseline') == {k: v for k, v in saved.items() if k != 'origin_audit_sha256'}):
            return saved['run_id']
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _pointer(output):
    from steam_library_toolkit.storage.runs import manifest_path
    try:
        return manifest_path(output).read_bytes()
    except FileNotFoundError:
        return None


@dataclass(frozen=True, repr=False)
class Current:
    audit: dict
    origin: str | None
    appids: frozenset[int]
    reference: dict | None


def _current(output, pointer):
    from steam_library_toolkit.storage.runs import read_generation
    if pointer is None:
        return None
    directory, data = read_generation(output, expected_pointer=pointer)
    audit = data['steam_library.audit.json']
    expected = output.parent.resolve() / ('.' + output.stem + '.runs') / audit['run_id']
    if directory != expected:
        raise ValueError('GENERATION_INVALID：运行目录与目标库不同')
    fields = ('run_id', 'membership', 'steam_id', 'sources', 'collection_baseline')
    origin = _local_origin(directory, audit)
    reference = None
    if origin:
        reference = (observation_reference(pointer) if audit['operation'] == 'collection'
                     else audit.get('original_collection'))
    return Current({k: audit.get(k) for k in fields}, origin,
                   frozenset(r['appid'] for r in data['steam_library.json']), reference)


class CollectionAttempt:
    """One invocation. Account and pointer bytes live only in memory, never in a diagnostic."""

    def __init__(self, output, scope):
        from steam_library_toolkit.storage.runs import new_run_metadata
        self.output = output
        self.scope = scope
        self.metadata = new_run_metadata()
        self.stage = 'lock'
        self.authenticated = None
        self.publication_target = 'not_reached'
        self.publishing = None
        self.published = False
        self.export_warning = False
        self.link = {'association': 'unverified'}

    @contextmanager
    def monitor(self):
        # Enter after acquiring the collection lock, leave before releasing it.
        self.stage = 'baseline'
        self.before = _pointer(self.output)
        self.start = _current(self.output, self.before)
        self.stage = 'sources'
        try:
            yield
        except (Exception, KeyboardInterrupt) as error:
            if self.published:
                raise
            try:
                self.link = self._failure_link(error)
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                self.link = {'association': 'unverified'}
            raise

    def check_pointer(self):
        if _pointer(self.output) != self.before:
            raise ValueError('GENERATION_MISMATCH：采集期间当前运行已更换')

    def _failure_link(self, error):
        end = _pointer(self.output)
        # An interrupt can land between replacing the pointer and returning from atomic_json.
        if self.publishing is not None:
            target = self.publishing
            value = end if target == self.output else _pointer(target)
            manifest = json.loads(value) if value else None
            if isinstance(manifest, dict) and manifest.get('run_id') == self.metadata['run_id']:
                _current(target, value)
                self.published = True
                return {}
        if self.before != end:
            return {'association': 'pointer_changed'}
        if not self.start:
            return {'association': 'no_current'}
        audit, origin = self.start.audit, self.start.origin
        if not origin:
            return {'association': 'inherited' if audit.get('collection_baseline') else 'no_baseline'}
        if isinstance(error, AccountMismatchError):
            return {'association': 'account_conflict'}
        if not self.authenticated or self.stage == 'sources':
            return {'association': 'unauthenticated'}
        if audit['steam_id'] != self.authenticated:
            return {'association': 'account_conflict'}
        if audit['membership'] != self.scope:
            return {'association': 'scope_changed'}
        if _current(self.output, end) != self.start:
            return {'association': 'unverified'}
        return {'association': 'matched', 'start_run_id': audit['run_id'], 'baseline_run_id': origin}
