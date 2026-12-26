"""Read-only comparison of original, explicitly verified collection observations."""
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path

from steam_library_toolkit.classification.review_queue import validate_review_inputs
from steam_library_toolkit.paths import library_target
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.storage.collection import BROWSER, OBSERVATION_FILES, RUN_ID
from steam_library_toolkit.storage.runs import _verified_bytes, manifest_path, read_generation
from steam_library_toolkit.storage.schema import validate_artifacts

LIBRARY, AUDIT, TABLE, PICKER = OBSERVATION_FILES
METADATA = ('name', 'app_type', 'genres', 'categories', 'is_multiplayer', 'is_controller',
            'developers', 'publishers')


class Incomparable(ValueError):
    """Only fixed reason codes from this module are safe to return."""


def _unavailable(reason):
    return {'state': 'unavailable', 'reason': reason, 'counts': None, 'changes': []}


def _linked(path):
    return path.is_symlink() or path.is_junction()


@dataclass
class Observation:
    directory: Path
    data: dict

    @property
    def audit(self):
        return self.data[AUDIT]

    @property
    def rows(self):
        return self.data[LIBRARY]

    def describe(self):
        source = self.audit['sources'].get('licenses')
        state = source.get('state') if isinstance(source, dict) else None
        if state not in ('complete', 'partial', 'unavailable', 'invalid') or (
                state == 'complete' and source.get('status') != 'ok'):
            state = 'unknown'
        return {'run_id': self.audit['run_id'], 'collected_at': utc_timestamp(self.audit['generated_at']),
                'membership': self.audit['membership'], 'license_state': state}

    def original(self):
        operation = self.audit.get('operation')
        if operation == 'collection':
            return self
        # An edit can be compared only through its pinned, local, pre-edit files.
        # Enrichment and classification rebuilds never certify another collection.
        reference = self.audit.get('original_collection')
        if operation not in BROWSER or not reference:
            raise Incomparable('original_unavailable')
        source = self.referenced(reference)
        expected = dict(self.audit['collection_baseline'])
        expected.pop('origin_audit_sha256', None)
        if source.audit['collection_baseline'] != expected:
            raise Incomparable('origin_mismatch')
        return source

    def referenced(self, reference):
        """History has no current pointer per generation. Accept only a pinned set of files."""
        run = reference['run_id']
        if not RUN_ID.fullmatch(run):
            raise Incomparable('invalid_reference')
        folder = self.directory.parent / run
        if _linked(folder) or any(_linked(folder / name) for name in OBSERVATION_FILES):
            raise Incomparable('linked_history')
        try:
            data = {name: json.loads(_verified_bytes(folder, name, reference['files'][name]))
                    for name in OBSERVATION_FILES}
            validate_artifacts(data[LIBRARY], data[AUDIT])
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            raise Incomparable('history_unverified') from None
        audit = data[AUDIT]
        if (audit.get('operation') != 'collection' or not audit.get('collection_baseline')
                or audit['run_id'] != run or audit['steam_id'] != self.audit['steam_id']
                or any(row['run_id'] != run for row in data[LIBRARY])):
            raise Incomparable('history_mismatch')
        return Observation(folder, data)

    def categories(self):
        table, games = self.data[TABLE], self.data[PICKER]
        validate_review_inputs(self.rows, self.audit, table, games, {}, self.audit['run_id'])
        # The fallback slogan embeds the display name. A rename alone isn't a category edit.
        picker = {int(g['appid']): tuple(g['analysis'][k] for k in ('primary', 'sub', 'vibe', 'intensity'))
                  for g in games}
        return {item['appid']: (item['main_category'], picker[item['appid']]) for item in table}


def _checked_paths(path):
    output = library_target(path)
    pointer = manifest_path(output)
    root = output.parent / ('.' + output.stem + '.runs')
    if any(_linked(p) for p in (Path(path), pointer, root)):
        raise Incomparable('linked_input')
    return output, pointer, root


def _selected(path, pointers):
    output, pointer, _ = _checked_paths(path)
    if not pointer.is_file():
        raise Incomparable('missing_pointer')
    before = pointer.read_bytes()
    pointers.append((pointer, before))
    directory, data = read_generation(output, optional=(TABLE, PICKER), expected_pointer=before)
    return verified_observation(path, directory, data)


def verified_observation(path, directory, data):
    """Require the configured local history root even when a caller already read the generation."""
    _, _, root = _checked_paths(path)
    audit = data[AUDIT]
    if directory != root / audit['run_id'] or _linked(directory):
        raise Incomparable('generation_mismatch')
    if not audit.get('collection_baseline'):
        raise Incomparable('unverified_collection')
    return Observation(directory, data)


def _saved_fields(first, last, appid):
    """Compare saved fields independently of membership. Never include their free-text contents."""
    old = {r['appid']: r for r in first.rows}
    new = {r['appid']: r for r in last.rows}
    left, right = first.categories(), last.categories()
    changed = []
    metadata = classification = coverage = 0
    for key in sorted(old.keys() & new.keys()):
        fields = [name for name in METADATA if old[key].get(name) != new[key].get(name)]
        available = (key in left) != (key in right)
        different = key in left and key in right and left[key] != right[key]
        metadata += bool(fields)
        classification += different
        coverage += available
        if (appid is None or appid == key) and (fields or different or available):
            changed.append({'appid': key, 'metadata': fields, 'classification_changed': different,
                            'classification_coverage_changed': available})
    return {'metadata_changed': metadata, 'classification_changed': classification,
            'classification_coverage_changed': coverage, 'changes': changed}


def _compare(path, previous, appid, pointers):
    selected = _selected(path, pointers)
    if previous is not None:
        other = _selected(previous, pointers)
        if other.audit['steam_id'] != selected.audit['steam_id']:
            raise Incomparable('account_mismatch')
        if other.audit['membership'] != selected.audit['membership']:
            raise Incomparable('scope_changed')
        prior = other.audit['collection_baseline']
        current = selected.audit['collection_baseline']
        if prior['run_id'] == current['run_id']:
            if prior['evidence_sha256'] != current['evidence_sha256']:
                raise Incomparable('origin_mismatch')
            # Useful for an edit, undo or metadata refresh, even though there
            # is still exactly one membership observation.
            return {**_unavailable('same_collection'),
                    'saved_fields': _saved_fields(other, selected, appid)}
        first, last = other.original(), selected.original()
    else:
        first, last = pinned_pair(selected)
    return compare_observations(first, last, appid)


def pinned_pair(selected):
    last = selected.original()
    reference = last.audit.get('previous_collection')
    if not reference:
        raise Incomparable('no_verified_previous')
    return last.referenced(reference), last


def compare_observations(first, last, appid=None):
    """Both CLI and picker use the same raw observations, order and scope checks."""
    from steam_library_toolkit.sources.changes import compare_rows

    if first.audit['steam_id'] != last.audit['steam_id']:
        raise Incomparable('account_mismatch')
    if first.audit['membership'] != last.audit['membership']:
        raise Incomparable('scope_changed')
    start, end = first.describe(), last.describe()
    if datetime.fromisoformat(start['collected_at']) >= datetime.fromisoformat(end['collected_at']):
        raise Incomparable('order_unverified')
    report = compare_rows(first.rows, first.audit, last.rows, last.audit, appid=appid)
    return {'state': 'complete', 'previous': start, 'current': end, **report,
            'saved_fields': _saved_fields(first, last, appid)}


def changes(path, *, previous=None, appid=None):
    """A missing or non-comparable source is not an empty difference."""
    if appid is not None and (type(appid) is not int or not 0 < appid <= 0xffffffff):
        raise ValueError('Invalid AppID')
    pointers = []
    try:
        result = _compare(path, previous, appid, pointers)
        if any(pointer.read_bytes() != before for pointer, before in pointers):
            return _unavailable('pointer_changed')
        return result
    except Incomparable as error:
        return _unavailable(str(error))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        return _unavailable('generation_invalid')
