-- The wait model now reads only door entries and the day's shift plan (wait_model.py).
-- People who leave through the door have finished eating, so arrivals minus departures is not a
-- queue: the derived occupancy and the fields of the retired occupancy model are dropped. Raw
-- arrivals and departures stay.
ALTER TABLE observations DROP COLUMN occupancy;
ALTER TABLE observations DROP COLUMN observed_wait_minutes;
ALTER TABLE observations DROP COLUMN service_seconds;
ALTER TABLE observations DROP COLUMN menu_category;
CREATE INDEX IF NOT EXISTS observations_source_recorded_at_idx ON observations(source, recorded_at);

-- Servers per station and time for one service date, kept apart per data mode.
CREATE TABLE IF NOT EXISTS shift_plans (
  service_date TEXT NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
  plan TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by TEXT,
  PRIMARY KEY (service_date, mode)
);

-- Carry a saved cafeteria profile over to the new fields: stations take the service times
-- measured on 27 Nov 2026 and the usual staff of one per station (two serving food, one at the
-- register), the queue-length alert becomes a wait alert, and whole opening and closing hours
-- become clock times (service starts at 11:30, which the old hour 11 stood for).
UPDATE settings
SET value = json_set(
  json_remove(value, '$.wetShare', '$.menuCategories', '$.occupancyAlertThreshold', '$.targetWaitMinutes',
    '$.maxUtilization', '$.maxServers', '$.openHour', '$.closeHour'),
  '$.openTime', CASE json_extract(value, '$.openHour') WHEN 11 THEN '11:30'
    ELSE printf('%02d:00', json_extract(value, '$.openHour')) END,
  '$.closeTime', CASE WHEN json_extract(value, '$.closeHour') >= 24 THEN '23:59'
    ELSE printf('%02d:00', json_extract(value, '$.closeHour')) END,
  '$.waitAlertMinutes', 10,
  '$.stations', json('[
    {"id": "soup", "name": "Soup and rice", "serviceSeconds": 14.82, "serviceSdSeconds": 2.69, "staff": 1},
    {"id": "main", "name": "Main dish", "serviceSeconds": 19.26, "serviceSdSeconds": 4.0, "staff": 1},
    {"id": "payment", "name": "Payment", "serviceSeconds": 13.62, "serviceSdSeconds": 6.85, "staff": 1}
  ]')
)
WHERE key = 'cafeteria';
