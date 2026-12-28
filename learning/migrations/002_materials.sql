-- 业务标识用于引用。search_id 在 VACUUM 后仍稳定，不依赖 SQLite 隐式 rowid。
CREATE TABLE chunks (
    id TEXT PRIMARY KEY NOT NULL,
    version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    text TEXT NOT NULL CHECK (length(text) > 0),
    page INTEGER,
    paragraph INTEGER,
    end_paragraph INTEGER,
    vector BLOB,
    encoder TEXT,
    search_id INTEGER NOT NULL UNIQUE,
    terms TEXT NOT NULL,
    remote_safe INTEGER NOT NULL DEFAULT 0 CHECK(remote_safe IN (0,1)),
    live INTEGER NOT NULL DEFAULT 0 CHECK (live IN (0,1)),
    CHECK ((page IS NOT NULL AND page >= 1 AND paragraph IS NULL AND end_paragraph IS NULL)
        OR (page IS NULL AND paragraph IS NOT NULL AND end_paragraph IS NOT NULL
            AND paragraph >= 1 AND end_paragraph >= paragraph)),
    CHECK ((vector IS NULL AND encoder IS NULL)
        OR (vector IS NOT NULL AND encoder IS NOT NULL AND length(vector) > 0 AND length(vector) % 4 = 0)),
    UNIQUE(version_id, ordinal)
);

-- 稠密向量用相似方向的投影桶召回无关键词交集的候选，正文及位置仅存一份。
CREATE TABLE chunk_bands (
    bucket INTEGER NOT NULL,
    chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    PRIMARY KEY(bucket, chunk_id)
) WITHOUT ROWID;
CREATE INDEX chunk_bands_by_chunk ON chunk_bands(chunk_id);

-- FTS5 重建只索引仍在线的片段。历史版保留向量和原文，但不参与新检索。
CREATE VIEW online_terms AS SELECT search_id, terms FROM chunks WHERE live=1;
CREATE VIRTUAL TABLE chunk_fts USING fts5(
    terms, content='online_terms', content_rowid='search_id', detail=column, tokenize='unicode61'
);

CREATE TRIGGER version_visibility AFTER UPDATE OF status ON document_versions
WHEN OLD.status != NEW.status
BEGIN
    UPDATE chunks SET live=(NEW.status='READY')
    WHERE version_id=NEW.id AND live != (NEW.status='READY');
END;
CREATE TRIGGER index_visible AFTER UPDATE OF live ON chunks WHEN OLD.live=0 AND NEW.live=1
BEGIN
    INSERT INTO chunk_fts(rowid, terms) VALUES (NEW.search_id, NEW.terms);
END;
CREATE TRIGGER unindex_archived AFTER UPDATE OF live ON chunks WHEN OLD.live=1 AND NEW.live=0
BEGIN
    INSERT INTO chunk_fts(chunk_fts, rowid, terms) VALUES ('delete', OLD.search_id, OLD.terms);
END;
CREATE TRIGGER unindex_deleted AFTER DELETE ON chunks WHEN OLD.live=1
BEGIN
    INSERT INTO chunk_fts(chunk_fts, rowid, terms) VALUES ('delete', OLD.search_id, OLD.terms);
END;
