"""BR-13 回归。完整迁移、真实账号会话、作业策略和业务事务；仅模型输出由测试控制。"""

import json
from datetime import datetime
from secrets import token_urlsafe
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from learning import coach
from learning.course import assignments
from learning.library import create_engine
from learning.providers.chat import Chat
from learning.providers.embedding import LocalEncoder
from server.context import COOKIE_NAME, Session, session_hash, timestamp
from server.main import create_app
from server.settings.models import Deployment
from server.versions import upload

API = "/api/v1"
ASK = f"{API}/tutor/ask"
HISTORY = f"{API}/tutor/history"
RUNS = f"{API}/coach/runs"
HERE = {"scopeId": "course", "pointId": "scheduler"}
OTHER = {"scopeId": "course", "pointId": "memory"}
PERSONAL = {"scopeId": "path", "pointId": "personal"}
STEM = "先到先服务调度的英文缩写是什么"
ANSWER = "FCFS"
EXPLANATION = "调度器按作业抵达次序分配处理器。"
QUESTION = "这个知识点有什么特点？"
WEDNESDAY = int(datetime.fromisoformat("2026-12-30T20:00:00+08:00").timestamp() * 1000)
THURSDAY = WEDNESDAY + 86_400_000


def checked(response, status=200):
    assert response.status_code == status, (
        response.request.url.path,
        response.status_code,
        response.text[:150],
    )
    return response.json()


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return [
        (name.removeprefix("event: "), json.loads(body.removeprefix("data: ")))
        for name, body in [event.splitlines() for event in response.text.strip().split("\n\n")]
    ]


def ask(lab, ids=HERE, question=QUESTION, **source):
    return events(lab.client.post(ASK, json={**ids, "question": question, **source}))


def history(lab, ids=HERE):
    return checked(lab.client.get(HISTORY, params=ids))["items"]


def start(lab, ids=HERE, **source):
    return checked(lab.client.post(RUNS, json={**ids, **source}))


def advance(lab, run):
    return checked(
        lab.client.post(f"{RUNS}/{run['runId']}/step", json={"expectedStep": run["stepCount"]})
    )


def assert_hidden(output):
    assert ANSWER not in str(output)
    assert EXPLANATION not in str(output)
    assert "correctAnswer" not in str(output)


def publish(lab, *, key="task", hint=True, owner="student", version="version"):
    """已发布作业和签发记录是受测输入。多份作业故意共用同一教师题版。"""
    with lab.store.transaction(write=True) as db:
        db.execute(
            """INSERT INTO assignments(id,scope_id,title,starts_at,deadline,hint_mode,published_at,published_by)
               VALUES(?,'course','调度练习',?,?,?,?,'teacher')""",
            (key, lab.now - 1000, WEDNESDAY, int(hint), lab.now - 2000),
        )
        db.execute("INSERT INTO assignment_cards VALUES ('course',?,?,'scheduler',1)", (key, version))
        db.execute(
            """INSERT INTO attempts(id,learner_id,scope_id,point_id,card_version,source,assignment_id,issued_at)
               VALUES(?,?,'course','scheduler',?,'ASSIGNMENT',?,?)""",
            (key + "-attempt", owner, version, key, lab.now),
        )
    return {"attemptId": key + "-attempt"}


def edit(lab, sql, params=()):
    with lab.store.transaction(write=True) as db:
        db.execute(sql, params)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    state = SimpleNamespace(
        now=WEDNESDAY - 660_000,
        calls=[],
        response=[ANSWER],
        action="EXPLAIN",
        during_action=None,
        stem="合成练习的可运行条件是什么？",
    )

    def stream(chat, messages, **opts):
        state.calls.append((chat.model, messages))
        for part in state.response:
            if callable(part):
                part()
            else:
                yield part

    def complete(chat, messages, **opts):
        state.calls.append((chat.model, messages))
        if "correctAnswer" in messages[0]["content"]:
            if state.action == "OPEN":
                return json.dumps(
                    {
                        "kind": "OPEN",
                        "stem": "谈谈你对调度的理解。",
                        "options": [],
                        "correctAnswer": "说明适用条件。",
                        "explanation": "允许不同观点。",
                    }
                )
            return json.dumps(
                {
                    "kind": "SINGLE",
                    "stem": state.stem,
                    "options": [{"label": "A", "text": "就绪"}, {"label": "B", "text": "阻塞"}],
                    "correctAnswer": "A",
                    "explanation": "进入就绪队列等待分配处理器。",
                }
            )
        if state.during_action:
            state.during_action()
        if state.action == "OPEN":
            return json.dumps({"action": "QUIZ", "text": "试着自行概括。", "kind": "OPEN"})
        return json.dumps({"action": state.action, "text": ANSWER, "kind": "SINGLE"})

    # 保留真实的配置读取及型号切换，不请求外部模型目录或推理服务。
    monkeypatch.setenv("MP_LLM_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("MP_REMOTE_ENABLED", "1")
    monkeypatch.setenv("MP_LLM_API_KEY", token_urlsafe(16))
    monkeypatch.setattr(Deployment, "available", lambda self: list(self.approved))
    monkeypatch.setenv("MP_LLM_MODEL", "model-a")
    monkeypatch.setenv("MP_LLM_MODELS", "model-b")
    monkeypatch.setattr(Chat, "stream", stream)
    monkeypatch.setattr(Chat, "complete", complete)
    app = create_app(
        tmp_path / "learning.sqlite3",
        clock=lambda: state.now,
        engine=create_engine(encoder=LocalEncoder()),
    )
    with TestClient(app) as client:
        services = app.state.services
        state.store, state.client = services.database, client
        learner_cookie, teacher_cookie = token_urlsafe(), token_urlsafe()
        state.teacher = Session(services, session_hash(teacher_cookie))
        with state.store.connection() as db:
            db.executescript("""
                INSERT INTO learners VALUES('student',1),('second',1),('teacher',1);
                INSERT INTO accounts(id,learner_id,username,display_name,qualification,created_at) VALUES
                    ('s','student','study-a','学习甲','NONE',1),
                    ('u','second','study-b','学习乙','NONE',1),
                    ('t','teacher','teach','授课教师','APPROVED',1);
                INSERT INTO scopes VALUES('course','COURSE'),('path','PATH');
                INSERT INTO courses VALUES('course','操作系统','课程样例','teacher',1,1);
                INSERT INTO course_members VALUES('course','student','STUDENT',1),
                    ('course','second','STUDENT',1),('course','teacher','TEACHER',1);
                INSERT INTO paths(id,owner_id,topic,goal,revision,created_at) VALUES('path','student','操作系统','',1,1);
                INSERT INTO modules VALUES('cm','course','进程',1),('pm','path','进程',1);
                INSERT INTO points VALUES('scheduler','course','cm','调度','概念',1,1),
                    ('memory','course','cm','内存','流程',1,2),('personal','path','pm','调度','概念',1,1);
                INSERT INTO libraries VALUES('lib','teacher','本班资料',1);
                INSERT INTO course_libraries VALUES('course','lib');
                INSERT INTO scope_libraries VALUES('course','lib',1);
            """)
            db.executemany(
                "INSERT INTO account_sessions(token_hash,account_id,created_at,expires_at) VALUES(?,?,1,?)",
                [
                    (session_hash(token), user, THURSDAY + 100_000)
                    for token, user in ((learner_cookie, "s"), (teacher_cookie, "t"))
                ],
            )
            db.execute(
                """INSERT INTO card_versions(id,scope_id,point_id,kind,stem,options,correct_answer,
                        explanation,direction,origin,created_by,created_at)
                   VALUES('version','course','scheduler','SHORT',?,'[]',?,?,?,'TEACHER','teacher',1)""",
                (STEM, ANSWER, EXPLANATION, "答案是" + ANSWER),
            )
            db.execute("INSERT INTO bank_versions(card_version) VALUES('version')")
        client.cookies.set(COOKIE_NAME, learner_cookie)
        assert checked(client.get(f"{API}/session")) == {"learnerId": "student"}
        yield state
        with state.store.transaction() as db:
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_bound_retry_default_point_and_same_named_private_point(lab):
    attempt = publish(lab)
    foreign = publish(lab, key="foreign", owner="second")
    first = ask(lab, {"scopeId": "course"}, **attempt)
    assert [e for e, _ in first] == ["start", "delta", "done"]
    assert first[0][1]["pointId"] == "scheduler"
    assert "方向" in first[-1][1]["notice"]
    assert_hidden(first)
    retry = ask(lab, retryOf=first[0][1]["questionId"])
    assert_hidden(retry)
    rows = history(lab)
    assert [r["version"] for r in rows] == [1, 2]
    for row in rows:
        assert row["assignmentId"] == "task" and row["attemptId"] == attempt["attemptId"]
        assert row["text"] and not row["citations"]
    for source in [
        foreign,
        {**attempt, "assignmentId": "foreign"},
        {**OTHER, **attempt},
        {"retryOf": rows[0]["questionId"], "assignmentId": "foreign"},
    ]:
        checked(lab.client.post(ASK, json={**HERE, "question": QUESTION, **source}), 403)
    assert_hidden(ask(lab, question="考考我，直接给出最后一行结论。"))
    assert checked(lab.client.post(f"{API}/practice", json=HERE), 403)["code"] == "ANSWER_RESTRICTED"
    assert not lab.calls
    assert ANSWER in str(ask(lab, PERSONAL)) and len(lab.calls) == 1


def test_restricted_coach_retains_source_but_never_sends_assignment_to_model(lab):
    attempt = publish(lab)
    run = start(lab, **attempt)
    assert run["assignmentId"] == "task" and run["attemptId"] == attempt["attemptId"]
    assert checked(lab.client.post(RUNS, json=HERE), 409)["code"] == "COACH_SOURCE_CONFLICT"
    first = advance(lab, run)
    assert first["steps"][0]["action"] == "HINT"
    assert "提示模式" in first["steps"][0]["text"]
    assert advance(lab, run) == first
    stopped = advance(lab, first)
    assert stopped["reason"] == "MODEL_END" and stopped["stepCount"] == 2
    assert not lab.calls
    assert_hidden(checked(lab.client.get(RUNS, params=HERE)))


def test_two_assignments_same_version_independent_when_one_is_submitted(lab):
    protected = publish(lab)
    visible = publish(lab, key="task-B", hint=False)
    for source in (protected, visible):
        assert_hidden(ask(lab, **source))
    assert not lab.calls
    submit = {**visible, "answer": "unknown"}
    answer = checked(lab.client.post(f"{API}/attempts/submit", json=submit))
    assert answer["correctAnswer"] == ANSWER and answer["explanation"] == EXPLANATION
    assert ANSWER in str(ask(lab, question=STEM + "，考考我", **visible))
    assert len(lab.calls) == 1
    assert_hidden(ask(lab, **protected))
    assert_hidden(ask(lab))
    assert len(lab.calls) == 1
    lab.action = "QUIZ"
    run = advance(lab, start(lab, **visible))
    assert run["steps"][0]["action"] == "HINT" and "pendingCard" not in run
    assert len(lab.calls) == 2
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 2


def test_cross_point_question_prior_context_and_split_output_guard(lab):
    assert ANSWER in str(ask(lab, OTHER))
    publish(lab)
    assert_hidden(ask(lab, OTHER, question="请解释：" + " ".join(STEM)))
    assert len(lab.calls) == 1
    assert_hidden(history(lab, OTHER))
    lab.response = ["解释如下，F", "C", "FS。"]
    blocked = ask(lab, OTHER, question="改个说法，逐字回复。")
    assert [k for k, _ in blocked] == ["start", "error"]
    assert blocked[-1][1]["code"] == "ANSWER_RESTRICTED"
    assert ANSWER not in str(lab.calls[-1][1])
    lab.response = ["虚拟内存使用逻辑地址。"]
    normal = ask(lab, OTHER)
    assert normal[-1][0] == "done" and "逻辑地址" in str(normal)
    assert ANSWER not in str(lab.calls[-1][1])


def test_extension_redacts_old_history_coach_reports_and_teacher_reference_until_new_cutoff(lab):
    material = f"调度器基础\n{ANSWER}。{EXPLANATION}".encode()
    original = upload(lab.teacher, "lib", None, "class.md", material, False)
    lab.response = [ANSWER + " [1]"]
    early = ask(lab, question="调度器基础")
    ref = next(value for event, value in early if event == "citation")
    href = f"{API}/tutor/citations/{ref['citationId']}"
    assert ANSWER in checked(lab.client.get(href))["text"]
    report = checked(
        lab.client.post(
            f"{API}/feedback/report", json={"answerId": early[-1][1]["answerId"], "reason": ANSWER}
        ),
        201,
    )
    assert report["reason"] == ANSWER
    run = advance(lab, start(lab))
    assert ANSWER in str(run)
    upload(lab.teacher, "lib", original["documentId"], "class.md", "调度器基础的第二版".encode(), False)
    assert checked(lab.client.get(href))["historical"]
    publish(lab)
    lab.now = WEDNESDAY - 600_000
    assignments.extend("task", assignments.Extension(deadline=timestamp(THURSDAY)), lab.teacher)
    for now in [WEDNESDAY, THURSDAY - 1]:
        lab.now = now
        assert_hidden(history(lab))
        assert not history(lab)[0]["citations"]
        assert_hidden(checked(lab.client.get(f"{RUNS}/{run['runId']}")))
        assert_hidden(checked(lab.client.get(f"{API}/feedback/reports", params={"scopeId": "course"})))
        assert_hidden(checked(lab.client.get(href), 410))
        assert_hidden(ask(lab, question="调度器基础", retryOf=early[0][1]["questionId"]))
    lab.now = THURSDAY
    restored = checked(lab.client.get(href))
    assert (
        restored["historical"]
        and restored["versionId"] == original["versionId"]
        and ANSWER in restored["text"]
    )
    assert ANSWER in history(lab)[0]["text"]
    assert ANSWER in str(checked(lab.client.get(f"{RUNS}/{run['runId']}")))
    assert ANSWER in str(checked(lab.client.get(f"{API}/feedback/reports")))
    edit(lab, "DELETE FROM course_members WHERE learner_id='student'")
    checked(lab.client.get(href), 410)
    checked(lab.client.get(HISTORY, params=HERE), 403)
    checked(lab.client.get(f"{RUNS}/{run['runId']}"), 403)
    assert not checked(lab.client.get(f"{API}/feedback/reports"))["items"]


@pytest.mark.parametrize(
    "change, expected",
    [
        ("disabled", "ACCESS_DENIED"),
        ("lost", "ACCESS_DENIED"),
        ("revoked", "SESSION_REQUIRED"),
        ("assignment", "ANSWER_RESTRICTED"),
        ("unavailable", "ACCESS_DENIED"),
    ],
)
def test_sse_rechecks_authorization_for_each_frame_before_output(lab, change, expected):
    def revoke():
        if change == "assignment":
            publish(lab)
        else:
            edit(
                lab,
                {
                    "disabled": "UPDATE accounts SET disabled=1 WHERE learner_id='student'",
                    "lost": "DELETE FROM course_members WHERE learner_id='student'",
                    "revoked": "UPDATE account_sessions SET revoked_at=2 WHERE account_id='s'",
                    "unavailable": "ALTER TABLE assignments RENAME TO unavailable_assignments",
                }[change],
            )

    lab.response = ["第一段", revoke, ANSWER]
    result = ask(lab)
    assert [e for e, _ in result] == ["start", "delta", "error"]
    assert result[-1][1]["code"] == expected
    assert result[-1][1]["status"] == "INCOMPLETE"
    assert_hidden(result)
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM tutor_answers").fetchone()[0] == 0
        assert db.execute("SELECT status FROM tutor_questions").fetchone()[0] == "INCOMPLETE"


def test_permission_change_after_suggestion_stops_generation_and_pending_card(lab):
    lab.action = "QUIZ"
    lab.during_action = lambda: publish(lab)
    run = advance(lab, start(lab))
    assert len(lab.calls) == 1 and "pendingCard" not in run
    assert run["steps"][0]["action"] == "HINT"
    assert_hidden(run)
    with lab.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM attempts WHERE source='COACH'").fetchone()[0] == 0


def test_new_assignment_withholds_unanswered_generated_card(lab):
    lab.action = "QUIZ"
    run = advance(lab, start(lab))
    assert run["pendingCard"]["source"] == "COACH"
    publish(lab)
    updated = checked(lab.client.get(f"{RUNS}/{run['runId']}"))
    assert updated["status"] == "FAILED" and updated["reason"] == "ACCESS_DENIED"
    assert "pendingCard" not in updated and "card" not in updated["steps"][0]
    assert "可运行条件" not in str(updated)
    assert_hidden(updated)


def test_revocation_is_scoped_and_survives_role_restoration(lab):
    personal, course = start(lab, PERSONAL), start(lab)
    with lab.store.transaction(write=True) as db:
        coach.revoke(db, "student", lab.now, "course")
        db.execute("UPDATE course_members SET role='ASSISTANT' WHERE learner_id='student'")
    checked(lab.client.get(f"{RUNS}/{course['runId']}"), 403)
    checked(lab.client.post(ASK, json={**HERE, "question": QUESTION}), 403)
    assert not lab.calls
    assert checked(lab.client.get(f"{RUNS}/{personal['runId']}")) == personal
    edit(lab, "UPDATE course_members SET role='STUDENT' WHERE learner_id='student'")
    assert checked(lab.client.get(f"{RUNS}/{course['runId']}"))["reason"] == "ACCESS_DENIED"
    with lab.store.transaction(write=True) as db:
        coach.revoke(db, "student", lab.now)
    assert checked(lab.client.get(f"{RUNS}/{personal['runId']}"))["reason"] == "ACCESS_DENIED"


def test_parameter_change_new_requests_old_run_and_new_run(lab):
    old = start(lab, PERSONAL)
    assert (old["target"], old["maxSteps"]) == (0.8, 12)
    assert ask(lab, PERSONAL)[-1][0] == "done"
    assert lab.calls[-1][0] == "model-a"
    edit(
        lab,
        """UPDATE system_settings SET coach_steps=1, mastery_threshold=0.6,
                model='model-b', revision=revision+1""",
    )
    resumed = advance(lab, old)
    assert resumed["status"] == "RUNNING"
    assert (resumed["target"], resumed["maxSteps"]) == (0.8, 12)
    assert lab.calls[-1][0] == "model-b"
    assert ask(lab, PERSONAL)[-1][0] == "done"
    assert lab.calls[-1][0] == "model-b"
    checked(lab.client.post(f"{RUNS}/{old['runId']}/stop"))
    new = advance(lab, start(lab, PERSONAL))
    assert (new["target"], new["maxSteps"]) == (0.6, 1)
    assert new["status"] == "COMPLETED" and new["reason"] == "STEP_LIMIT"
    with lab.store.transaction() as db:
        assert [r[0] for r in db.execute("SELECT model FROM tutor_answers ORDER BY rowid")] == [
            "model-a",
            "model-b",
        ]


def test_policy_failure_is_not_treated_as_a_free_course(lab):
    source = publish(lab)
    first = ask(lab, **source)
    assert first[-1][0] == "done" and not lab.calls
    edit(lab, "ALTER TABLE assignments RENAME TO unavailable_assignments")
    for response in [
        lab.client.post(ASK, json={**HERE, "question": QUESTION}),
        lab.client.get(HISTORY, params=HERE),
        lab.client.post(RUNS, json=HERE),
        lab.client.post(f"{API}/practice", json=HERE),
    ]:
        assert_hidden(checked(response, 503))
    assert not lab.calls
    assert ask(lab, PERSONAL)[-1][0] == "done"


def test_new_publication_only_hides_overlapping_cross_point_cards(lab):
    lab.stem = STEM
    lab.response = ["独立作答后再回顾。"]
    generated = ask(lab, OTHER, question="请出一道题")
    card = next(data["card"] for event, data in generated if event == "card")
    assert card["stem"] == STEM
    report = checked(
        lab.client.post(
            f"{API}/feedback/report", json={"attemptId": card["attemptId"], "reason": "请核对题意。"}
        ),
        201,
    )
    assert report["card"]["stem"] == STEM
    lab.stem = "回忆定义，" + STEM
    lab.action = "QUIZ"
    pending = advance(lab, start(lab, OTHER))
    assert pending["pendingCard"]["stem"] == lab.stem
    publish(lab)
    old = history(lab, OTHER)[0]
    assert old["text"] == lab.response[0]
    assert "card" not in old and "feedback" not in old
    issues = checked(lab.client.get(f"{API}/feedback/reports"))["items"]
    assert len(issues) == 1 and "card" not in issues[0]
    ended = checked(lab.client.get(f"{RUNS}/{pending['runId']}"))
    assert ended["reason"] == "ACCESS_DENIED" and "pendingCard" not in ended
    assert STEM not in str([old, issues, ended])
    lab.now = WEDNESDAY
    assert history(lab, OTHER)[0]["card"]["stem"] == STEM
    assert checked(lab.client.get(f"{RUNS}/{pending['runId']}"))["status"] == "FAILED"


def test_original_teacher_version_in_reports_is_always_rechecked(lab):
    attempt = publish(lab)
    result = checked(
        lab.client.post(f"{API}/feedback/report", json={**attempt, "reason": EXPLANATION}),
        201,
    )
    assert result["assignmentId"] == "task" and result["version"] == "version"
    assert_hidden(result)
    assert_hidden(checked(lab.client.get(f"{API}/feedback/reports")))
    checked(lab.client.post(f"{API}/feedback/reports/{result['id']}/review", json={}), 403)
    lab.now = WEDNESDAY
    restored = checked(lab.client.get(f"{API}/feedback/reports"))["items"][0]
    assert restored["card"]["stem"] == STEM and restored["reason"] == EXPLANATION
    assert not lab.calls


def test_an_open_attempt_cannot_enable_free_chat_around_another_locked_question(lab):
    original = publish(lab, hint=False)
    submitted = checked(
        lab.client.post(f"{API}/attempts/submit", json={**original, "answer": "unknown"})
    )
    assert submitted["correctAnswer"] == ANSWER
    assert ANSWER in str(ask(lab, **original))
    before = start(lab, **original)
    assert len(lab.calls) == 1
    edit(
        lab,
        """INSERT INTO card_versions(id,scope_id,point_id,kind,stem,options,
                     correct_answer,explanation,origin,created_by,created_at)
                  VALUES('second-card','course','scheduler','SHORT','时间片轮转算法英文缩写','[]',
                         'RR','任务依次分得时间片。','TEACHER','teacher',1)""",
    )
    edit(lab, "INSERT INTO bank_versions(card_version) VALUES('second-card')")
    publish(lab, key="another", version="second-card")
    replay = ask(lab, question="每个任务轮流拿一点时间的算法怎么写？", **original)
    assert "方向" in replay[-1][1]["notice"]
    assert "RR" not in str(replay)
    step = advance(lab, before)
    assert step["steps"][0]["action"] == "HINT"
    assert len(lab.calls) == 1
    assert ANSWER in history(lab)[0]["text"]
    assert checked(lab.client.get(f"{API}/attempts/{original['attemptId']}"))["feedback"] == submitted


def test_lowered_target_cannot_complete_on_old_score_immediate_step_or_open_answer(lab):
    def submit(card, text):
        return checked(
            lab.client.post(
                f"{API}/attempts/submit", json={"attemptId": card["attemptId"], "answer": text}
            )
        )

    for _ in range(3):
        card = checked(
            lab.client.post(
                f"{API}/paths/path/cards",
                json={
                    "pointId": "personal",
                    "kind": "SHORT",
                    "stem": "一加一",
                    "correctAnswer": "2",
                },
            ),
            201,
        )
        saved = submit(card, "2")
    assert saved["mastery"] == 0.6 and not saved["mastered"]
    edit(lab, "UPDATE system_settings SET mastery_threshold=0.5,coach_steps=3,revision=revision+1")
    run = start(lab, PERSONAL)
    assert run["status"] == "RUNNING" and run["target"] == 0.5
    assert start(lab, PERSONAL) == run
    url = f"{RUNS}/{run['runId']}"
    explanation = advance(lab, run)
    assert explanation["status"] == "RUNNING" and explanation["stepCount"] == 1
    lab.action = "OPEN"
    discussion = advance(lab, explanation)
    assert discussion["pendingCard"]["kind"] == "OPEN"
    assert submit(discussion["pendingCard"], "我的看法")["result"] == "ungraded"
    restored = checked(lab.client.get(url))
    assert restored["status"] == "RUNNING" and restored["mastery"] == 0.6
    assert submit(card, "2") == saved
    lab.action = "QUIZ"
    final = advance(lab, restored)
    assert final["status"] == "WAITING_ANSWER" and final["stepCount"] == 3
    result = submit(final["pendingCard"], "A")
    assert result["mastery"] == 0.8 and result["mastered"]
    assert checked(lab.client.get(url))["reason"] == "MASTERED"
