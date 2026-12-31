CREATE TABLE IF NOT EXISTS scale_measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mac_address TEXT NOT NULL,
    user_id INTEGER,
    weight_kg REAL NOT NULL,
    bfa_type INTEGER,
    command TEXT CHECK (command IN ('0xA5', '0xA7')),
    device_timestamp INTEGER,
    raw_electrodes_json TEXT NOT NULL,
    electrodes_ohm_json TEXT NOT NULL,
    received_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scale_measurements_user_timestamp
    ON scale_measurements (user_id, device_timestamp);
CREATE INDEX IF NOT EXISTS idx_scale_measurements_mac_timestamp
    ON scale_measurements (mac_address, device_timestamp);
