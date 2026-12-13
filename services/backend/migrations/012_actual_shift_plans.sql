-- Each intraday report remains an independent observation. The effective schedule carries a
-- report forward to the next change or the closing time in force when it was recorded.
CREATE TABLE actual_shift_changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  service_date TEXT NOT NULL CHECK (date(service_date, '+0 days') IS service_date),
  mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
  start_time TEXT NOT NULL CHECK (start_time GLOB '[0-2][0-9]:[0-5][0-9]' AND start_time <= '23:59'),
  close_time TEXT NOT NULL CHECK (close_time GLOB '[0-2][0-9]:[0-5][0-9]' AND close_time <= '23:59'),
  serving INTEGER NOT NULL CHECK (typeof(serving) = 'integer' AND serving BETWEEN 1 AND 6),
  payment INTEGER NOT NULL CHECK (typeof(payment) = 'integer' AND payment BETWEEN 1 AND 6),
  observed_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  recorded_by TEXT NOT NULL,
  CHECK (start_time < close_time)
);

CREATE INDEX actual_shift_changes_day_idx
  ON actual_shift_changes(service_date, mode, start_time, observed_at, recorded_at, id);

CREATE TABLE actual_shift_confirmations (
  service_date TEXT NOT NULL CHECK (date(service_date, '+0 days') IS service_date),
  mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
  confirmed_at TEXT NOT NULL,
  confirmed_by TEXT NOT NULL,
  PRIMARY KEY (service_date, mode)
);
