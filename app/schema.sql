CREATE TABLE IF NOT EXISTS devices (
    mac_address TEXT PRIMARY KEY COLLATE NOCASE,
    model TEXT NOT NULL,
    name TEXT NOT NULL,
    manufacturer TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('scale', 'ruler')),
    added_at TEXT NOT NULL,
    home_assistant_registered INTEGER NOT NULL DEFAULT 0
        CHECK (home_assistant_registered IN (0, 1))
);

CREATE TABLE IF NOT EXISTS person_bindings (
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    person_entity_id TEXT NOT NULL,
    person_name TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, external_id)
);
