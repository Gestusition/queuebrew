CREATE TABLE counter_coverage (
    id INTEGER PRIMARY KEY,
    stream_id TEXT NOT NULL,
    start_at TEXT NOT NULL,
    through_at TEXT NOT NULL CHECK (through_at >= start_at)
);
CREATE INDEX counter_coverage_time_idx ON counter_coverage(start_at, through_at);
