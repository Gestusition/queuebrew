CREATE TABLE observations (
  id BIGSERIAL PRIMARY KEY,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  arrivals INTEGER NOT NULL CHECK (arrivals >= 0),
  departures INTEGER NOT NULL CHECK (departures >= 0),
  occupancy INTEGER NOT NULL CHECK (occupancy >= 0),
  observed_wait_minutes NUMERIC(6,2),
  source TEXT NOT NULL DEFAULT 'sensor'
);

CREATE INDEX observations_recorded_at_idx ON observations (recorded_at DESC);

WITH samples AS (
  SELECT d, h,
    GREATEST(4, ROUND(
      8 + 29 * EXP(-POWER((h - 12.5) / 2.1, 2))
        + 9 * EXP(-POWER((h - 18.0) / 2.4, 2))
        + 3 * COS(d * 0.9)
    ))::INTEGER AS occupancy
  FROM generate_series(0, 29) AS d
  CROSS JOIN generate_series(8, 20) AS h
  WHERE d > 0 OR h < EXTRACT(HOUR FROM NOW() AT TIME ZONE 'Europe/Istanbul')
)
INSERT INTO observations (recorded_at, arrivals, departures, occupancy, observed_wait_minutes, source)
SELECT
  (date_trunc('day', NOW() AT TIME ZONE 'Europe/Istanbul') - (d || ' days')::interval + (h || ' hours')::interval) AT TIME ZONE 'Europe/Istanbul',
  8 + ((d * 3 + h * 7) % 12),
  7 + ((d * 5 + h * 3) % 11),
  occupancy,
  GREATEST(3, ROUND(4 + occupancy * 0.65 + ((d + h) % 4)))::NUMERIC,
  'demo'
FROM samples;

INSERT INTO observations (recorded_at, arrivals, departures, occupancy, observed_wait_minutes, source)
VALUES (NOW(), 18, 12, 26, 23.5, 'demo');
