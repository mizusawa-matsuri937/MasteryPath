"""离线合成历史。仅测试库使用；从不给运行服务挂接示例账号或题卡。"""

from datetime import datetime
from sqlite3 import Connection

from server.assessment import issue
from server.context import identifier
from server.review import schedule, snapshot

START = schedule.parse_instant("2026-12-01T00:00:00+08:00")
END = schedule.parse_instant("2026-12-30T23:59:59.999+08:00")
NAMES = ["进程调度", "进程的同步与互斥", "死锁预防", "虚拟内存和页面置换", "文件系统", "中断与异常"]
PEOPLE = ["teacher", "helper", "admin", *(f"s{i}" for i in range(1, 7))]


def instant(day: int, hour: int = 19, minute: int = 0) -> int:
    return schedule.parse_instant(datetime(2026, 12, day, hour, minute).isoformat() + "+08:00")


def seed(db: Connection):
    # DEV-011 独立分支没有并行开发的迁移 011。仅临时样例库提供相同列，
    # 集成环境直接使用正式迁移与外键。生产代码不使用降级数据表。
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='mistakes'").fetchone():
        db.execute("""CREATE TABLE mistakes(id TEXT PRIMARY KEY,learner_id TEXT,scope_id TEXT,point_id TEXT,
                      stem TEXT,answer TEXT,cause TEXT,source TEXT,revision INTEGER DEFAULT 1,
                      confirmed_at INTEGER,updated_at INTEGER,deleted_at INTEGER)""")
        db.execute("""CREATE TABLE mistake_revisions(mistake_id TEXT,revision INTEGER,scope_id TEXT,
                      point_id TEXT,stem TEXT,answer TEXT,cause TEXT,changed_at INTEGER,
                      PRIMARY KEY(mistake_id,revision))""")
    for person in PEOPLE:
        db.execute("INSERT INTO learners VALUES (?,?)", (person, START))
        db.execute(
            """INSERT INTO accounts(id,learner_id,username,display_name,is_admin,qualification,created_at)
                      VALUES(?,?,?,?,?,?,?)""",
            (
                person + "-account",
                person,
                person,
                "合成用户" + person,
                int(person == "admin"),
                "APPROVED" if person == "teacher" else "NONE",
                START,
            ),
        )
    db.execute("INSERT INTO scopes VALUES('alpha','COURSE')")
    db.execute(
        """INSERT INTO courses(id,name,term,teacher_id,created_at)
                  VALUES('alpha','操作系统 · 示例教学班','秋季','teacher',?)""",
        (START,),
    )
    for person in PEOPLE:
        if person == "admin":
            continue
        role = {"teacher": "TEACHER", "helper": "ASSISTANT"}.get(person, "STUDENT")
        db.execute("INSERT INTO course_members VALUES('alpha',?,?,?)", (person, role, START))
        db.execute(
            """INSERT INTO membership_history(course_id,learner_id,new_role,changed_by,changed_at)
                      VALUES('alpha',?,?,'teacher',?)""",
            (person, role, START),
        )
    db.execute("INSERT INTO modules VALUES ('section','alpha','系统原理',1)")
    for i, name in enumerate(NAMES, 1):
        db.execute("INSERT INTO points VALUES (?,'alpha','section',?,'概念',1,?)", (f"p{i}", name, i))


def answer(db: Connection, student: str, point: str, when: int, result: str) -> dict:
    card = issue(
        db,
        learner_id=student,
        scope_id="alpha",
        point_id=point,
        now=when,
        source="TUTOR",
        card={
            "kind": "OPEN" if result == "ungraded" else "SHORT",
            "stem": "合成题面不可披露",
            "correctAnswer": "未公开判据",
        },
    )
    key = card["attemptId"]
    previous = snapshot(db, student, "alpha", point)
    planned = schedule.plan(previous, result, when, 0.80) if result != "ungraded" else None
    db.execute(
        """INSERT INTO answers(attempt_id,answer,result,saved_at,mastery,threshold,factor,
                  consecutive_success,interval_days,due_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            "个人答文不可披露",
            result,
            when,
            planned.mastery if planned else None,
            0.8,
            planned.factor if planned else None,
            planned.consecutive_success if planned else None,
            planned.interval_days if planned else None,
            planned.due_at if planned else None,
        ),
    )
    if planned:
        binding = db.execute("SELECT * FROM attempts WHERE id=?", (key,)).fetchone()
        schedule.apply(db, binding, planned, when)
    return card


def mistake(db: Connection, learner: str, cause: str | None, when: int) -> str:
    key = identifier()
    db.execute(
        """INSERT INTO mistakes(id,learner_id,scope_id,point_id,stem,answer,cause,source,confirmed_at,updated_at)
                  VALUES(?,?,'alpha','p1','原题不可披露','答案不可披露',?,'MANUAL',?,?)""",
        (key, learner, cause, when, when),
    )
    revise(db, key, cause, when, 1)
    return key


def revise(db: Connection, key: str, cause: str | None, when: int, revision: int):
    db.execute(
        """INSERT INTO mistake_revisions(mistake_id,revision,scope_id,point_id,stem,answer,cause,changed_at)
                  VALUES(?,?,'alpha','p1','原题不可披露','答文不可披露',?,?)""",
        (key, revision, cause, when),
    )
    db.execute(
        "UPDATE mistakes SET revision=?,cause=?,updated_at=? WHERE id=?", (revision, cause, when, key)
    )


def question(db: Connection, learner: str, topic: str, when: int):
    db.execute(
        """INSERT INTO tutor_questions(id,learner_id,scope_id,point_id,topic,question,created_at,version)
                  VALUES(?,?,'alpha','p1',?,'对话正文不可披露',?,1)""",
        (identifier(), learner, topic, when),
    )
