from tools.performance.learning.results import summarize
from tools.performance.learning.samples import QUESTIONS, make_images


def rows():
    return [{"warmup": i < 5, "firstMs": 100, "completeMs": i * 100, "status": "ok"} for i in range(25)]


def test_keep_single_failure_max_p95_and_all_missing_times():
    data = rows()
    data[-1]["completeMs"] = 15001
    data[-2].update(status="timeout", firstMs=None, completeMs=None)
    data[-3].update(status="degraded")
    observed = summarize("tutor", data, simulated=False)
    assert observed["samples"] == 20 and observed["ok"] == 18 and observed["warmups"] == 5
    assert observed["degraded"] == observed["timeout"] == 1
    full = observed["metrics"]["completeMs"]
    assert (full["maxMs"], full["aboveLimit"], full["n"], full["p95Ms"]) == (15001, 1, 19, 15001)
    assert not observed["withinSampleLimits"]


def test_no_credit_for_stubs_or_incomplete_samples():
    assert not summarize("coach", rows(), simulated=True)["withinSampleLimits"]
    assert not summarize("map", rows()[:-1], simulated=False)["withinSampleLimits"]
    assert summarize("tutor", rows(), simulated=False)["withinSampleLimits"]


def test_synthetic_manifest(tmp_path):
    assert len(set(QUESTIONS)) == 20 and all(len(q) + 30 <= 100 for q in QUESTIONS)
    manifest = make_images(tmp_path / "images")
    assert len({m["sha256"] for m in manifest}) == 25
    assert sum(m["warmup"] for m in manifest) == 5
    assert all(0 < m["bytes"] <= 2_000_000 for m in manifest)
