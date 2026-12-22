CREATE TABLE IF NOT EXISTS processed_events (
    event_id TEXT PRIMARY KEY,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS notifications (
    id BIGSERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL REFERENCES processed_events(event_id),
    client_id TEXT NOT NULL,
    tracking_no TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS inbox ON notifications(client_id, id DESC);

GRANT SELECT, UPDATE (read_at) ON notifications TO notification_api;
GRANT INSERT ON processed_events, notifications TO notification_worker;
GRANT USAGE ON SEQUENCE notifications_id_seq TO notification_worker;
