"""供导师和教练共用。模型调用放在事务外，读取与展示均按当前授权复核。"""

from sqlite3 import Connection

from learning.library import resolve_reference
from learning.providers.chat import Chat
from server.assessment.access import require_scope
from server.context import ApiError
from server.retrieval import eligible


def assessment():
    from server import assessment as service

    return service


def readable_attempt(db: Connection, learner: str, attempt: str, now: int) -> dict | None:
    """限制后发布的旧卡时，仅隐藏该卡。失权、存储故障不能当作单张卡不可用。"""
    try:
        return assessment().get_attempt(db, learner, attempt, now)
    except ApiError as exc:
        if exc.status == 403 and exc.code == "ANSWER_RESTRICTED":
            return None
        raise


def get_chat(db: Connection) -> Chat:
    """按本次请求读取部署允许的模型。调用时已释放数据库事务。"""
    from server import settings

    return settings.chat(db)


def consume(db: Connection, learner_id: str, now: int, activity: str) -> None:
    if not db.in_transaction:
        raise RuntimeError("限流检查需和请求登记在同一写事务内。")
    db.execute(
        "DELETE FROM learning_requests WHERE learner_id=? AND requested_at<=?",
        (learner_id, now - 60_000),
    )
    requests = db.execute(
        "SELECT count(*),min(requested_at) FROM learning_requests WHERE learner_id=?",
        (learner_id,),
    ).fetchone()
    if requests[0] >= 10:
        seconds = max(1, (requests[1] + 60_000 - now + 999) // 1000)
        raise ApiError(
            429, "RATE_LIMITED", f"提问和教练请求过于频繁，请等待 {seconds} 秒后再试。仍可交卷。"
        )
    db.execute(
        "INSERT INTO learning_requests(learner_id,activity,requested_at) VALUES(?,?,?)",
        (learner_id, activity, now),
    )


def require_point(
    db: Connection, learner_id: str, scope_id: str, point_id: str, *, active: bool = True
) -> dict:
    service = assessment()
    point = service.require_point(db, learner_id, scope_id, point_id, active=active)
    return {**dict(point), **service.point_state(db, learner_id, scope_id, point_id)}


def require_learning_scope(db: Connection, learner: str, scope: str) -> str:
    return require_scope(db, learner, scope, student=True)


def select_point(db: Connection, learner_id: str, scope_id: str, point_id: str | None) -> dict:
    if point_id is not None:
        return require_point(db, learner_id, scope_id, point_id)
    require_learning_scope(db, learner_id, scope_id)
    # 已判分点按保存时有效的阈值判断。ORDER BY 稳定处理尚未判分和零分的并列。
    point = db.execute(
        """SELECT p.id FROM points p
           JOIN modules m ON p.module_id=m.id AND m.scope_id=p.scope_id
           LEFT JOIN progress g ON g.point_id=p.id AND g.scope_id=p.scope_id AND g.learner_id=?
           WHERE p.scope_id=? AND p.active=1 AND (g.mastery IS NULL OR g.mastery/100.0<g.threshold)
           ORDER BY coalesce(g.mastery,0),m.ordinal,p.ordinal LIMIT 1""",
        (learner_id, scope_id),
    ).fetchone()
    if not point:
        if db.execute("SELECT 1 FROM points WHERE scope_id=? AND active=1", (scope_id,)).fetchone():
            raise ApiError(422, "CHOOSE_POINT", "所有知识点均已达标，请自行选择一个知识点。")
        raise ApiError(409, "NO_ACTIVE_POINT", "请先在知识地图中添加一个可学习的知识点。")
    return require_point(db, learner_id, scope_id, point[0])


def authorize(
    db: Connection,
    learner_id: str,
    scope_id: str,
    point_id: str,
    assignment_id: str | None,
    attempt_id: str | None,
    now: int,
    *,
    active: bool = True,
) -> dict:
    """签发记录和班级成员关系是来源依据，客户端不能通过省略作业来改变判断。"""
    from learning.course import policy

    return policy.authorize(
        db, learner_id, scope_id, point_id, assignment_id, attempt_id, now, active=active
    )


def restricted_error() -> ApiError:
    return ApiError(403, "ANSWER_RESTRICTED", "当前作业仅开放提示，请在作业题卡中独立作答。")


def safe_hint(hint: str | None) -> str:
    """只使用作业服务已核定的方向，不拼入用户题面、模型回答或原文。"""
    return hint or "先把已知条件和要求分别列出，检查每个条件能排除哪种情况，再试写第一步。"


def current_hits(
    db: Connection, learner_id: str, scope_id: str, hits: list[dict], now: int, *, remote: bool = False
) -> list[dict]:
    if not hits:
        return []
    allowed = eligible(db, learner_id, scope_id, now)
    checked = []
    remaining = 4000
    seen = set()
    for hit in hits:
        if hit.get("chunkId") in seen:
            continue
        row = resolve_reference(db, hit, allowed)
        if not row or (remote and not row["remoteSafe"]) or len(row["text"]) > remaining:
            continue
        row["libraryName"] = db.execute(
            "SELECT name FROM libraries WHERE id=?", (row["libraryId"],)
        ).fetchone()[0]
        checked.append(row)
        seen.add(row["chunkId"])
        remaining -= len(row["text"])
        if len(checked) == 4 or not remaining:
            break
    return checked
