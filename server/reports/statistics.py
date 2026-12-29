"""UC-11 的只读统计。个人进度来自作答快照，复习按首次实际到期的历史轮次反算。"""

import json
from collections import Counter
from sqlite3 import Connection, Row

from server.review.schedule import BEIJING_OFFSET, DAY, counts

from .disclosure import MINIMUM, frequencies, point_means
from .windows import Window, classroom_scope, personal_scope

_LATEST = """
    WITH ranked AS (
        SELECT a.learner_id,a.point_id,b.mastery,b.threshold,
               row_number() OVER(PARTITION BY a.learner_id,a.point_id
                                 ORDER BY b.saved_at DESC,b.sequence DESC) AS position
        FROM attempts a JOIN answers b ON b.attempt_id=a.id
        WHERE a.scope_id=:scope AND a.learner_id IN (SELECT value FROM json_each(:people))
          AND b.saved_at<:end AND b.result IN ('correct','incorrect')
    )
    SELECT r.learner_id,r.point_id,r.mastery,r.threshold,p.name,p.type,p.module_id,m.title AS module_title
    FROM ranked r JOIN points p ON p.id=r.point_id AND p.scope_id=:scope
    LEFT JOIN modules m ON m.id=p.module_id AND m.scope_id=p.scope_id
    WHERE r.position=1 ORDER BY m.ordinal,p.ordinal,p.id,r.learner_id
"""

_CAUSES = """
    SELECT m.learner_id,coalesce(v.cause,'未归类') AS cause
    FROM mistakes m JOIN mistake_revisions v ON v.mistake_id=m.id AND v.scope_id=m.scope_id
      AND v.revision=(SELECT max(h.revision) FROM mistake_revisions h
                      WHERE h.mistake_id=m.id AND h.scope_id=m.scope_id AND h.changed_at<:end)
    WHERE m.scope_id=:scope AND m.confirmed_at>=:start AND m.confirmed_at<:end
      AND m.learner_id IN (SELECT value FROM json_each(:people))
"""


def _students(db: Connection, scope: str, end: int) -> list[str]:
    # 当前任课权限与历史成员身份分别核对。退班和换角色后仍能复算过去的班级。
    rows = db.execute(
        """
        WITH roles AS (
            SELECT learner_id,new_role,row_number() OVER (
                PARTITION BY learner_id ORDER BY changed_at DESC,sequence DESC) AS seq
            FROM membership_history WHERE course_id=:scope AND changed_at<:end
        )
        SELECT learner_id FROM roles WHERE seq=1 AND new_role='STUDENT'
        UNION
        SELECT m.learner_id FROM course_members m
        WHERE m.course_id=:scope AND m.role='STUDENT' AND m.joined_at<:end
          AND NOT EXISTS (SELECT 1 FROM membership_history h
                          WHERE h.course_id=m.course_id AND h.learner_id=m.learner_id)
    """,
        {"scope": scope, "end": end},
    )
    return [r["learner_id"] for r in rows]


def _bindings(scope: str, span: Window, users: list[str]) -> dict:
    return {"scope": scope, "start": span.start, "end": span.end, "people": json.dumps(users)}


def _activity(db: Connection, learner: str, scope: str, span: Window) -> tuple[int, int]:
    # 同日多次判分都计入作答数。连续天数可回溯到统计期前，因此起点仅限制计数。
    rows = db.execute(
        """SELECT (b.saved_at + ?) / ? AS study_day,
                  count(CASE WHEN b.saved_at>=? THEN 1 END) AS graded
           FROM answers b JOIN attempts a ON a.id=b.attempt_id
           WHERE a.learner_id=? AND a.scope_id=? AND b.saved_at<?
             AND b.result IN ('correct','incorrect')
           GROUP BY study_day ORDER BY study_day DESC""",
        (BEIJING_OFFSET, DAY, span.start, learner, scope, span.end),
    )
    streak = total = 0
    last = (span.end - 1 + BEIJING_OFFSET) // DAY
    for row in rows:
        total += row["graded"]
        if row["study_day"] == last - streak:
            streak += 1
        elif not row["graded"]:
            break
    return total, streak


def _personal_point(row: Row) -> dict:
    mastery = row["mastery"] / 100
    return {
        "pointId": row["point_id"],
        "name": row["name"],
        "mastery": mastery,
        "mastered": mastery >= row["threshold"],
    }


def personal(db: Connection, learner: str, scope: str, span: Window) -> dict:
    selected = personal_scope(db, learner, scope)
    params = _bindings(scope, span, [learner])
    points = [_personal_point(r) for r in db.execute(_LATEST, params)]
    causes = Counter()
    if selected["kind"] == "COURSE":
        causes.update(r["cause"] for r in db.execute(_CAUSES, params))
    reviews = counts(db, learner, scope, span.start, span.end, now=span.now)
    reviews["rate"] = reviews["completed"] / reviews["due"] if reviews["due"] else None
    total, streak = _activity(db, learner, scope, span)
    return {
        "scope": selected,
        **span.labels(),
        "points": points,
        "causes": [
            {"name": name, "count": n}
            for name, n in sorted(causes.items(), key=lambda pair: (-pair[1], pair[0]))
        ],
        "reviews": reviews,
        "streakDays": streak,
        "gradedCount": total,
        "status": "READY" if points or causes or reviews["due"] else "EMPTY",
    }


def classroom(db: Connection, learner: str, scope: str, span: Window) -> dict:
    selected = classroom_scope(db, learner, scope)
    students = _students(db, scope, span.end)
    params = _bindings(scope, span, students)
    points, ph = point_means(db.execute(_LATEST, params))
    causes, ch = frequencies(
        ((r["cause"], r["learner_id"]) for r in db.execute(_CAUSES, params)), "其他错因（合并）"
    )
    # topic 在问题入库时由服务器从课程知识点取值。查询不读取问题或回答正文。
    asked = db.execute(
        """SELECT DISTINCT topic,learner_id FROM tutor_questions
                        WHERE scope_id=:scope AND created_at>=:start AND created_at<:end
                          AND learner_id IN (SELECT value FROM json_each(:people))""",
        params,
    )
    topics, th = frequencies(((r["topic"], r["learner_id"]) for r in asked), "其他提问主题（合并）")
    status = "READY" if points or causes or topics else ("HIDDEN" if ph or ch or th else "EMPTY")
    return {
        "scope": selected,
        **span.labels(),
        "points": points,
        "causes": causes,
        "topics": topics,
        "status": status,
        "hidden": {"points": ph, "causes": ch, "topics": th},
        "minimum": MINIMUM,
    }
