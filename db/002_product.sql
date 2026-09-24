ALTER TABLE observations ADD COLUMN IF NOT EXISTS menu_category TEXT;
ALTER TABLE observations ADD COLUMN IF NOT EXISTS service_seconds NUMERIC(8,2);
ALTER TABLE observations ADD COLUMN IF NOT EXISTS event_id UUID;
CREATE UNIQUE INDEX IF NOT EXISTS observations_event_id_idx
  ON observations (event_id) WHERE event_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS tickets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  number BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  called_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ,
  status TEXT NOT NULL DEFAULT 'waiting'
    CHECK (status IN ('waiting', 'called', 'completed')),
  queue_at_arrival INTEGER NOT NULL DEFAULT 0,
  menu_category TEXT
);
CREATE INDEX IF NOT EXISTS tickets_status_created_idx ON tickets (status, created_at);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
  endpoint TEXT PRIMARY KEY,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
