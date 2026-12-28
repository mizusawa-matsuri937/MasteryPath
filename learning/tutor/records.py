"""每次提问独立留痕。短期上下文、持久历史与按版本引用分开读取。"""

import json
from dataclasses import dataclass
from sqlite3 import Connection, Row

from learning.providers.remote import safe_for_chunk_export
from server.context import ApiError, Session, denied, identifier, timestamp
from server.retrieval import eligible, locate
from server.versions import unavailable

from . import cards, markers, shared

DAY_MS = 86_400_000


@dataclass(frozen=True)
class Question:
    id: str
    learner: str
    scope: str
    point: str
    topic: str
    body: str
    assignment: str | None
    attempt: str | None
    level: str = "尚未判分"

    @classmethod
    def from_row(cls, row: Row) -> "Question":
        return cls(
            row["id"],
            row["learner_id"],
            row["scope_id"],
            row["point_id"],
            row["topic"],
            row["question"],
            row["assignment_id"],
            row["context_attempt_id"],
        )

    def check(self, db: Connection, learner: str, now: int, *, active: bool = True) -> dict:
        if learner != self.learner:
            raise denied()
        auth = shared.authorize(
            db, learner, self.scope, self.point, self.assignment, self.attempt, now, active=active
        )
        if not auth["restricted"] and self.protected(db, self.body, now):
            return {**auth, "restricted": True, "hint": None}
        return auth

    def protected(self, db: Connection, text: str, now: int) -> bool:
        from learning.course import policy

        return policy.protected_text(
            db,
            self.learner,
            self.scope,
            text,
            now,
            assignment_id=self.assignment,
            attempt_id=self.attempt,
        )


def begin(session: Session, data) -> Question:
    with session.transaction(write=True) as (db, learner):
        now = session.services.clock()
        version = 1
        point_id, assignment, attempt = data.pointId, data.assignmentId, data.attemptId
        if data.retryOf:
            previous = db.execute(
                "SELECT * FROM tutor_questions WHERE id=? AND learner_id=? AND scope_id=?",
                (data.retryOf, learner, data.scopeId),
            ).fetchone()
            if (
                not previous
                or previous["question"] != data.question
                or (point_id and point_id != previous["point_id"])
                or (assignment and assignment != previous["assignment_id"])
                or (attempt and attempt != previous["context_attempt_id"])
            ):
                raise denied()
            point_id, assignment, attempt = (
                previous["point_id"],
                previous["assignment_id"],
                previous["context_attempt_id"],
            )
            version = previous["version"] + 1
        if attempt and not point_id:
            card = shared.assessment().get_attempt(db, learner, attempt, now)["card"]
            if card["scopeId"] != data.scopeId:
                raise denied()
            point_id = card["pointId"]
        point = shared.select_point(db, learner, data.scopeId, point_id)
        auth = shared.authorize(db, learner, data.scopeId, point["id"], assignment, attempt, now)
        shared.consume(db, learner, now, "TUTOR")
        item = Question(
            identifier(),
            learner,
            data.scopeId,
            point["id"],
            point["name"],
            data.question,
            auth["assignmentId"],
            attempt,
            "尚未判分" if point["mastery"] is None else ("已达标" if point["mastered"] else "学习中"),
        )
        db.execute(
            """INSERT INTO tutor_questions(id,learner_id,scope_id,point_id,topic,question,created_at,
                                           retry_of,version,assignment_id,context_attempt_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                item.id,
                learner,
                item.scope,
                item.point,
                item.topic,
                item.body,
                now,
                data.retryOf,
                version,
                item.assignment,
                attempt,
            ),
        )
        return item


def sources_allowed(
    db: Connection, item: Question, chunk_ids: list[str], now: int, *, live: bool, remote: bool
) -> bool:
    """依赖包括参与生成的全部片段和被复用的上下文，即便模型没有输出标记。"""
    if not chunk_ids:
        return True
    # 通过固定片段标识回查版本及权限。删除原件后仍持有依赖标识，读取将失败关闭。
    versions = db.execute(
        """SELECT v.id,min(c.id) AS sample,count(*) AS pieces FROM json_each(:ids) AS src
           JOIN chunks c ON c.id=src.value
           JOIN document_versions v ON v.id=c.version_id
           JOIN documents d ON d.id=v.document_id
           JOIN scopes s ON s.id=:scope
           JOIN version_originals o ON o.version_id=v.id
           WHERE (NOT :remote OR c.remote_safe=1)
             AND ((v.status='READY' AND c.live=1 AND d.active_version_id=v.id)
                  OR (NOT :live AND v.status='ARCHIVED'))
             AND (s.kind='PATH' OR EXISTS (
                 SELECT 1 FROM scope_libraries sl WHERE sl.scope_id=:scope AND sl.library_id=d.library_id
             )) GROUP BY v.id""",
        {
            "ids": json.dumps(chunk_ids),
            "scope": item.scope,
            "live": live,
            "remote": remote,
        },
    ).fetchall()
    if sum(row["pieces"] for row in versions) != len(chunk_ids):
        return False
    # 课程资料的所有者通常是教师，必须按班级关系及作业规则判断，而不能按上传者判断。
    if live:
        approved = set(eligible(db, item.learner, item.scope, now))
        return all(row["id"] in approved for row in versions)
    try:
        for row in versions:
            locate(db, item.learner, row["id"], row["sample"], now)
    except ApiError:
        return False
    return True


def context(
    db: Connection, item: Question, now: int, *, remote: bool, inherited: set[str] | None = None
) -> list[dict]:
    """最多 20 对消息，约 6,000 字符。作业不同、来源过期或失权时不复用回答。"""
    rows = db.execute(
        """SELECT q.*,a.id AS answer_id,a.text,a.dependencies FROM tutor_questions q
           JOIN tutor_answers a ON a.question_id=q.id
           WHERE q.learner_id=? AND q.scope_id=? AND q.point_id=? AND q.assignment_id IS ?
             AND q.context_attempt_id IS ? AND q.status='COMPLETE' AND q.created_at>? AND q.created_at<=?
           ORDER BY q.created_at DESC,q.rowid DESC LIMIT 20""",
        (item.learner, item.scope, item.point, item.assignment, item.attempt, now - 30 * DAY_MS, now),
    ).fetchall()
    pairs = []
    remaining = 6000
    for row in rows:
        sources = json.loads(row["dependencies"])
        if not sources_allowed(db, item, sources, now, live=True, remote=remote):
            continue
        if item.protected(db, row["question"] + "\n" + row["text"], now):
            continue
        if remote and not safe_for_chunk_export([row["question"], row["text"]]):
            continue
        if inherited is not None and len(inherited.union(sources)) > 80:
            continue
        # 历史数字标记属于上一次检索，不能沿用到新回复。
        body = "".join(markers.validate([row["text"]], 0))
        remaining -= len(row["question"]) + len(body)
        if remaining < 0:
            break
        if inherited is not None:
            inherited.update(sources)
        pairs.append((row["question"], body))
    output = []
    for question, answer in reversed(pairs):
        output.extend([{"role": "user", "content": question}, {"role": "assistant", "content": answer}])
    return output


def _references(db, answer_id: str) -> list[dict]:
    return [
        dict(row)
        for row in db.execute(
            """SELECT id AS citationId,number,library_id AS libraryId,library_name AS libraryName,
                  document_id AS documentId,version_id AS versionId,chunk_id AS chunkId,
                  page,paragraph,end_paragraph AS endParagraph
           FROM tutor_citations WHERE answer_id=? ORDER BY number""",
            (answer_id,),
        )
    ]


def _locate(db, learner: str, ref: dict, now: int) -> dict:
    try:
        item = locate(db, learner, ref["versionId"], ref["chunkId"], now)
    except ApiError:
        raise unavailable() from None
    if any(
        ref[k] != item.get(k) for k in ("libraryId", "documentId", "page", "paragraph", "endParagraph")
    ):
        raise unavailable()
    return {
        **item,
        "citationId": ref["citationId"],
        "number": ref["number"],
        "libraryName": ref["libraryName"],
    }


def citation(session: Session, citation_id: str) -> dict:
    with session.transaction() as (db, learner):
        row = db.execute(
            """SELECT q.*,a.id AS answer_id,a.text FROM tutor_citations c
               JOIN tutor_answers a ON c.answer_id=a.id JOIN tutor_questions q ON q.id=a.question_id
               WHERE c.id=? AND q.learner_id=?""",
            (citation_id, learner),
        ).fetchone()
        if not row:
            raise unavailable()
        question = Question.from_row(row)
        now = session.services.clock()
        try:
            auth = question.check(db, learner, now, active=False)
        except ApiError:
            raise unavailable() from None
        if auth["restricted"] or question.protected(db, row["text"], now):
            raise unavailable()
        ref = next(r for r in _references(db, row["answer_id"]) if r["citationId"] == citation_id)
        if not sources_allowed(db, question, [ref["chunkId"]], now, live=False, remote=False):
            raise unavailable()
        return _locate(db, learner, ref, now)


def history(session: Session, scope_id: str, point_id: str | None) -> dict:
    with session.transaction() as (db, learner):
        shared.require_learning_scope(db, learner, scope_id)
        if point_id:
            shared.require_point(db, learner, scope_id, point_id, active=False)
        rows = db.execute(
            """SELECT q.*,a.id AS answer_id,a.text,a.notice,a.attempt_id,a.dependencies FROM tutor_questions q
               LEFT JOIN tutor_answers a ON a.question_id=q.id WHERE q.learner_id=? AND q.scope_id=?
               AND (? IS NULL OR q.point_id=?) ORDER BY q.created_at,q.rowid""",
            (learner, scope_id, point_id, point_id),
        )
        items = []
        for row in rows:
            item = Question.from_row(row)
            now = session.services.clock()
            auth = item.check(db, learner, now, active=False)
            entry = {
                "questionId": item.id,
                "question": item.body,
                "scopeId": item.scope,
                "pointId": item.point,
                "topic": item.topic,
                "createdAt": timestamp(row["created_at"]),
                "version": row["version"],
                "status": row["status"],
                "text": "",
                "method": row["method"],
                "retrieval": row["retrieval"],
                "citations": [],
            }
            if item.assignment:
                entry["assignmentId"] = item.assignment
            if item.attempt:
                entry["attemptId"] = item.attempt
            if row["answer_id"]:
                entry["answerId"] = row["answer_id"]
                if auth["restricted"] or item.protected(db, row["text"], now):
                    entry["text"] = shared.safe_hint(auth.get("hint"))
                    entry["method"], entry["retrieval"] = "NONE", "UNAVAILABLE"
                    entry["notice"] = "当前作业只可查看解题方向。"
                elif not sources_allowed(
                    db, item, json.loads(row["dependencies"]), now, live=False, remote=False
                ):
                    entry["notice"] = "来源不可用。"
                else:
                    try:
                        refs = [_locate(db, learner, r, now) for r in _references(db, row["answer_id"])]
                    except ApiError:
                        entry["notice"] = "来源不可用。"
                    else:
                        entry["text"] = row["text"]
                        entry["citations"] = [
                            {k: v for k, v in ref.items() if k != "text"} for ref in refs
                        ]
                        if row["notice"]:
                            entry["notice"] = row["notice"]
                        if row["attempt_id"]:
                            submission = shared.assessment().get_attempt(
                                db, learner, row["attempt_id"], now
                            )
                            material = {**submission["card"], **(submission["feedback"] or {})}
                            if not item.protected(db, cards.content(material), now):
                                entry.update(submission)
            items.append(entry)
        return {"items": items}
