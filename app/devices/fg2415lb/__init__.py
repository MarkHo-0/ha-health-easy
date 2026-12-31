from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from flask import Blueprint

from ble_devices import matches_device_advertisement
from .database import (
    latest_measurement,
    measurement_by_id,
    persist_measurement,
)


blueprint = Blueprint(
    "fg2415lb",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/device-assets/fg2415lb",
)
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
MEASURE_TEMPLATE = "fg2415lb_measure.html"
RESULT_TEMPLATE = "fg2415lb_result.html"

DEVICE = {
    "id": "scale",
    "name": "iComon 8-electrode body composition scale",
    "kind": "scale",
    "model": "FG2415LB",
    "manufacturer": "ICOMON",
    "category": 2,
    "subtype": 12,
    "name_match": "icomon",
    "notify_characteristics": (
        "0000ffb3-0000-1000-8000-00805f9b34fb",
        "0000ffb2-0000-1000-8000-00805f9b34fb",
    ),
}


def matches_advertisement(
    manufacturer_data: dict[int, bytes], advertised_name: str | None = None
) -> bool:
    return matches_device_advertisement(
        manufacturer_data,
        expected_category=DEVICE["category"],
        expected_subtype=DEVICE["subtype"],
        expected_name=DEVICE["name_match"],
        advertised_name=advertised_name,
    )


def split_frames(buffer: bytes) -> tuple[list[dict[str, Any]], bytes]:
    frames: list[dict[str, Any]] = []
    offset = 0
    while offset + 5 <= len(buffer):
        sequence = int.from_bytes(buffer[offset : offset + 2], "little")
        payload_length = int.from_bytes(buffer[offset + 2 : offset + 4], "little")
        end = offset + 5 + payload_length
        if end > len(buffer):
            break
        command = buffer[offset + 4]
        payload = buffer[offset + 5 : end]
        reading = decode_payload(command, payload)
        if reading is not None:
            reading["sequence"] = sequence
            frames.append(reading)
        offset = end
    return frames, buffer[offset:]


def decode_payload(command: int, payload: bytes) -> Optional[dict[str, Any]]:
    if command == 0xA2:
        if len(payload) < 7:
            return None
        grams = int.from_bytes(payload[1:5], "big")
        return {
            "type": "live_weight",
            "stable": payload[0] == 0,
            "stable_flag": payload[0],
            "weight_grams": grams,
            "weight_kg": round(grams / 1000.0, 2),
            "signal": payload[6],
        }

    if command not in (0xA5, 0xA7) or len(payload) < 10:
        return None

    impedance_count = payload[9]
    impedance_end = 10 + impedance_count * 2
    if impedance_count > 32 or len(payload) < impedance_end + 5:
        return None

    raw_impedances = [
        int.from_bytes(payload[index : index + 2], "big")
        for index in range(10, impedance_end, 2)
    ]
    user_id = int.from_bytes(payload[impedance_end : impedance_end + 4], "big")
    return {
        "type": "body_composition",
        "command": f"0x{command:02X}",
        "timestamp": int.from_bytes(payload[0:4], "big"),
        "bfa_type": payload[4],
        "impedance_count": impedance_count,
        "raw_impedances": raw_impedances,
        "impedances_ohm": [round(value / 10.0, 2) for value in raw_impedances],
        "user_id": user_id,
        "record_type": payload[impedance_end + 4],
    }
