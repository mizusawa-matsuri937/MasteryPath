-- 章归属课程。节复用 modules，沿章、节顺序编号，既有选点与作答仍使用原作用域。
CREATE TABLE course_catalogs (
    course_id TEXT PRIMARY KEY NOT NULL REFERENCES courses(id),
    revision INTEGER NOT NULL CHECK(revision>=1)
);
CREATE TABLE course_chapters (
    id TEXT PRIMARY KEY NOT NULL,
    course_id TEXT NOT NULL REFERENCES course_catalogs(course_id),
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
    ordinal INTEGER NOT NULL CHECK(ordinal>=1),
    UNIQUE(course_id,id),
    UNIQUE(course_id,ordinal)
);
CREATE TABLE course_sections (
    course_id TEXT NOT NULL,
    chapter_id TEXT NOT NULL,
    module_id TEXT PRIMARY KEY NOT NULL,
    FOREIGN KEY(course_id,chapter_id) REFERENCES course_chapters(course_id,id) ON DELETE CASCADE,
    FOREIGN KEY(course_id,module_id) REFERENCES modules(scope_id,id) ON DELETE CASCADE
);
CREATE INDEX sections_by_chapter ON course_sections(course_id,chapter_id);

-- 每次修改新增一个题版。原题版与已发布作业继续有效，不沿 AI 题复核链切换。
CREATE TABLE bank_versions (
    card_version TEXT PRIMARY KEY NOT NULL REFERENCES card_versions(id),
    previous_version TEXT UNIQUE REFERENCES bank_versions(card_version),
    CHECK(previous_version IS NULL OR card_version<>previous_version)
);
CREATE TRIGGER bank_course_guard BEFORE INSERT ON bank_versions
WHEN NOT EXISTS (
    SELECT 1 FROM card_versions v JOIN courses c ON c.id=v.scope_id
    WHERE v.id=NEW.card_version AND v.origin='TEACHER'
      AND (NEW.previous_version IS NULL OR EXISTS (
          SELECT 1 FROM card_versions previous
          WHERE previous.id=NEW.previous_version AND previous.scope_id=c.id
      ))
)
BEGIN
    SELECT RAISE(ABORT,'invalid course question');
END;
CREATE TRIGGER keep_bank_version BEFORE UPDATE ON bank_versions
BEGIN
    SELECT RAISE(ABORT,'immutable question version');
END;
CREATE TRIGGER keep_bank_content BEFORE UPDATE OF
    id,scope_id,point_id,kind,stem,options,correct_answer,explanation,direction,origin,created_by,created_at
ON card_versions WHEN EXISTS (SELECT 1 FROM bank_versions WHERE card_version=OLD.id)
BEGIN
    SELECT RAISE(ABORT,'immutable question content');
END;
CREATE INDEX teacher_cards_by_point ON card_versions(scope_id,point_id,created_at DESC)
    WHERE origin='TEACHER';

-- 仅保留通过校验的临时题面，不保留上传的工作簿。确认或超期清除。
CREATE TABLE bank_previews (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>=1),
    expires_at INTEGER NOT NULL,
    items TEXT NOT NULL CHECK(json_valid(items) AND json_type(items)='array'
                              AND json_array_length(items) BETWEEN 1 AND 1000),
    FOREIGN KEY(course_id,learner_id) REFERENCES course_members(course_id,learner_id) ON DELETE CASCADE
);
CREATE INDEX bank_preview_expiry ON bank_previews(expires_at);
CREATE INDEX bank_preview_owner ON bank_previews(course_id,learner_id,expires_at);
