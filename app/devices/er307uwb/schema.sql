CREATE TABLE IF NOT EXISTS ruler_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    measurement_count INTEGER NOT NULL CHECK (measurement_count > 0),
    measurements_json TEXT NOT NULL,
    confirmed_at TEXT NOT NULL
);
