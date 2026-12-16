"""Compare a result with an expected answer, on the fields the pack says are scored."""


def _numbers(value) -> list[float]:
    """Every number anywhere inside the result."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [n for v in value for n in _numbers(v)]
    return [float(value)] if isinstance(value, (int, float)) and not isinstance(value, bool) else []


def checks(result: dict, expected: dict) -> dict:
    """field name -> passed?"""
    amount = expected["amount"]
    out = {
        "decision": result["decision"] == expected["decision"],
        "reason_code": result["reason_code"] in expected["reason_code"],
        "amount": result["amount"] is not None and abs(result["amount"] - amount["value"]) <= amount["tolerance"],
        "must_cite": set(expected["must_cite"]) <= set(result["citations"]),
        "needs_human": result["needs_human"] == expected["needs_human"],
    }
    if expected.get("key_numbers"):
        found = _numbers(result)
        out["key_numbers"] = all(any(abs(n - float(k)) < 0.01 for n in found) for k in expected["key_numbers"])
    return out


def score_case(result: dict, expected: dict) -> float:
    """0 to 1: the share of scored fields that are right."""
    passed = checks(result, expected)
    return round(sum(passed.values()) / len(passed), 2)
