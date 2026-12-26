"""Calibrate frozen 983-game scores. No text, fresh labels or training libraries required."""
import hashlib
import json
import math
from pathlib import Path


CLASSES = tuple('ASRTPMND')
VIEW_KEYS = (('en', 'mini'), ('en', 'e5'), ('zh', 'mini'), ('zh', 'e5'))
PARAMS = Path(__file__).resolve().parents[1] / 'tests/fixtures/classification-confidence-model.json'
DIGEST = 'b8eb34709242fe866291531bee6c678e5432d33e4d78f99b91ce35eaa00f81a5'


def parameters():
    data = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError('Calibration file has changed')
    return json.loads(data)


def features(views, current, *, channels=4):
    """One row per class. View agreement is a feature, not independent evidence."""
    if current not in (*CLASSES, '-') or channels not in (2, 4) or len(views) != channels:
        raise ValueError('Unexpected table class or encoder count')
    winners = []
    for scores in views:
        if len(scores) != len(CLASSES) or any(type(v) not in (int, float) or not -100 <= v <= 100 for v in scores):
            raise ValueError('Expected eight finite model scores')
        top = max(scores)
        winners.append(scores.index(top) if scores.count(top) == 1 else None)
    return [(sum(col) / channels, winners.count(j) / channels, float(current == c))
            for j, (col, c) in enumerate(zip(zip(*views), CLASSES, strict=True))]


def _softmax(logits):
    offset = max(logits)
    nums = [math.exp(x - offset) for x in logits]
    total = sum(nums)
    return [x / total for x in nums]


def probabilities(x, coefficients):
    logits = [sum(a * b for a, b in zip(row, coefficients, strict=True)) for row in x]
    return dict(zip(CLASSES, _softmax(logits), strict=True))


def prediction_set(probs, cutoff):
    return [c for c in sorted(CLASSES, key=probs.get, reverse=True) if 1 - probs[c] <= cutoff]


def quantile(scores, alpha=0.10):
    """Split conformal order statistic. The caller must assess distribution shift separately."""
    if not scores or not 0 < alpha < 1 or any(not 0 <= s <= 1 for s in scores):
        raise ValueError('Invalid calibration scores')
    rank = math.ceil((1 - alpha) * (len(scores) + 1))
    return sorted(scores)[rank - 1] if rank <= len(scores) else 1.0


def _solve(matrix, rhs):
    # The L2 penalty makes the Hessian positive definite.
    a = [row + [b] for row, b in zip(matrix, rhs, strict=True)]
    for i, row in enumerate(a):
        pivot = row[i]
        if pivot <= 0:
            raise ValueError('Singular calibration system')
        a[i] = [v / pivot for v in row]
        for j in range(len(a)):
            if j != i:
                a[j] = [v - a[j][i] * p for v, p in zip(a[j], a[i], strict=True)]
    return [row[-1] for row in a]


def fit(examples, *, temperature_only=False):
    """Newton updates for mean multiclass log loss with a small fixed ridge penalty."""
    if not examples:
        raise ValueError('Missing calibration data')
    n = 1 if temperature_only else 3
    data = [([f[:n] for f in x], y) for x, y in examples]
    coef = fit_design(data, [0.0001] * n)
    if temperature_only and coef[0] <= 0:
        raise ValueError('Nonpositive temperature')
    return coef + [0.0] * (3 - n)


def fit_design(examples, penalties):
    """One shared coefficient per column, with a positive ridge for each."""
    n = len(penalties)
    if not examples or not n or any(not 0 < p < math.inf for p in penalties):
        raise ValueError('Invalid regularization or empty design')
    coef = [1.0] + [0.0] * (n - 1)
    data = [(x, CLASSES.index(y)) for x, y in examples]
    reg = [p * len(data) for p in penalties]
    for _ in range(35):
        grad = [r * z for r, z in zip(reg, coef, strict=True)]
        hessian = [[reg[i] * int(i == j) for j in range(n)] for i in range(n)]
        for x, y in data:
            probs = list(probabilities(x, coef).values())
            mean = [sum(p * row[i] for p, row in zip(probs, x)) for i in range(n)]
            for i in range(n):
                grad[i] += mean[i] - x[y][i]
                for j in range(n):
                    moment = sum(p * row[i] * row[j] for p, row in zip(probs, x))
                    hessian[i][j] += moment - mean[i] * mean[j]
        delta = _solve(hessian, grad)
        scale = max(1, max(map(abs, delta)) / 3)
        coef = [w - d / scale for w, d in zip(coef, delta)]
        if max(map(abs, grad)) < 1e-8:
            break
    else:
        raise ValueError('Calibration did not converge')
    return [round(v, 9) for v in coef]


def historical():
    """Extract only out-of-training 983-head scores from three earlier studies."""
    if __package__:
        from . import benchmark_learning as latest
    else:
        import benchmark_learning as latest

    prev = latest.old
    seen = {i for part in ('development', 'calibration', 'holdout') for i, *_ in prev.BASE._read(part)}
    sources = ((prev.prior, ()), (prev, (False,)), (prev, (True,)), (latest, ()))
    folds = []
    for source, args in sources:
        rows = source.predict(*args)
        marks = source.assess(rows, *args)
        if rows.keys() & seen:
            raise ValueError('Reused calibration game')
        seen.update(rows)
        examples = {}
        for i, row in rows.items():
            y = prev.BASE.consensus(marks[i][:2])
            if y == '?' or row['related']:
                continue
            evidence = row['evidence']
            # 3.12 trained new heads on 3.10/11. Those logits must never enter this fit.
            views = [evidence[lang]['scores'][name + '_983'] if source is prev.prior
                     else evidence[lang][name]['scores'] for lang, name in VIEW_KEYS]
            examples[i] = (features(views, row['result']['current']), y)
        folds.append(examples)
    if list(map(len, folds)) != [96, 72, 34, 60]:
        raise ValueError('Unexpected historical sample sizes')
    return folds


def reproduce():
    a, b, c, holdout = historical()
    train = list((a | b | c).values())
    temp = fit(train, temperature_only=True)
    joint = fit(train)
    residuals = [1 - probabilities(x, joint)[y] for x, y in holdout.values()]
    return dict(fit=len(train), calibration=len(residuals), temperature=temp, joint=joint,
                alpha=0.1, cutoff=math.ceil(quantile(residuals) * 1e12) / 1e12)


if __name__ == '__main__':
    print(json.dumps(reproduce(), indent=2))
