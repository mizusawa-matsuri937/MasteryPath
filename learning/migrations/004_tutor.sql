-- S2 导师与 S3 教练共用计数窗口，串行写事务中检查后登记。
CREATE TABLE learning_requests (
    id INTEGER PRIMARY KEY,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    activity TEXT NOT NULL CHECK(activity IN ('TUTOR','COACH')),
    requested_at INTEGER NOT NULL
);
CREATE INDEX learning_window ON learning_requests(learner_id,requested_at);

-- 先提交提问再打开流，断线时仍可从持久历史发起重试。
CREATE TABLE tutor_questions (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    topic TEXT NOT NULL,
    question TEXT NOT NULL CHECK(length(question) BETWEEN 1 AND 2000),
    created_at INTEGER NOT NULL,
    retry_of TEXT REFERENCES tutor_questions(id),
    version INTEGER NOT NULL CHECK(version>0),
    assignment_id TEXT,
    context_attempt_id TEXT REFERENCES attempts(id),
    status TEXT NOT NULL DEFAULT 'INCOMPLETE' CHECK(status IN ('INCOMPLETE','COMPLETE','DEGRADED')),
    method TEXT NOT NULL DEFAULT 'NONE' CHECK(method IN ('NONE','VECTOR','KEYWORD')),
    retrieval TEXT NOT NULL DEFAULT 'UNAVAILABLE' CHECK(retrieval IN ('HIT','EMPTY','UNAVAILABLE')),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id)
);
CREATE INDEX tutor_history ON tutor_questions(learner_id,scope_id,point_id,created_at);
CREATE INDEX tutor_topics ON tutor_questions(scope_id,created_at,topic,learner_id);

CREATE TABLE tutor_answers (
    id TEXT PRIMARY KEY NOT NULL,
    question_id TEXT NOT NULL UNIQUE REFERENCES tutor_questions(id),
    text TEXT NOT NULL,
    notice TEXT,
    generated_at INTEGER NOT NULL,
    model TEXT NOT NULL,
    -- 记录全部送模依赖，与前端可点击的引用分开，支持跨轮复查及已删除来源的隐藏。
    dependencies TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(dependencies) AND json_type(dependencies)='array'),
    attempt_id TEXT UNIQUE REFERENCES attempts(id)
);
CREATE TABLE tutor_citations (
    id TEXT PRIMARY KEY NOT NULL,
    answer_id TEXT NOT NULL REFERENCES tutor_answers(id),
    number INTEGER NOT NULL CHECK(number BETWEEN 1 AND 4),
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE RESTRICT,
    library_name TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
    version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT,
    chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE RESTRICT,
    page INTEGER,
    paragraph INTEGER,
    end_paragraph INTEGER,
    UNIQUE(answer_id,number), UNIQUE(answer_id,chunk_id)
);
CREATE INDEX citations_by_library ON tutor_citations(library_id);
CREATE INDEX citations_by_version ON tutor_citations(version_id);
CREATE INDEX citations_by_chunk ON tutor_citations(chunk_id);

CREATE TABLE learning_reports (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    answer_id TEXT REFERENCES tutor_answers(id),
    attempt_id TEXT REFERENCES attempts(id),
    version TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(reason) BETWEEN 1 AND 1000),
    created_at INTEGER NOT NULL,
    quarantined INTEGER NOT NULL DEFAULT 0 CHECK(quarantined IN (0,1)),
    status TEXT NOT NULL CHECK(status IN ('OPEN','CORRECTED','RESOLVED')),
    correction TEXT CHECK(correction IS NULL OR json_valid(correction)),
    corrected_at INTEGER,
    resolved_at INTEGER,
    replacement TEXT,
    CHECK((answer_id IS NULL) <> (attempt_id IS NULL)),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id)
);
CREATE INDEX learning_reports_by_learner ON learning_reports(learner_id,scope_id,created_at);
CREATE INDEX learning_reports_by_version ON learning_reports(version,status);
-- 同一范围内被报错的原题干不因模型换了一个版本标识而重新推荐。
CREATE TABLE blocked_generations (
    scope_id TEXT NOT NULL,
    point_id TEXT NOT NULL,
    stem_key TEXT NOT NULL,
    report_id TEXT NOT NULL REFERENCES learning_reports(id),
    PRIMARY KEY (scope_id,point_id,stem_key),
    FOREIGN KEY(scope_id,point_id) REFERENCES points(scope_id,id)
);
