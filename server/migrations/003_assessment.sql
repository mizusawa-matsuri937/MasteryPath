-- 题卡版本保存判分依据。复核后签发新版本，历史作答仍按当时版本展示。
CREATE TABLE card_versions (
    id TEXT PRIMARY KEY NOT NULL,
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('SINGLE','SHORT','OPEN')),
    stem TEXT NOT NULL,
    options TEXT NOT NULL CHECK(json_valid(options) AND json_type(options)='array'),
    correct_answer TEXT,
    explanation TEXT,
    direction TEXT,
    origin TEXT NOT NULL CHECK(origin IN ('AI','SELF','TEACHER')),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','REPORTED','RETIRED')),
    replacement_id TEXT REFERENCES card_versions(id),
    created_by TEXT NOT NULL REFERENCES learners(id),
    created_at INTEGER NOT NULL,
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id),
    UNIQUE(scope_id,point_id,id),
    CHECK(kind='OPEN' OR (correct_answer IS NOT NULL AND length(correct_answer)>0)),
    CHECK((status='RETIRED')=(replacement_id IS NOT NULL))
);

-- 先签发，再由持有者提交。题卡归属与版本用复合外键交叉约束。
CREATE TABLE attempts (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    card_version TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('SELF','TUTOR','COACH','ASSIGNMENT','REVIEW','SIMILAR')),
    assignment_id TEXT,
    mistake_id TEXT,
    run_id TEXT,
    parent_attempt_id TEXT,
    issued_at INTEGER NOT NULL,
    UNIQUE(id,learner_id,scope_id,point_id),
    FOREIGN KEY(parent_attempt_id,learner_id,scope_id,point_id)
        REFERENCES attempts(id,learner_id,scope_id,point_id),
    FOREIGN KEY(scope_id,point_id,card_version) REFERENCES card_versions(scope_id,point_id,id),
    CHECK(source!='COACH' OR run_id IS NOT NULL),
    CHECK(source!='ASSIGNMENT' OR assignment_id IS NOT NULL),
    CHECK(source!='SIMILAR' OR mistake_id IS NOT NULL)
);
CREATE INDEX attempts_for_point ON attempts(learner_id,scope_id,point_id,issued_at DESC);
CREATE INDEX attempts_by_course ON attempts(scope_id,point_id,learner_id);
CREATE INDEX attempts_by_run ON attempts(run_id) WHERE run_id IS NOT NULL;

-- sequence 确定同毫秒的提交顺序。mastery 和 factor 使用百分之一为单位的整数。
CREATE TABLE answers (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(id),
    answer TEXT NOT NULL CHECK(length(answer) BETWEEN 1 AND 4000),
    result TEXT NOT NULL CHECK(result IN ('correct','incorrect','ungraded')),
    mastery INTEGER CHECK(mastery BETWEEN 0 AND 100),
    threshold REAL CHECK(threshold>0 AND threshold<=1),
    factor INTEGER CHECK(factor>=130),
    consecutive_success INTEGER CHECK(consecutive_success>=0),
    interval_days INTEGER CHECK(interval_days BETWEEN 0 AND 365),
    due_at INTEGER,
    saved_at INTEGER NOT NULL,
    CHECK(result='ungraded' OR (mastery IS NOT NULL AND threshold IS NOT NULL AND
          factor IS NOT NULL AND consecutive_success IS NOT NULL AND interval_days IS NOT NULL
          AND due_at IS NOT NULL AND due_at>saved_at))
);
CREATE INDEX answers_by_time ON answers(saved_at,sequence);

CREATE TABLE progress (
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    mastery INTEGER NOT NULL CHECK(mastery BETWEEN 0 AND 100),
    threshold REAL NOT NULL CHECK(threshold>0 AND threshold<=1),
    factor INTEGER NOT NULL CHECK(factor>=130),
    consecutive_success INTEGER NOT NULL CHECK(consecutive_success>=0),
    interval_days INTEGER NOT NULL CHECK(interval_days BETWEEN 0 AND 365),
    last_attempt_id TEXT NOT NULL REFERENCES answers(attempt_id),
    last_saved_at INTEGER NOT NULL,
    PRIMARY KEY(learner_id,scope_id,point_id),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id)
);

-- 当前排期就是每人每点唯一仍在等待的轮次，避免维护两份可覆盖的时间。
CREATE TABLE review_rounds (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    opened_by TEXT NOT NULL UNIQUE REFERENCES answers(attempt_id),
    opened_at INTEGER NOT NULL,
    original_due_at INTEGER NOT NULL,
    due_at INTEGER NOT NULL,
    first_due_at INTEGER,
    completed_by TEXT UNIQUE REFERENCES answers(attempt_id),
    completed_at INTEGER,
    closed_at INTEGER,
    status TEXT NOT NULL CHECK(status IN ('SCHEDULED','COMPLETED','REPLACED','CANCELLED')),
    FOREIGN KEY(learner_id,scope_id,point_id) REFERENCES progress(learner_id,scope_id,point_id),
    CHECK((status='SCHEDULED')=(closed_at IS NULL)),
    CHECK((status='COMPLETED')=(completed_by IS NOT NULL)),
    CHECK((status='COMPLETED')=(completed_at IS NOT NULL)),
    CHECK(status!='COMPLETED' OR (first_due_at IS NOT NULL AND first_due_at<=completed_at)),
    CHECK(status!='REPLACED' OR first_due_at IS NULL)
);
CREATE UNIQUE INDEX one_current_round ON review_rounds(learner_id,scope_id,point_id)
    WHERE status='SCHEDULED';
CREATE INDEX due_by_learner ON review_rounds(learner_id,due_at) WHERE status='SCHEDULED';
CREATE INDEX rounds_by_period ON review_rounds(learner_id,scope_id,first_due_at);
CREATE INDEX rounds_by_point ON review_rounds(scope_id,point_id) WHERE status='SCHEDULED';

CREATE TABLE review_reschedules (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id TEXT NOT NULL REFERENCES review_rounds(id),
    changed_by TEXT NOT NULL REFERENCES learners(id),
    changed_at INTEGER NOT NULL,
    old_due_at INTEGER NOT NULL,
    new_due_at INTEGER NOT NULL CHECK(new_due_at>changed_at)
);
CREATE INDEX changes_by_round ON review_reschedules(round_id,sequence);

-- 未确认的教练观察单独保留。同步失败可重读答案，不重新判分。
CREATE TABLE coach_outbox (
    attempt_id TEXT PRIMARY KEY NOT NULL REFERENCES answers(attempt_id),
    delivered_at INTEGER
);
