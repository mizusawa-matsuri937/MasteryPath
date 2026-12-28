-- DEV-002 的最小测试片段表，刻意不引入真实索引；集成使用 learning 的正式迁移。
CREATE TABLE chunks (
    id TEXT PRIMARY KEY,
    version_id TEXT REFERENCES document_versions(id) ON DELETE CASCADE,
    ordinal INTEGER, text TEXT, page INTEGER, paragraph INTEGER, end_paragraph INTEGER
);
CREATE TABLE fixture_citations (
    chunk_id TEXT PRIMARY KEY REFERENCES chunks(id) ON DELETE RESTRICT
);
