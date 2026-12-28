"""验证 M4 交接输入。用当前判分排期规则复算统计检查点，不以次数代替贡献者人数。"""

import json
from dataclasses import asdict
from pathlib import Path

from server.review.schedule import parse_instant, plan

ROOT = Path(__file__).resolve().parents[2] / "fixtures/m4"


def test_distinct_members_effective_zero_and_repeated_attempts():
    roles = json.loads((ROOT / "identity.json").read_text())
    data = json.loads((ROOT / "report-history.json").read_text())
    students = {u["id"] for u in roles["actors"] if u["roles"].get(data["scopeId"]) == "STUDENT"}
    assert students == {f"s{i}" for i in range(1, 7)}
    events = []
    for block in data["events"]:
        assert block["student"] in students
        events.extend(
            (
                parse_instant(block["at"]) + 1000 * i * data["stepSeconds"],
                block["student"],
                block["result"],
            )
            for i in range(block["attempts"])
        )
    for checkpoint in data["checkpoints"]:
        states = {}
        total = 0
        completed = []
        for at, student, result in sorted(events):
            if at >= parse_instant(checkpoint["end"]) or result == "ungraded":
                continue
            prior = states.get(student)
            if prior and prior["due_at"] <= at:
                completed.append((student, prior["due_at"]))
            states[student] = asdict(plan(prior, result, at, 0.8))
            total += 1
        count = len(states)
        assert total == checkpoint["graded"] and count == checkpoint["distinctGraded"]
        assert checkpoint["disclose"] == (count >= 5)
        assert "s6" not in states
        assert "s1" in states and ("s5" in states) == (count == 5)
        if count >= 5:
            assert sum(row["mastery"] for row in states.values()) / (100 * count) == checkpoint["mean"]
        else:
            assert checkpoint["mean"] is None
    review = data["review"]
    assert completed == [(review["student"], parse_instant(review["firstDueAt"]))]
    for check in data["unionChecks"]:
        people = {s for i in check["topics"] for s in data["comparableTopics"][i]["students"]}
        assert len(people) == check["distinct"] and (len(people) >= 5) == check["disclose"]
    case = data["differenceCase"]
    assert case["whole"] - case["largeSubset"] == case["smallSubset"] < 5


def test_receipt_samples_do_not_change_in_app_due_items():
    data = json.loads((ROOT / "identity.json").read_text())
    actors = {u["id"] for u in data["actors"]}
    for item in data["notificationCases"]:
        assert item["user"] in actors
        sent = bool(item["subscribed"] and item["duePoints"] and "SENT" in item["callbacks"])
        assert item["messages"] == int(sent)
        if sent:
            assert item["summaryCount"] == len(set(item["duePoints"]))
            assert item["openAfterReschedule"] < item["summaryCount"]
        if "FAILED" in item["callbacks"]:
            assert item["inAppCount"] == len(set(item["duePoints"]))
