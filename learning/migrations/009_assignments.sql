-- 作业固化所选的教师题版。之后同题修订不改旧作业、历史作答和判分依据。
CREATE TABLE assignments (
    id TEXT PRIMARY KEY NOT NULL,
    scope_id TEXT NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
    starts_at INTEGER NOT NULL,
    deadline INTEGER NOT NULL CHECK(deadline > starts_at AND deadline > published_at),
    hint_mode INTEGER NOT NULL DEFAULT 1 CHECK(hint_mode IN (0,1)),
    published_at INTEGER NOT NULL,
    published_by TEXT NOT NULL REFERENCES learners(id),
    UNIQUE(scope_id,id)
);
CREATE INDEX assignments_by_deadline ON assignments(scope_id,deadline);

CREATE TABLE assignment_cards (
    scope_id TEXT NOT NULL,
    assignment_id TEXT NOT NULL,
    card_version TEXT NOT NULL REFERENCES bank_versions(card_version),
    point_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal >= 1),
    PRIMARY KEY(assignment_id,card_version),
    UNIQUE(assignment_id,ordinal),
    FOREIGN KEY(scope_id,assignment_id) REFERENCES assignments(scope_id,id),
    FOREIGN KEY(scope_id,point_id,card_version) REFERENCES card_versions(scope_id,point_id,id)
);
CREATE INDEX assignments_by_point ON assignment_cards(scope_id,point_id,assignment_id);
CREATE INDEX assignments_by_card ON assignment_cards(scope_id,card_version,assignment_id);

-- 按原始作业与学生查找作答。复习和同类题不覆盖作业页上的答题进度。
CREATE INDEX attempts_by_assignment ON attempts(learner_id,assignment_id,card_version,issued_at DESC)
    WHERE assignment_id IS NOT NULL;
CREATE UNIQUE INDEX first_assignment_card ON attempts(learner_id,assignment_id,card_version)
    WHERE source='ASSIGNMENT' AND parent_attempt_id IS NULL;

CREATE TABLE assignment_extensions (
    assignment_id TEXT NOT NULL REFERENCES assignments(id),
    changed_by TEXT NOT NULL REFERENCES learners(id),
    changed_at INTEGER NOT NULL,
    old_deadline INTEGER NOT NULL CHECK(changed_at < old_deadline),
    new_deadline INTEGER NOT NULL CHECK(old_deadline < new_deadline),
    PRIMARY KEY(assignment_id,old_deadline)
);

-- 当前有效截止与延期记录始终同一事务，过期请求或旧值过时均不能覆盖。
CREATE TRIGGER apply_extension AFTER INSERT ON assignment_extensions
BEGIN
    UPDATE assignments SET deadline=NEW.new_deadline
        WHERE id=NEW.assignment_id AND deadline=NEW.old_deadline AND published_by=NEW.changed_by;
    SELECT CASE WHEN changes() != 1 THEN RAISE(ABORT, 'assignment deadline conflict') END;
END;
