-- 一个运行固定目标和上限。签发的题卡与历史成绩仍归统一作答服务。
CREATE TABLE coach_runs (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    assignment_id TEXT,
    context_attempt_id TEXT REFERENCES attempts(id),
    status TEXT NOT NULL CHECK(status IN ('RUNNING','WAITING_ANSWER','STOPPED','COMPLETED','FAILED')),
    reason TEXT,
    mastery REAL CHECK(mastery BETWEEN 0 AND 1),
    target REAL NOT NULL CHECK(target>0 AND target<=1),
    max_steps INTEGER NOT NULL CHECK(max_steps BETWEEN 1 AND 12),
    step_count INTEGER NOT NULL DEFAULT 0 CHECK(step_count BETWEEN 0 AND max_steps),
    consecutive_wrong INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_wrong BETWEEN 0 AND 3),
    created_at INTEGER NOT NULL,
    ended_at INTEGER,
    -- 决策期不占用数据库写锁。旧请求返回时只能提交自己的那一步。
    ticket TEXT,
    expires_at INTEGER,
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id),
    CHECK((ticket IS NULL) = (expires_at IS NULL)),
    CHECK(ticket IS NULL OR status='RUNNING'),
    CHECK(
        (status IN ('RUNNING','WAITING_ANSWER') AND reason IS NULL AND ended_at IS NULL)
        OR (ended_at IS NOT NULL AND reason IS NOT NULL AND (
            (status='STOPPED' AND reason IN ('USER_STOPPED','THREE_WRONG'))
            OR (status='COMPLETED' AND reason IN ('MASTERED','STEP_LIMIT','MODEL_END'))
            OR (status='FAILED' AND reason IN ('ACCESS_DENIED','POINT_INACTIVE','INVALID_CARD',
                                                'INVALID_ACTION','MODEL_UNAVAILABLE'))
        ))
    )
);
CREATE UNIQUE INDEX coach_active ON coach_runs(learner_id,scope_id,point_id)
    WHERE status IN ('RUNNING','WAITING_ANSWER');
CREATE INDEX coach_history ON coach_runs(learner_id,scope_id,point_id,created_at);
CREATE INDEX coach_by_point ON coach_runs(scope_id,point_id) WHERE status IN ('RUNNING','WAITING_ANSWER');

CREATE TABLE coach_steps (
    run_id TEXT NOT NULL REFERENCES coach_runs(id),
    number INTEGER NOT NULL CHECK(number BETWEEN 1 AND 12),
    action TEXT NOT NULL CHECK(action IN ('EXPLAIN','QUIZ','SEARCH','REVIEW','HINT','END')),
    text TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    attempt_id TEXT UNIQUE REFERENCES attempts(id),
    card_version TEXT REFERENCES card_versions(id),
    observed_at INTEGER,
    result TEXT CHECK(result IN ('correct','incorrect','ungraded')),
    review_id TEXT REFERENCES attempts(id),
    chunk_id TEXT REFERENCES chunks(id) ON DELETE RESTRICT,
    PRIMARY KEY(run_id,number),
    CHECK((action='QUIZ') = (attempt_id IS NOT NULL)),
    CHECK((action='QUIZ') = (card_version IS NOT NULL)),
    CHECK((observed_at IS NULL) = (result IS NULL)),
    CHECK(result IS NULL OR action='QUIZ'),
    CHECK((action='REVIEW') = (review_id IS NOT NULL)),
    CHECK((action='SEARCH') = (chunk_id IS NOT NULL))
);
CREATE INDEX coach_waiting_card ON coach_steps(card_version) WHERE action='QUIZ' AND result IS NULL;
CREATE INDEX coach_sources ON coach_steps(chunk_id) WHERE chunk_id IS NOT NULL;

-- 主动重练或到期复习可指向已结束的原运行。首次出题限正在引导的同一人、同点、同来源。
CREATE TRIGGER coach_attempt_owner BEFORE INSERT ON attempts WHEN NEW.run_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT,'invalid coach attempt') WHERE NOT EXISTS (
        SELECT 1 FROM coach_runs r WHERE r.id=NEW.run_id AND r.learner_id=NEW.learner_id
          AND r.scope_id=NEW.scope_id AND r.point_id=NEW.point_id AND r.assignment_id IS NEW.assignment_id
          AND (NEW.parent_attempt_id IS NOT NULL OR (NEW.source='COACH' AND r.status='RUNNING'))
    );
END;

CREATE TRIGGER coach_quiz_binding BEFORE INSERT ON coach_steps WHEN NEW.action='QUIZ'
BEGIN
    SELECT RAISE(ABORT,'invalid coach step') WHERE NOT EXISTS (
        SELECT 1 FROM attempts a JOIN coach_runs r ON r.id=a.run_id
        WHERE a.id=NEW.attempt_id AND a.run_id=NEW.run_id AND a.card_version=NEW.card_version
          AND a.parent_attempt_id IS NULL AND a.source='COACH' AND r.status='RUNNING'
          AND a.learner_id=r.learner_id AND a.scope_id=r.scope_id AND a.point_id=r.point_id
          AND a.assignment_id IS r.assignment_id AND r.step_count+1=NEW.number
    );
END;
