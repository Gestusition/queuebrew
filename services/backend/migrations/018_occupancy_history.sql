ALTER TABLE observations ADD COLUMN counter_stream_id TEXT;

CREATE TABLE occupancy_baselines (
    confirmed_at TEXT PRIMARY KEY,
    coverage_id INTEGER NOT NULL REFERENCES counter_coverage(id),
    confirmed_by TEXT NOT NULL
);

CREATE TABLE simulation_occupancy_hours (
    simulation_epoch INTEGER NOT NULL,
    start_at TEXT NOT NULL,
    through_at TEXT NOT NULL CHECK (through_at > start_at),
    peak_people INTEGER NOT NULL CHECK (peak_people >= 0),
    PRIMARY KEY (simulation_epoch, start_at)
);
CREATE INDEX simulation_occupancy_time_idx ON simulation_occupancy_hours(start_at);
