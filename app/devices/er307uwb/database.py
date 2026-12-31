import json
import sqlite3
from typing import Any


def persist_batch(
    connection: sqlite3.Connection,
    measurements: list[dict[str, Any]],
    confirmed_at: str,
) -> int:
    cursor = connection.execute(
        """
        INSERT INTO ruler_batches (
            measurement_count, measurements_json, confirmed_at
        ) VALUES (?, ?, ?)
        """,
        (
            len(measurements),
            json.dumps(
                [
                    {
                        "mac_address": item["mac_address"],
                        "length_cm": item["length_cm"],
                        "length_mm": item["length_mm"],
                        "measured_at": item["measured_at"],
                    }
                    for item in measurements
                ],
                separators=(",", ":"),
            ),
            confirmed_at,
        ),
    )
    if cursor.lastrowid is None:
        raise sqlite3.DatabaseError("Ruler batch insert returned no row ID.")
    return cursor.lastrowid


def latest_batch(connection: sqlite3.Connection) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT id, measurement_count, measurements_json, confirmed_at
        FROM ruler_batches
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "measurement_count": row["measurement_count"],
        "measurements": json.loads(row["measurements_json"]),
        "confirmed_at": row["confirmed_at"],
    }


def batch_by_id(
    connection: sqlite3.Connection, batch_id: int, mac_address: str
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT id, measurement_count, measurements_json, confirmed_at
        FROM ruler_batches
        WHERE id = ?
        """,
        (batch_id,),
    ).fetchone()
    if row is None:
        return None
    result = {
        "id": row["id"],
        "measurement_count": row["measurement_count"],
        "measurements": json.loads(row["measurements_json"]),
        "confirmed_at": row["confirmed_at"],
    }
    if not any(item["mac_address"] == mac_address for item in result["measurements"]):
        return None
    return result
