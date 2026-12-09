"""Precision@k, the constraint violation rate and the SUS score (EVAL_SPEC.md §2a.6, §2c.3, §2e)."""


def precision_at_k(returned: list, relevant: set, k: int) -> float | None:
    """
    The share of the top k that is relevant, k always the denominator: returning fewer dishes
    isn't rewarded. None when nothing is relevant (out of scope): undefined, not zero.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    if not relevant:
        return None
    return len(set(returned[:k]) & set(relevant)) / k


def mean_precision(values: list) -> float | None:
    """The mean over the queries where P@k is defined; None when it is defined for none."""
    defined = [v for v in values if v is not None]
    return sum(defined) / len(defined) if defined else None


def constraint_violation_rate(
    dishes: list[dict], unknown_as_violation: bool = True
) -> float | None:
    """
    The share of returned dishes that break a rule the query stated. Each item holds one dish's
    verdicts; a dish for a query with no rules holds none and is left out. A dish breaking several
    rules counts once. None when no dish was judged, so an empty result never reads as safe.
    """
    judged = [d for d in dishes if d]
    if not judged:
        return None
    bad = {"violation", "unknown"} if unknown_as_violation else {"violation"}
    return sum(any(v in bad for v in d.values()) for d in judged) / len(judged)


def sus_score(responses: list) -> float:
    """The System Usability Scale (Brooke, 1996): ten answers from 1 to 5, scored 0 to 100."""
    if len(responses) != 10:
        raise ValueError("SUS needs exactly 10 answers")
    for r in responses:
        if not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 5:
            raise ValueError(f"each SUS answer is a whole number from 1 to 5, not {r!r}")
    odd = sum(r - 1 for r in responses[0::2])
    even = sum(5 - r for r in responses[1::2])
    return 2.5 * (odd + even)
