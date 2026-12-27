"""Bounded collection stability observations. Diagnostics are local, not an attempt ledger."""
from collections import Counter
from dataclasses import dataclass
from datetime import date
from itertools import islice
import os

from steam_library_toolkit.paths import library_target
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.sources.playtime_quality import PERSONAL, playtime_detail, summarize_playtime
from steam_library_toolkit.sources.reconcile import utc_now
from steam_library_toolkit.storage import failures
from steam_library_toolkit.storage.changes import Incomparable
from steam_library_toolkit.storage.collection import OBSERVATION_FILES, RUN_ID
from steam_library_toolkit.storage.quality import DEFAULT_LIMIT, INVALID, _inspect, _size


MAX_DIAGNOSTICS = 256  # Each diagnostic is limited to 64 KiB by failures._record.
MAX_EDIT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class _Window:
    account: str
    baseline: dict
    files: dict
    end: str | None  # Exclusive start time of the next collection, or now.
    sample: dict


def _edit_path(output, start):
    root = output.parent / ('.' + output.stem + '.runs')
    directory = root / start
    if any(p.is_symlink() or p.is_junction() for p in (root, directory)):
        raise ValueError('linked_edit')
    return directory / 'steam_library.audit.json'


def _scan(output, windows, now):
    """Never sample by directory order, mtime or a free-form error message."""
    root = output.parent / ('.' + output.stem + '.failed-runs')
    unknown = {'matched': None, 'errors': None, 'pics_errors': None, 'playtime_errors': None}
    try:
        if root.is_symlink() or root.is_junction():
            return dict(unknown, state='unavailable')
        with os.scandir(root) as entries:
            ids = [entry.name for entry in islice(entries, MAX_DIAGNOSTICS + 1)]
    except FileNotFoundError:
        return dict(unknown, state='missing')
    except OSError:
        return dict(unknown, state='unavailable')
    if len(ids) > MAX_DIAGNOSTICS:
        return dict(unknown, state='limit_exceeded')

    partial = any(not w.end for w in windows.values())
    earliest = min(w.sample['collected_at'] for w in windows.values())
    edits, budget = {}, MAX_EDIT_BYTES
    errors, pics, clocks, counts = Counter(), Counter(), Counter(), Counter()
    for key in sorted(ids):
        try:
            if not RUN_ID.fullmatch(key) or key in windows:
                partial = True
                continue
            failure = failures._record(output, key)
            finished = utc_timestamp(failure.get('finished_at'))
            if finished and finished < earliest:
                continue  # An older record is outside this observation window.
            origin = failure.get('baseline_run_id')
            window = windows.get(origin)
            if not window:
                # Never assign an unbound attempt to a collection by timestamp alone.
                partial = True
                continue
            collected = window.sample['collected_at']
            finished = failures._failure_time(failure, collected, now)
            if (not finished or not window.end or (window.end != now and finished >= window.end)
                    or failure.get('requested_membership') != window.baseline['membership']):
                partial = True
                continue
            start = failure['start_run_id']
            if start != origin:
                pair = (origin, start)
                if pair not in edits:
                    edits[pair] = None
                    path = _edit_path(output, start)
                    size = _size(path)
                    if size > budget:
                        raise ValueError('edit_limit')
                    # Charge rejected and malformed edits too.
                    budget -= size
                    reference = {'run_id': origin, 'files': window.files}
                    edits[pair] = failures._edit_started(failures._read_file(path, size), start,
                                                         window.account, window.baseline, reference)
                if not edits[pair] or not collected <= edits[pair] <= utc_timestamp(failure['started_at']):
                    partial = True
                    continue
            counts[origin] += 1
            errors[failure['error_code']] += 1
            details = failures._failure_details(failure)
            reason = details.get('required_pics_error')
            if reason:
                pics[reason] += 1
            clock = details.get('required_playtime_error')
            if clock:
                clocks[clock] += 1
        except INVALID:
            partial = True
    for origin, window in windows.items():
        if window.end:
            window.sample['matched_failures_after'] = counts[origin] or (None if partial else 0)
    if partial and not counts:
        return dict(unknown, state='partial')
    return {'state': 'partial' if partial else 'scanned', 'matched': counts.total(),
            'errors': dict(errors), 'pics_errors': dict(pics), 'playtime_errors': dict(clocks)}


def _transitions(older, newer):
    """Partition the union. An absent member is different from missing minutes."""
    changes = dict.fromkeys(('newly_observed', 'not_observed_now', 'known_now_absent',
                             'known_to_unknown', 'unknown_to_known', 'still_unknown',
                             'increased', 'decreased', 'unchanged', 'not_comparable'), 0)
    changes['newly_observed'] = len(newer.keys() - older.keys())
    for appid, before in older.items():
        after = newer.get(appid)
        if after is None:
            changes['not_observed_now'] += 1
            if type(before) is int:
                changes['known_now_absent'] += 1  # subset of not_observed_now
        elif type(before) is int and type(after) is int:
            changes['increased' if after > before else 'decreased' if after < before else 'unchanged'] += 1
        elif before == after == 'unknown':
            changes['still_unknown'] += 1
        elif before == 'unknown' and type(after) is int:
            changes['unknown_to_known'] += 1
        elif type(before) is int and after == 'unknown':
            changes['known_to_unknown'] += 1
        else:
            changes['not_comparable'] += 1
    return changes


def _last_personal(samples):
    """A prior observation is context only. Do not cross missing members or broken evidence."""
    current = samples[0]['app_playtime']
    if current['state'] != 'unknown':
        return None
    for sample in samples[1:]:
        item = sample['app_playtime']
        if item['state'] in ('absent', 'inconsistent'):
            return None
        source = item.get('source')
        if (source in PERSONAL and sample['sources'][source] == 'complete'
                and item['state'] in ('known_zero', 'known_nonzero') and not item['conflict']
                and item['observed_at'] <= sample['collected_at']):
            return {key: item[key] for key in ('source', 'minutes', 'observed_at')}
    return None


def _alerts(older, newer):
    """Highlight evidence changes without treating lost observations as revoked licenses."""
    events = []
    changes = newer['playtime_changes']
    if changes['known_to_unknown']:
        events.append('playtime_lost')
    if changes['decreased']:
        events.append('minutes_decreased')
    if changes['not_observed_now']:
        events.append('members_not_observed')
    if any(state == 'complete' and newer['sources'][key] != 'complete'
           for key, state in older['sources'].items()):
        events.append('source_coverage_changed')
    return events


class _History:
    def __init__(self, appid):
        self.appid = appid
        self.now = self.end = utc_timestamp(utc_now())
        self.windows = {}
        self.newer = None

    def observe(self, observation, reference, sample):
        audit = observation.audit
        started = utc_timestamp(audit.get('started_at'))
        if not self.now or sample['collected_at'] > self.now or (started and started > self.now):
            raise Incomparable('clock_unverified')
        index = {}
        sample.update(status=audit['status'], playtime=summarize_playtime(observation.rows, index=index),
                      unknown_delta=None, matched_failures_after=None, playtime_changes=None)
        if self.newer:
            latest, values = self.newer
            latest['playtime_changes'] = _transitions(index, values)
        self.newer = sample, index
        if self.appid is not None:
            row = next((r for r in observation.rows if r['appid'] == self.appid), None)
            sample['app_playtime'] = playtime_detail(row) if row else {'state': 'absent', 'minutes': None}
        files = {key: reference['files'].get(key) for key in OBSERVATION_FILES}
        end = self.end if self.end and sample['collected_at'] < self.end <= self.now else None
        self.windows[audit['run_id']] = _Window(audit['steam_id'], audit['collection_baseline'], files, end, sample)
        self.end = started if started and started <= sample['collected_at'] else None

    def finish(self, path, report):
        samples = report['samples']
        days = {date.fromisoformat(s['collected_at'][:10]) for s in samples}
        report.update(utc_dates=len(days), span_days=(max(days) - min(days)).days,
                      published={state: sum(s['status'] == state for s in samples) for state in ('ok', 'degraded')},
                      diagnostics=_scan(library_target(path), self.windows, self.now),
                      latest_recovery_at=None)
        if self.appid is not None:
            report['last_known_playtime'] = _last_personal(samples)
        for newer, older in zip(samples, samples[1:]):
            newer['alerts'] = _alerts(older, newer)
            newer['unknown_delta'] = newer['playtime']['unknown'] - older['playtime']['unknown']

        # Newest first. Keep the first normal publication after the latest
        # attributable failure, even when degraded publications intervened.
        recovered = None
        for sample in samples:
            if sample['matched_failures_after']:
                report['latest_recovery_at'] = recovered
                break
            if sample['status'] == 'ok':
                recovered = sample['collected_at']


def stability(path, *, limit=DEFAULT_LIMIT, appid=None):
    """Use exactly the same verified prefix and final pointer check as history quality."""
    if appid is not None and (type(appid) is not int or not 0 < appid <= 0xffffffff):
        raise ValueError('Invalid AppID')
    report = _inspect(path, limit, _History(appid))
    report['scope'] = 'published_and_matched_failures'
    if not report['samples']:
        report.update(utc_dates=None, span_days=None, published=None, latest_recovery_at=None,
                      diagnostics={'state': 'unavailable', 'matched': None, 'errors': None, 'pics_errors': None,
                                   'playtime_errors': None})
    return report
