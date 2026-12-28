-- 每个部署只有一份当前值。模型为空时沿用本次部署的默认型号。
-- 变更前后的七项值均与操作者和原因写入 006 的审计表。
CREATE TABLE system_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>=1),
    login_attempts INTEGER NOT NULL CHECK(typeof(login_attempts)='integer' AND login_attempts BETWEEN 1 AND 100),
    lock_minutes INTEGER NOT NULL CHECK(typeof(lock_minutes)='integer' AND lock_minutes BETWEEN 1 AND 1440),
    coach_steps INTEGER NOT NULL CHECK(typeof(coach_steps)='integer' AND coach_steps BETWEEN 1 AND 12),
    mastery_threshold REAL NOT NULL CHECK(mastery_threshold>0 AND mastery_threshold<=1),
    model TEXT CHECK(model IS NULL OR length(model) BETWEEN 1 AND 200),
    chunk_size INTEGER NOT NULL CHECK(typeof(chunk_size)='integer' AND chunk_size BETWEEN 1 AND 4000),
    chunk_overlap INTEGER NOT NULL CHECK(typeof(chunk_overlap)='integer' AND chunk_overlap>=0 AND chunk_overlap<chunk_size)
);
INSERT INTO system_settings VALUES(1,1,5,15,12,0.80,NULL,800,80);
