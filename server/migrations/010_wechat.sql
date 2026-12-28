-- One verified Mini Program identity per account within an application.
-- The subject is needed for delivery. Never persist session_key or raw login codes.
CREATE TABLE wechat_bindings (
    app_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    bound_at INTEGER NOT NULL,
    PRIMARY KEY (app_id,account_id),
    UNIQUE(app_id,subject)
);

CREATE TABLE wechat_spent_codes (
    code_hash TEXT PRIMARY KEY NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX wechat_code_expiry ON wechat_spent_codes(expires_at);

-- Only hashes identify a browser, mobile session, short-lived grant or QR challenge.
CREATE TABLE wechat_challenges (
    digest TEXT PRIMARY KEY NOT NULL,
    app_id TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('NEW','LOGIN','BIND','GRANT')),
    owner_digest TEXT NOT NULL,
    scanner_digest TEXT,
    pairing_hash TEXT,
    pairing_errors INTEGER NOT NULL DEFAULT 0 CHECK(pairing_errors BETWEEN 0 AND 5),
    subject TEXT,
    account_id TEXT REFERENCES accounts(id),
    template_id TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at>created_at),
    status TEXT NOT NULL CHECK(status IN ('WAITING','APPROVED','CONSUMED','CANCELLED')),
    decision TEXT CHECK(decision IN ('accept','reject','ban','filter')),
    CHECK (purpose!='GRANT' OR (account_id IS NOT NULL AND template_id IS NOT NULL)),
    CHECK (purpose!='NEW' OR subject IS NOT NULL)
);
CREATE INDEX wechat_challenge_owner ON wechat_challenges(owner_digest,purpose);
CREATE INDEX wechat_challenge_expiry ON wechat_challenges(expires_at);

CREATE TABLE wechat_subscriptions (
    app_id TEXT NOT NULL,
    account_id TEXT NOT NULL,
    template_id TEXT NOT NULL,
    remaining INTEGER NOT NULL CHECK(remaining>=0),
    revision INTEGER NOT NULL CHECK(revision>0),
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(app_id,account_id) REFERENCES wechat_bindings(app_id,account_id),
    PRIMARY KEY(app_id,account_id)
);

-- Reserve the account's Beijing calendar day before calling the provider.
-- A lost response may already have reached WeChat. Do not resend it.
CREATE TABLE wechat_deliveries (
    id TEXT PRIMARY KEY NOT NULL,
    day TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    app_id TEXT,
    template_id TEXT,
    subscription_revision INTEGER,
    point_count INTEGER NOT NULL CHECK(point_count>0),
    status TEXT NOT NULL CHECK(status IN ('UNAUTHORIZED','PRECHECK_FAILED','IN_FLIGHT','SENT','FAILED')),
    attempted INTEGER NOT NULL CHECK(attempted IN (0,1)),
    created_at INTEGER NOT NULL,
    completed_at INTEGER,
    outcome TEXT,
    UNIQUE(account_id,day),
    CHECK((status='IN_FLIGHT')=(completed_at IS NULL)),
    CHECK(attempted=1 OR status IN ('UNAUTHORIZED','PRECHECK_FAILED'))
);
CREATE INDEX wechat_deliveries_day ON wechat_deliveries(day,status);
