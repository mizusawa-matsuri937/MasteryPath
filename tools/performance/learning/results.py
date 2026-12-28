"""Retain warmups and all observations. Only include a missing metric as missing."""

import math

LIMITS = {
    "tutor": {"firstMs": 3000, "completeMs": 15000},
    "coach": {"completeMs": 20000},
    "map": {"completeMs": 30000},
    "ocr": {"completeMs": 5000},
}


def summarize(scenario: str, rows: list[dict], *, simulated: bool) -> dict:
    limits = LIMITS[scenario]
    warmups = [r for r in rows if r["warmup"]]
    actual = [r for r in rows if not r["warmup"]]
    counts = {
        code: sum(row["status"] == code for row in actual)
        for code in ("ok", "failure", "timeout", "degraded")
    }
    metrics = {}
    for field, limit in limits.items():
        values = sorted(float(r[field]) for r in actual if r.get(field) is not None)
        metrics[field] = {
            "n": len(values),
            "missing": len(actual) - len(values),
            "limitMs": limit,
            "maxMs": max(values, default=None),
            "p95Ms": values[math.ceil(0.95 * len(values)) - 1] if values else None,
            "aboveLimit": sum(v > limit for v in values),
        }
    return {
        "phase": "test-double" if simulated else "application",
        "warmups": len(warmups),
        "warmupFailures": sum(r["status"] != "ok" for r in warmups),
        "samples": len(actual),
        **counts,
        "metrics": metrics,
        "withinSampleLimits": not simulated
        and len(warmups) == 5
        and all(r["status"] == "ok" for r in warmups)
        and counts["ok"] == len(actual) == 20
        and all(x["n"] == 20 and x["aboveLimit"] == 0 for x in metrics.values()),
    }
