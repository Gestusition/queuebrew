CREATE TABLE sus_rounds (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
  start_date TEXT NOT NULL CHECK (date(start_date, '+0 days') IS start_date),
  end_date TEXT NOT NULL CHECK (date(end_date, '+0 days') IS end_date),
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES users(email),
  CHECK (start_date <= end_date)
);

CREATE INDEX sus_rounds_mode_dates_idx ON sus_rounds(mode, start_date, end_date);

CREATE TABLE sus_responses (
  round_id INTEGER NOT NULL REFERENCES sus_rounds(id),
  user_email TEXT NOT NULL REFERENCES users(email),
  answer_1 INTEGER NOT NULL CHECK (typeof(answer_1) = 'integer' AND answer_1 BETWEEN 1 AND 5),
  answer_2 INTEGER NOT NULL CHECK (typeof(answer_2) = 'integer' AND answer_2 BETWEEN 1 AND 5),
  answer_3 INTEGER NOT NULL CHECK (typeof(answer_3) = 'integer' AND answer_3 BETWEEN 1 AND 5),
  answer_4 INTEGER NOT NULL CHECK (typeof(answer_4) = 'integer' AND answer_4 BETWEEN 1 AND 5),
  answer_5 INTEGER NOT NULL CHECK (typeof(answer_5) = 'integer' AND answer_5 BETWEEN 1 AND 5),
  answer_6 INTEGER NOT NULL CHECK (typeof(answer_6) = 'integer' AND answer_6 BETWEEN 1 AND 5),
  answer_7 INTEGER NOT NULL CHECK (typeof(answer_7) = 'integer' AND answer_7 BETWEEN 1 AND 5),
  answer_8 INTEGER NOT NULL CHECK (typeof(answer_8) = 'integer' AND answer_8 BETWEEN 1 AND 5),
  answer_9 INTEGER NOT NULL CHECK (typeof(answer_9) = 'integer' AND answer_9 BETWEEN 1 AND 5),
  answer_10 INTEGER NOT NULL CHECK (typeof(answer_10) = 'integer' AND answer_10 BETWEEN 1 AND 5),
  submitted_at TEXT NOT NULL,
  PRIMARY KEY (round_id, user_email)
);
