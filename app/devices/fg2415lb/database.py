import json
import sqlite3
from typing import Any


def persist_measurement(
    connection: sqlite3.Connection, measurement: dict[str, Any]
) -> int:
    cursor = connection.execute(
        """
        INSERT INTO scale_measurements (
            mac_address, user_id, weight_kg, bfa_type, command,
            device_timestamp, raw_electrodes_json, electrodes_ohm_json,
            received_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            measurement["mac_address"],
            measurement["user_id"],
            measurement["weight_kg"],
            measurement["bfa_type"],
            measurement["command"],
            measurement["device_timestamp"],
            json.dumps(measurement.get("raw_electrodes", []), separators=(",", ":")),
            json.dumps(measurement.get("electrodes_ohm", []), separators=(",", ":")),
            measurement["received_at"],
        ),
    )
    if cursor.lastrowid is None:
        raise sqlite3.DatabaseError("Scale measurement insert returned no row ID.")
    return cursor.lastrowid


def latest_measurement(connection: sqlite3.Connection) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT id, mac_address, user_id, weight_kg, bfa_type, command,
               device_timestamp, raw_electrodes_json, electrodes_ohm_json,
               received_at
        FROM scale_measurements
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    return _measurement_from_row(row)


def measurement_by_id(
    connection: sqlite3.Connection, measurement_id: int, mac_address: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT id, mac_address, user_id, weight_kg, bfa_type, command,
               device_timestamp, raw_electrodes_json, electrodes_ohm_json,
               received_at
        FROM scale_measurements
        WHERE id = ? AND mac_address = ?
        """,
        (measurement_id, mac_address),
    ).fetchone()
    return None if row is None else _measurement_from_row(row)


def _measurement_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "mac_address": row["mac_address"],
        "user_id": row["user_id"],
        "weight_kg": row["weight_kg"],
        "bfa_type": row["bfa_type"],
        "command": row["command"],
        "device_timestamp": row["device_timestamp"],
        "raw_electrodes": json.loads(row["raw_electrodes_json"]),
        "electrodes_ohm": json.loads(row["electrodes_ohm_json"]),
        "received_at": row["received_at"],
    }
