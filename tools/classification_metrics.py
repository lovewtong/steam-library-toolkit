"""Aggregate primary classification metrics. All rates use explicit, paired populations."""
from collections import Counter

from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY


LABELS = tuple(MAIN_TO_PRIMARY)
LEVELS = ('high', 'medium', 'low')
DECISIONS = ('suggest', 'unchanged', 'guarded', 'conflict', 'no_signal',
             'unavailable', 'historical', 'reviewed')


def _rate(count, total):
    return count / total if total else None


def preview_prediction(base, preview):
    """Apply a suggestion, retaining the saved label for every other decision."""
    decision, target, level = preview['decision'], preview['candidate'], preview['confidence']
    if base not in LABELS:
        raise ValueError('Unknown saved category')
    if decision == 'suggest':
        if (target not in LABELS or target == base or level not in LEVELS
                or preview.get('picker_primary') != MAIN_TO_PRIMARY[target]):
            raise ValueError('Invalid suggestion')
        return target
    if decision not in DECISIONS or target is not None or level != 'none':
        raise ValueError('Invalid decision')
    return base


def _changes(truth, table, predicted, ids):
    """Only the scored changes have a known outcome relative to the reference."""
    changed = {i for i in ids if predicted[i] != table[i]}
    scored = changed & truth.keys()
    correct = sum(predicted[i] == truth[i] for i in scored)
    regressed = sum(table[i] == truth[i] for i in scored)
    return {
        'assigned': len(changed), 'scored': len(scored),
        'coverage': _rate(len(changed), len(table)),
        'scored_coverage': _rate(len(scored), len(truth)),
        'correct': correct, 'regressed': regressed,
        'different_miss': len(scored) - correct - regressed, 'net': correct - regressed,
        'precision': _rate(correct, len(scored)),
    }


def _policy(truth, table, predicted):
    if predicted.keys() != table.keys() or any(label not in LABELS for label in predicted.values()):
        raise ValueError('Unpaired policy or unknown category')
    matrix = {label: dict.fromkeys(LABELS, 0) for label in LABELS}
    for i, reference in truth.items():
        matrix[reference][predicted[i]] += 1

    per_class = {}
    for label, row in matrix.items():
        support = sum(row.values())
        count = sum(r[label] for r in matrix.values())
        tp = row[label]
        per_class[label] = {
            'support': support, 'predicted': count, 'tp': tp, 'fp': count - tp, 'fn': support - tp,
            'precision': _rate(tp, count), 'recall': _rate(tp, support),
            'f1': _rate(2 * tp, support + count),
        }
    # Use the same reference-supported classes in every policy. A missed
    # class gets zero F1, even when the model never predicted that class.
    scores = [c['f1'] for c in per_class.values() if c['support']]
    correct = sum(c['tp'] for c in per_class.values())
    return {
        'assigned': len(table), 'scored': len(truth), 'correct': correct,
        'accuracy': _rate(correct, len(truth)),
        'macro_classes': len(scores), 'macro_f1': _rate(sum(scores), len(scores)),
        'confusion': matrix, 'per_class': per_class,
        'changes': _changes(truth, table, predicted, table),
    }


def _decisions(previews, ids):
    counts = Counter(previews[i]['decision'] for i in ids)
    # A positive match for the saved class is evidence, not a proposed edit.
    supported = counts['unchanged'] + counts['suggest']
    return {'total': len(ids), 'counts': {k: counts[k] for k in DECISIONS},
            'supported': supported, 'coverage': _rate(supported, len(ids)),
            'abstained': len(ids) - supported, 'abstention_rate': _rate(len(ids) - supported, len(ids))}


def _preview_policy(truth, table, previews):
    if previews.keys() != table.keys():
        raise ValueError('Unpaired preview')
    predicted = {}
    groups = {level: set() for level in LEVELS}
    for i, preview in previews.items():
        predicted[i] = preview_prediction(table[i], preview)
        if preview['decision'] == 'suggest':
            groups[preview['confidence']].add(i)
    result = _policy(truth, table, predicted)
    result['decisions'] = {'assigned': _decisions(previews, table), 'scored': _decisions(previews, truth)}
    scored = result['decisions']['scored']
    supported_correct = sum(predicted[i] == label for i, label in truth.items()
                            if previews[i]['decision'] in ('suggest', 'unchanged'))
    scored['supported_correct'] = supported_correct
    scored['supported_accuracy'] = _rate(supported_correct, scored['supported'])
    scored['fallback_accuracy'] = _rate(result['correct'] - supported_correct, scored['abstained'])
    result['by_confidence'] = {level: _changes(truth, table, predicted, ids) for level, ids in groups.items()}
    return result


def build_metrics(truth, table, *, candidate, applied=None, baseline=None):
    """Compare exact primary labels. Only truth may omit assigned IDs (no consensus)."""
    if not table or not truth.keys() <= table.keys() or any(label not in LABELS for label in truth.values()):
        raise ValueError('Invalid reference cohort')
    policies = {'table': _policy(truth, table, table)}
    if baseline is not None:
        policies['baseline'] = _preview_policy(truth, table, baseline)
    policies['candidate'] = _preview_policy(truth, table, candidate)
    if applied is not None:
        policies['applied'] = _policy(truth, table, applied)
    return {'schema_version': 1, 'labels': list(LABELS), 'policies': policies}
