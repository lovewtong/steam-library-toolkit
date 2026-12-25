"""Estimate Chinese action operability from the public 3.30 revised development probes."""
import argparse
import json
from math import fsum

if __package__:
    from .confidence_metrics import wilson
else:
    from confidence_metrics import wilson


STATES = {'Y': 'play', '?': 'review', 'N': 'block'}
MIN_SUPPORT = 15
MIN_LOWER = 0.8


def _rate(yes, total):
    return (yes + 1) / (total + 2)


def apply(model, status):
    """Estimate P(operable) from an explicitly supplied model. Only play can pass."""
    group = model['groups'][status]
    yes, no = group['yes'], group['no']
    support = yes + no
    interval = wilson(yes, support)
    lower = interval[0] if interval else 0.0
    return dict(probability=_rate(yes, support) if support else None, support=support, lower=lower,
                accepted=status == 'play' and support >= MIN_SUPPORT and lower >= MIN_LOWER)


def _leave_one_out(groups):
    """One probe per game. Remove its vote from both Laplace estimates before scoring."""
    yes = sum(g['yes'] for g in groups.values())
    n = sum(g['support'] for g in groups.values())
    losses, baseline = [], []
    for g in groups.values():
        for label, count in ((1, g['yes']), (0, g['no'])):
            if count:
                losses.append(count * (_rate(g['yes'] - label, g['support'] - 1) - label) ** 2)
                baseline.append(count * (_rate(yes - label, n - 1) - label) ** 2)
    return dict(games=n, brier=fsum(losses) / n if n else None,
                global_brier=fsum(baseline) / n if n else None)


def _fit(probes):
    groups = {s: dict(yes=0, no=0, unresolved=0) for s in STATES.values()}
    for prediction, (a, b) in probes:
        group = groups[STATES[prediction[1]]]
        # Actor agreement is a separate task. A predicted '?' is still a scored stratum.
        if a[1] == b[1] and a[1] in ('Y', 'N'):
            group['yes' if a[1] == 'Y' else 'no'] += 1
        else:
            group['unresolved'] += 1

    model = dict(groups=groups, probes=len(probes), min_support=MIN_SUPPORT, min_lower=MIN_LOWER)
    for status, group in groups.items():
        group.update(apply(model, status))
        # Measure mistakes of the original play/block decisions, before applying the gate.
        errors = {'play': group['no'], 'block': group['yes'], 'review': None}[status]
        group.update(decision_errors=errors, decision_risk=(
            errors / group['support'] if errors is not None and group['support'] else None))
    model.update(known=sum(g['support'] for g in groups.values()),
                 unresolved=sum(g['unresolved'] for g in groups.values()), loo=_leave_one_out(groups))
    return model


def build():
    """Load the pinned, one-per-game probes only on explicit request."""
    if __package__:
        from . import benchmark_action_agency as benchmark
    else:
        import benchmark_action_agency as benchmark

    revised = benchmark.samples()[2]
    return dict(**_fit(revised), source='3.30 revised development probes', reference='paired AI',
                limitations='Stratified by original actor and status. Rates on agreed probes may be biased '
                            'relative to all candidates. Leave-one-out holds the revised rules fixed.',
                independent_evaluation=False, human_verified=False, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.parse_args()
    try:
        print(json.dumps(build(), indent=2, allow_nan=False))
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
