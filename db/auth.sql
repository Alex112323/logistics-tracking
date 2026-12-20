CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    hashed_password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','courier','client')),
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '7 days',
    revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS active_sessions ON sessions(user_id) WHERE revoked_at IS NULL;

CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_hash BYTEA PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS refresh_session ON refresh_tokens(session_id);

\if :import_legacy
    \copy users(id,username,hashed_password,role,is_active,created_at) FROM 'users.csv' CSV
    SELECT setval('users_id_seq', COALESCE(max(id), 1), count(*)>0) FROM users;
\endif

GRANT SELECT, INSERT ON users, sessions, refresh_tokens TO auth_api;
GRANT UPDATE (role, is_active) ON users TO auth_api;
GRANT UPDATE (revoked_at) ON sessions TO auth_api;
GRANT UPDATE (used_at) ON refresh_tokens TO auth_api;
GRANT USAGE ON SEQUENCE users_id_seq TO auth_api;
