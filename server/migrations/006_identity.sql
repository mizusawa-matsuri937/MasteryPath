-- 账号与学习者分开。迭代一匿名会话保持原样，登录会话单列，避免登录后复用旧 Cookie。
CREATE TABLE accounts (
    id TEXT PRIMARY KEY NOT NULL,
    learner_id TEXT NOT NULL UNIQUE REFERENCES learners(id),
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL CHECK(length(display_name) BETWEEN 1 AND 60),
    password_digest TEXT,
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK(is_admin IN (0,1)),
    disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)),
    qualification TEXT NOT NULL DEFAULT 'NONE' CHECK(qualification IN ('NONE','PENDING','APPROVED','REJECTED')),
    failures INTEGER NOT NULL DEFAULT 0 CHECK(failures >= 0),
    failure_limit INTEGER CHECK(failure_limit > 0),
    lock_minutes INTEGER CHECK(lock_minutes > 0),
    locked_until INTEGER,
    created_at INTEGER NOT NULL,
    CHECK((failures=0 AND failure_limit IS NULL AND lock_minutes IS NULL AND locked_until IS NULL)
       OR (failures>0 AND failure_limit IS NOT NULL AND lock_minutes IS NOT NULL))
);

CREATE TABLE account_sessions (
    token_hash TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at>created_at),
    guest_id TEXT UNIQUE REFERENCES learners(id),
    guest_expires_at INTEGER,
    revoked_at INTEGER,
    CHECK((guest_id IS NULL)=(guest_expires_at IS NULL))
);
CREATE INDEX account_sessions_by_account ON account_sessions(account_id);

CREATE TABLE teacher_applications (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    status TEXT NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED')),
    statement TEXT NOT NULL CHECK(length(statement) BETWEEN 1 AND 1000),
    proof_name TEXT NOT NULL,
    media_type TEXT NOT NULL CHECK(media_type IN ('application/pdf','image/jpeg','image/png')),
    proof BLOB NOT NULL CHECK(length(proof) BETWEEN 1 AND 5242880),
    submitted_at INTEGER NOT NULL,
    reviewer_id TEXT REFERENCES accounts(id),
    decided_at INTEGER,
    reason TEXT,
    CHECK((status='PENDING' AND reviewer_id IS NULL AND decided_at IS NULL AND reason IS NULL)
       OR (status!='PENDING' AND reviewer_id IS NOT NULL AND reviewer_id<>account_id AND
           decided_at IS NOT NULL AND reason IS NOT NULL AND length(reason)>0))
);
CREATE UNIQUE INDEX pending_application ON teacher_applications(account_id) WHERE status='PENDING';
CREATE INDEX applications_by_account ON teacher_applications(account_id,submitted_at DESC);

CREATE TABLE notifications (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    read_at INTEGER
);
CREATE INDEX notices_by_owner ON notifications(account_id,created_at DESC);

-- 账号和行政动作不记录口令、证明内容、会话标识或邀请码。无自动过期策略。
CREATE TABLE audit_events (
    id TEXT PRIMARY KEY NOT NULL,
    actor_id TEXT NOT NULL REFERENCES accounts(id),
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK(length(trim(reason))>0),
    before_json TEXT CHECK(before_json IS NULL OR json_valid(before_json)),
    after_json TEXT CHECK(after_json IS NULL OR json_valid(after_json))
);
CREATE INDEX audit_by_time ON audit_events(created_at DESC);
CREATE INDEX audit_by_action ON audit_events(action,created_at DESC);

CREATE TABLE courses (
    id TEXT PRIMARY KEY NOT NULL REFERENCES scopes(id),
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
    term TEXT NOT NULL CHECK(length(term) BETWEEN 1 AND 120),
    teacher_id TEXT NOT NULL REFERENCES learners(id),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at INTEGER NOT NULL
);
CREATE TRIGGER ensure_course_scope BEFORE INSERT ON courses
WHEN NOT EXISTS (SELECT 1 FROM scopes WHERE id=NEW.id AND kind='COURSE')
BEGIN
    SELECT RAISE(ABORT, 'course scope required');
END;
CREATE TABLE course_members (
    course_id TEXT NOT NULL REFERENCES courses(id),
    learner_id TEXT NOT NULL REFERENCES learners(id),
    role TEXT NOT NULL CHECK(role IN ('TEACHER','ASSISTANT','STUDENT')),
    joined_at INTEGER NOT NULL,
    PRIMARY KEY(course_id,learner_id)
);
CREATE UNIQUE INDEX one_teacher ON course_members(course_id) WHERE role='TEACHER';
CREATE INDEX courses_for_learner ON course_members(learner_id,course_id);
CREATE TABLE assistant_grants (
    course_id TEXT NOT NULL,
    learner_id TEXT NOT NULL,
    prior_student_at INTEGER,
    granted_at INTEGER NOT NULL,
    PRIMARY KEY(course_id,learner_id),
    FOREIGN KEY(course_id,learner_id) REFERENCES course_members(course_id,learner_id) ON DELETE CASCADE
);
CREATE TABLE membership_history (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id TEXT NOT NULL REFERENCES courses(id),
    learner_id TEXT NOT NULL REFERENCES learners(id),
    old_role TEXT CHECK(old_role IN ('TEACHER','ASSISTANT','STUDENT')),
    new_role TEXT CHECK(new_role IN ('TEACHER','ASSISTANT','STUDENT')),
    changed_by TEXT NOT NULL REFERENCES learners(id),
    changed_at INTEGER NOT NULL,
    CHECK(old_role IS NOT new_role)
);
CREATE INDEX membership_at ON membership_history(course_id,changed_at,sequence);
CREATE TABLE course_invites (
    code TEXT PRIMARY KEY NOT NULL CHECK(length(code)=6 AND code NOT GLOB '*[^0-9]*'),
    course_id TEXT NOT NULL REFERENCES courses(id),
    issued_at INTEGER NOT NULL,
    expires_at INTEGER CHECK(expires_at IS NULL OR expires_at>issued_at),
    revoked_at INTEGER
);
CREATE UNIQUE INDEX one_current_invite ON course_invites(course_id) WHERE revoked_at IS NULL;

CREATE TABLE course_libraries (
    course_id TEXT NOT NULL REFERENCES courses(id),
    library_id TEXT PRIMARY KEY NOT NULL REFERENCES libraries(id) ON DELETE CASCADE
);
CREATE INDEX libraries_by_course ON course_libraries(course_id,library_id);
CREATE TRIGGER restrict_library_link BEFORE INSERT ON scope_libraries
WHEN (SELECT kind FROM scopes WHERE id=NEW.scope_id)='COURSE' AND NOT EXISTS (
    SELECT 1 FROM course_libraries WHERE course_id=NEW.scope_id AND library_id=NEW.library_id
) OR EXISTS (SELECT 1 FROM course_libraries WHERE library_id=NEW.library_id AND course_id<>NEW.scope_id)
BEGIN
    SELECT RAISE(ABORT, 'library outside scope');
END;
