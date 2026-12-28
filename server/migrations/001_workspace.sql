-- 时间以 UTC 毫秒保存。学习者独立于账号，后续绑定不需要迁移作答归属。
CREATE TABLE learners (
    id TEXT PRIMARY KEY NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL REFERENCES learners(id),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > created_at)
);
CREATE INDEX sessions_by_learner ON sessions(learner_id);
CREATE INDEX sessions_by_expiry ON sessions(expires_at);

-- 同名目录不会共用范围。私人路径的 id 即学习范围 id，班级可独立占用范围。
CREATE TABLE scopes (
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('PATH', 'COURSE')),
    UNIQUE (id, kind)
);

CREATE TABLE paths (
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL DEFAULT 'PATH' CHECK (kind = 'PATH'),
    owner_id TEXT NOT NULL REFERENCES learners(id),
    topic TEXT NOT NULL CHECK (length(topic) BETWEEN 1 AND 120),
    goal TEXT NOT NULL CHECK (length(goal) <= 2000),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    created_at INTEGER NOT NULL,
    FOREIGN KEY (id, kind) REFERENCES scopes(id, kind)
);
CREATE INDEX paths_by_owner ON paths(owner_id, created_at DESC);

CREATE TABLE modules (
    id TEXT PRIMARY KEY NOT NULL,
    scope_id TEXT NOT NULL REFERENCES scopes(id),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    UNIQUE(scope_id, id),
    UNIQUE(scope_id, ordinal)
);

CREATE TABLE points (
    id TEXT PRIMARY KEY NOT NULL,
    scope_id TEXT NOT NULL REFERENCES scopes(id),
    module_id TEXT,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    type TEXT NOT NULL CHECK (type IN ('记忆', '流程', '概念', '设计')),
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    UNIQUE(scope_id, id),
    UNIQUE(scope_id, module_id, ordinal),
    FOREIGN KEY(scope_id, module_id) REFERENCES modules(scope_id, id)
);

CREATE TABLE libraries (
    id TEXT PRIMARY KEY NOT NULL,
    owner_id TEXT NOT NULL REFERENCES learners(id),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    created_at INTEGER NOT NULL
);
CREATE INDEX libraries_by_owner ON libraries(owner_id, created_at DESC);

CREATE TABLE scope_libraries (
    scope_id TEXT NOT NULL REFERENCES scopes(id),
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE RESTRICT,
    ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
    PRIMARY KEY (scope_id, library_id),
    UNIQUE(scope_id, ordinal)
);
CREATE INDEX scopes_by_library ON scope_libraries(library_id);

-- 保存当时的路径快照，不让历史修订阻止解除资料关联。
CREATE TABLE path_revisions (
    path_id TEXT NOT NULL REFERENCES paths(id),
    revision INTEGER NOT NULL,
    saved_at INTEGER NOT NULL,
    snapshot TEXT NOT NULL CHECK (json_valid(snapshot)),
    PRIMARY KEY(path_id, revision)
);

-- 版本指针必须指向同一份资料，禁止跨文档切换。只允许一个 READY 版本。
CREATE TABLE documents (
    id TEXT PRIMARY KEY NOT NULL,
    library_id TEXT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    active_version_id TEXT,
    latest_candidate_id TEXT,
    created_at INTEGER NOT NULL,
    FOREIGN KEY(id, active_version_id) REFERENCES document_versions(document_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(id, latest_candidate_id) REFERENCES document_versions(document_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX documents_by_library ON documents(library_id, created_at DESC);

CREATE TABLE document_versions (
    id TEXT PRIMARY KEY NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN (
        'PROCESSING', 'NEEDS_OCR', 'PENDING_INDEX', 'READY', 'ARCHIVED', 'FAILED', 'SUPERSEDED'
    )),
    generation INTEGER NOT NULL DEFAULT 1 CHECK (generation >= 1),
    allow_ocr INTEGER NOT NULL CHECK (allow_ocr IN (0, 1)),
    code TEXT,
    message TEXT,
    UNIQUE(document_id, id),
    UNIQUE(document_id, version_number)
);
CREATE UNIQUE INDEX one_active_version ON document_versions(document_id) WHERE status='READY';

-- 原件和元数据同库备份，列表查询无需加载大字段。
CREATE TABLE version_originals (
    version_id TEXT PRIMARY KEY NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
    content BLOB NOT NULL CHECK (length(content) BETWEEN 1 AND 20971520)
);
