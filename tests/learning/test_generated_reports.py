"""#6 与 #5 联测，替换模型输出，使用正式授权、签发、判分、复习及教练数据库。"""

from unittest.mock import patch

from learning.coach import decision
from learning.tutor import cards
from tests.learning.test_coach_flow import API, RUNS, advance, checked, setup
from tests.learning.tutor.probe_correction import SAMPLE

BAD = {**SAMPLE, "correctAnswer": "FCFSX"}


def generate(client, ids, sample, status=201):
    with patch.object(cards, "generate", return_value=sample):
        return checked(client.post(f"{API}/practice", json={**ids, "kind": sample["kind"]}), status)


def submit(client, card, answer, status=200):
    return checked(
        client.post(f"{API}/attempts/submit", json={"attemptId": card["attemptId"], "answer": answer}),
        status,
    )


def report(client, card, status=201):
    return checked(
        client.post(
            f"{API}/feedback/report", json={"attemptId": card["attemptId"], "reason": "请复核判分依据。"}
        ),
        status,
    )


def retry(client, card, status=201):
    return checked(client.post(f"{API}/attempts/{card['attemptId']}/retry"), status)


def correct(client, record, updated):
    result = checked(client.post(f"{API}/feedback/reports/{record['id']}/correct", json=updated))
    assert result["status"] == "CORRECTED" and result["quarantined"]
    return result


def verify(client, record, answer, status=200):
    with patch.object(cards, "independent_answer", return_value=answer):
        return checked(client.post(f"{API}/feedback/reports/{record['id']}/review", json={}), status)


def test_same_grading_criteria_stay_blocked_and_repeated_review_follows_latest_version(tmp_path):
    with setup(tmp_path / "sample.db") as (client, clock, _, ids):
        first = generate(client, ids, BAD)
        sibling = generate(
            client, ids, {**BAD, "direction": "从术语的原文入手。", "explanation": "不同的合成解析。"}
        )
        assert first["cardVersion"] != sibling["cardVersion"]
        old = submit(client, sibling, "FCFS")
        assert old["result"] == "incorrect"

        record = report(client, first)
        assert record["quarantined"] and report(client, sibling)["id"] == record["id"]
        assert (
            retry(client, first, 409)["code"]
            == retry(client, sibling, 409)["code"]
            == "CARD_UNAVAILABLE"
        )
        assert generate(client, ids, BAD, 409)["code"] == "CARD_REPORTED"
        assert submit(client, first, "FCFS", 409)["code"] == "CARD_UNAVAILABLE"
        clock.now += 600_000
        [due] = checked(client.get(f"{API}/reviews"))["items"]
        url = f"{API}/reviews/{due['roundId']}/practice"
        assert checked(client.post(url), 409)["code"] == "CARD_UNAVAILABLE"
        assert checked(client.get(f"{API}/reviews"))["items"] == [due]
        # 冲突稿不可用，多次修改以后按最后一份复核。
        correct(client, record, {**SAMPLE, "correctAnswer": "FFFF"})
        assert verify(client, record, "FCFS", 409)["code"] == "REVIEW_CONFLICT"
        assert retry(client, sibling, 409)["code"] == "CARD_UNAVAILABLE"
        correct(client, record, SAMPLE)
        resolved = verify(client, record, "FCFS")
        approved = resolved["replacementVersion"]
        assert resolved["status"] == "RESOLVED" and not resolved["quarantined"]
        assert approved not in {first["cardVersion"], sibling["cardVersion"]}
        assert verify(client, record, "FCFS", 409)["code"] == "REPORT_CLOSED"
        assert retry(client, first)["cardVersion"] == retry(client, sibling)["cardVersion"] == approved
        assert checked(client.post(url), 201)["cardVersion"] == approved
        valid = generate(client, ids, {**SAMPLE, "direction": "不可信的附加提示"})
        assert valid["cardVersion"] == approved and submit(client, sibling, "FCFS") == old
        assert submit(client, valid, "FCFS")["direction"] == SAMPLE["direction"]
        assert generate(client, ids, BAD, 409)["code"] == "CARD_REPORTED"
        assert report(client, first, 409)["code"] == "CARD_UNAVAILABLE"
        # 复核后的题目也可再次报错。原始两张卡不能越过最新暂停状态。
        second = report(client, valid)
        assert second["id"] != record["id"]
        assert generate(client, ids, SAMPLE, 409)["code"] == "CARD_REPORTED"
        assert retry(client, sibling, 409)["code"] == "CARD_UNAVAILABLE"
        correct(client, second, {**SAMPLE, "explanation": "修订后的合成解析。"})
        latest = verify(client, second, "FCFS")["replacementVersion"]
        assert latest != approved
        assert retry(client, first)["cardVersion"] == retry(client, sibling)["cardVersion"] == latest
        assert generate(client, ids, SAMPLE)["cardVersion"] == latest
        assert generate(client, ids, BAD, 409)["code"] == "CARD_REPORTED"
        assert submit(client, sibling, "FCFS") == old


def test_same_single_choice_label_and_body_stop_waiting_coach_but_keep_unrelated_items(tmp_path):
    sample = {
        "kind": "SINGLE",
        "stem": "1 + 2 等于多少？",
        "correctAnswer": "A",
        "options": [{"label": "A", "text": "4"}, {"label": "B", "text": "3"}],
        "explanation": "待检查。",
    }
    with setup(tmp_path / "coach.db") as (client, _, _, ids):
        first = generate(client, ids, sample)
        unrelated = generate(client, ids, {**sample, "stem": "1 - 2 等于多少？"})
        self_card = checked(
            client.post(
                f"{API}/paths/{ids['scopeId']}/cards",
                json={
                    "pointId": ids["pointId"],
                    "kind": "SHORT",
                    "stem": sample["stem"],
                    "correctAnswer": "3",
                },
            ),
            201,
        )
        run = checked(client.post(RUNS, json=ids))
        proposal = decision.Decision(
            "QUIZ", "请作答。", card={**sample, "correctAnswer": "4", "direction": "按顺序计算。"}
        )
        with patch.object(decision, "decide", return_value=proposal):
            waiting = advance(client, run)
        pending = waiting["pendingCard"]
        assert pending["cardVersion"] != first["cardVersion"]
        record = report(client, first)
        after = checked(client.get(f"{RUNS}/{run['runId']}"))
        assert (
            after["status"] == "FAILED"
            and after["reason"] == "INVALID_CARD"
            and "pendingCard" not in after
        )
        assert submit(client, pending, "B", 409)["code"] == "CARD_UNAVAILABLE"
        assert retry(client, unrelated)["cardVersion"] == unrelated["cardVersion"]
        assert retry(client, self_card)["cardVersion"] == self_card["cardVersion"]
        corrected = {**sample, "correctAnswer": "B", "explanation": "两数之和为 3。"}
        correct(client, record, corrected)
        approved = verify(client, record, "3")["replacementVersion"]
        assert generate(client, ids, {**corrected, "correctAnswer": "3"})["cardVersion"] == approved
        revised = retry(client, pending)
        assert revised["cardVersion"] == approved and submit(client, revised, "B")["result"] == "correct"
        assert checked(client.get(f"{RUNS}/{run['runId']}"))["reason"] == "INVALID_CARD"


def test_sibling_transition_failure_rolls_back_entire_restore(tmp_path):
    with setup(tmp_path / "rollback.db") as (client, _, _, ids):
        first = generate(client, ids, BAD)
        sibling = generate(client, ids, {**BAD, "direction": "另一种提示。"})
        record = report(client, first)
        correct(client, record, SAMPLE)
        store = client.app.state.services.database
        with store.transaction(write=True) as db:
            db.execute("""CREATE TRIGGER fail_second BEFORE UPDATE OF status ON card_versions
            WHEN NEW.status='RETIRED' AND (SELECT count(*) FROM card_versions WHERE status='RETIRED')=1
            BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END""")
        assert verify(client, record, "FCFS", 503)["code"] == "STORAGE_UNAVAILABLE"
        with store.transaction(write=True) as db:
            assert db.execute("SELECT count(*) FROM card_versions").fetchone()[0] == 2
            assert (
                db.execute("SELECT count(*) FROM card_versions WHERE status='REPORTED'").fetchone()[0]
                == 2
            )
            assert db.execute("SELECT status FROM learning_reports").fetchone()[0] == "CORRECTED"
            db.execute("DROP TRIGGER fail_second")
        assert (
            retry(client, first, 409)["code"]
            == retry(client, sibling, 409)["code"]
            == "CARD_UNAVAILABLE"
        )
        approved = verify(client, record, "FCFS")["replacementVersion"]
        assert retry(client, first)["cardVersion"] == retry(client, sibling)["cardVersion"] == approved
