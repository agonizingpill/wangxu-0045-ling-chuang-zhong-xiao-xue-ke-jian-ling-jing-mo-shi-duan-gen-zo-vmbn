"""Estimate a smoothed next-heard category conditional on prior state and slot purpose."""
from collections import Counter, defaultdict
from hashlib import sha256
import json

from core.errors import DomainError
from domain.contracts import Heard


def fit(series):
    state_counts = defaultdict(Counter)
    purpose_counts = defaultdict(Counter)
    for timeline in series:
        previous = "start"
        for window in timeline:
            heard = window["heard"]
            if heard is not None:
                purpose_counts[window["purpose"]][heard] += 1
                state_counts[(window["purpose"], previous)][heard] += 1
            previous = heard or "unobserved"
    if len(series) < 6:
        raise DomainError(409, "Bell transition history needs six earlier days of this campus day type")
    return state_counts, purpose_counts, sha256(json.dumps(series, sort_keys=True).encode()).hexdigest()


def estimate(model, purpose, previous):
    local, pooled, _ = model
    counts = local[purpose, previous]
    source = "conditional"
    if sum(counts.values()) < 5:
        counts = pooled[purpose]
        source = "purpose_fallback"
    total = sum(counts.values())
    probs = {state.value: round((1 + counts[state.value]) / (total + len(Heard)), 6) for state in Heard}
    return probs, total, source
