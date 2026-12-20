CREATE TABLE web_push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    session_token_hash TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    expires_at TEXT,
    application_server_key TEXT NOT NULL
);
CREATE INDEX web_push_subscription_session_idx ON web_push_subscriptions(session_token_hash);

CREATE TABLE web_push_alert_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    last_sent_at TEXT
);
