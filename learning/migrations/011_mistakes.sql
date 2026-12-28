-- 错题图只对本班上传人开放。OCR 或推荐失败不会销毁已接收的原图。
CREATE TABLE mistake_images (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL REFERENCES courses(id),
    media_type TEXT NOT NULL CHECK(media_type IN ('image/jpeg','image/png')),
    content BLOB NOT NULL CHECK(length(content) BETWEEN 1 AND 2000000),
    uploaded_at INTEGER NOT NULL,
    UNIQUE(id,learner_id,scope_id)
);
CREATE INDEX mistake_drafts_by_owner ON mistake_images(learner_id,scope_id,uploaded_at);

-- 来源点保留首次带入时的上下文，当前分类点允许更正。作业由服务器从原题追溯。
CREATE TABLE mistakes (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL REFERENCES courses(id),
    point_id TEXT NOT NULL,
    stem TEXT NOT NULL CHECK(length(stem) BETWEEN 1 AND 4000),
    answer TEXT NOT NULL CHECK(length(answer) BETWEEN 1 AND 4000),
    cause TEXT CHECK(cause IN ('概念不清','公式记错','计算失误','审题不清','方法不会')),
    source TEXT NOT NULL CHECK(source IN ('MANUAL','PHOTO','QUESTION','ATTEMPT')),
    question_id TEXT REFERENCES tutor_questions(id),
    attempt_id TEXT,
    assignment_id TEXT,
    source_point_id TEXT,
    assignment_point_id TEXT,
    assignment_attempt_id TEXT,
    image_id TEXT UNIQUE,
    client_id TEXT,
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),
    confirmed_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    deleted_at INTEGER,
    UNIQUE(learner_id,client_id),
    UNIQUE(id,scope_id),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id),
    FOREIGN KEY(scope_id,source_point_id) REFERENCES points(scope_id,id),
    FOREIGN KEY(scope_id,assignment_point_id) REFERENCES points(scope_id,id),
    FOREIGN KEY(scope_id,assignment_id) REFERENCES assignments(scope_id,id),
    FOREIGN KEY(attempt_id,learner_id,scope_id,source_point_id) REFERENCES attempts(id,learner_id,scope_id,point_id),
    FOREIGN KEY(assignment_attempt_id,learner_id,scope_id,assignment_point_id) REFERENCES attempts(id,learner_id,scope_id,point_id),
    FOREIGN KEY(image_id,learner_id,scope_id) REFERENCES mistake_images(id,learner_id,scope_id),
    CHECK((source='QUESTION')=(question_id IS NOT NULL)),
    CHECK(source!='ATTEMPT' OR attempt_id IS NOT NULL),
    CHECK(source!='PHOTO' OR image_id IS NOT NULL),
    CHECK((assignment_id IS NULL)=(assignment_point_id IS NULL)),
    CHECK(assignment_attempt_id IS NULL OR assignment_id IS NOT NULL)
);
CREATE INDEX mistakes_by_user ON mistakes(learner_id,scope_id,point_id,confirmed_at DESC);
CREATE INDEX mistakes_for_report ON mistakes(scope_id,confirmed_at,learner_id);
CREATE INDEX attempts_by_mistake ON attempts(mistake_id,learner_id,issued_at DESC) WHERE mistake_id IS NOT NULL;

CREATE TABLE mistake_revisions (
    mistake_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>=1),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    stem TEXT NOT NULL CHECK(length(stem) BETWEEN 1 AND 4000),
    answer TEXT NOT NULL CHECK(length(answer) BETWEEN 1 AND 4000),
    cause TEXT CHECK(cause IN ('概念不清','公式记错','计算失误','审题不清','方法不会')),
    changed_at INTEGER NOT NULL,
    PRIMARY KEY(mistake_id,revision),
    FOREIGN KEY(mistake_id,scope_id) REFERENCES mistakes(id,scope_id),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id)
);

-- ordinal 只增不减。round 为业务练习轮次，答错时可重回 1。“会了”为累计答对次数。
CREATE TABLE mistake_rounds (
    mistake_id TEXT NOT NULL REFERENCES mistakes(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=1),
    round INTEGER NOT NULL CHECK(round>=1),
    understood_count INTEGER NOT NULL CHECK(understood_count>=0),
    opened_at INTEGER NOT NULL,
    opened_by TEXT UNIQUE REFERENCES answers(attempt_id),
    closed_at INTEGER,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE','COMPLETED','CANCELLED')),
    PRIMARY KEY(mistake_id,ordinal),
    CHECK((ordinal=1)=(opened_by IS NULL)),
    CHECK((status='ACTIVE')=(closed_at IS NULL))
);
CREATE UNIQUE INDEX one_active_mistake_round ON mistake_rounds(mistake_id) WHERE status='ACTIVE';
