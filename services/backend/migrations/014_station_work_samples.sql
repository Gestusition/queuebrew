CREATE TABLE station_work_samples (
    service_date TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
    station TEXT NOT NULL CHECK (station IN ('serving', 'payment')),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL CHECK (end_time > start_time),
    staffed_minutes REAL NOT NULL CHECK (staffed_minutes >= 0),
    busy_minutes REAL NOT NULL CHECK (busy_minutes >= 0 AND busy_minutes <= staffed_minutes),
    recorded_at TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES users(email),
    PRIMARY KEY (service_date, mode, station, start_time, end_time)
);
