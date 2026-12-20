CREATE TABLE stopwatch_pairs (
  id INTEGER PRIMARY KEY,
  entry_at TEXT NOT NULL,
  payment_at TEXT NOT NULL CHECK (payment_at > entry_at),
  recorded_at TEXT NOT NULL,
  recorded_by TEXT NOT NULL REFERENCES users(email)
);
CREATE INDEX stopwatch_pairs_entry_idx ON stopwatch_pairs(entry_at, id);
