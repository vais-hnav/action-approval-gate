SCHEMA = """
CREATE TABLE IF NOT EXISTS grants (
    organization TEXT NOT NULL, user TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('request', 'review')),
    kind TEXT NOT NULL CHECK(kind IN ('payment', 'delete', 'email')),
    PRIMARY KEY (organization, user, role, kind)
);

CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY NOT NULL,
    organization TEXT NOT NULL, requester TEXT NOT NULL, retry_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('payment', 'delete', 'email')),
    payload TEXT NOT NULL,
    created_ms INTEGER NOT NULL, expires_ms INTEGER NOT NULL CHECK(expires_ms > created_ms),
    state TEXT NOT NULL CHECK(state IN ('pending','approved','denied','revoked','executed')),
    reviewer TEXT CHECK(reviewer <> requester),
    CHECK (state = 'revoked' OR (state = 'pending') = (reviewer IS NULL)),
    UNIQUE (organization, requester, retry_key)
);

CREATE TRIGGER IF NOT EXISTS fixed_intent
BEFORE UPDATE OF id, organization, requester, retry_key, kind, payload, created_ms, expires_ms
ON requests
BEGIN
    SELECT RAISE(ABORT, 'request details are immutable');
END;

CREATE TABLE IF NOT EXISTS events (
    sequence INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES requests(id),
    state TEXT NOT NULL, actor TEXT NOT NULL, at_ms INTEGER NOT NULL,
    UNIQUE (request_id, state)
);
"""
