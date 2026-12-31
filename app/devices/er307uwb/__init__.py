from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from flask import Blueprint

from ble_devices import matches_device_advertisement
from .database import batch_by_id, latest_batch, persist_batch


blueprint = Blueprint(
    "er307uwb",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/device-assets/er307uwb",
)
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
MEASURE_TEMPLATE = "er307uwb_measure.html"
RESULT_TEMPLATE = "er307uwb_result.html"

DEVICE = {
    "id": "ruler",
    "name": "Welland ER307UWB tape measure",
    "kind": "ruler",
    "model": "ER307UWB",
    "manufacturer": "WELLAND",
    "category": 5,
    "subtype": 2,
    "name_match": "er307uwb",
    "notify_characteristics": (
        "0000feb2-0000-1000-8000-00805f9b34fb",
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


def _round_measurement(value: float, decimals: int) -> float:
    if decimals <= 0:
        whole = int(value // 1)
        return float(whole + (value - whole > 0.4999))
    scale = 10**decimals
    whole = int(value // 1)
    scaled_fraction = (value - whole) * scale
    rounded_fraction = int(scaled_fraction // 1) + (
        scaled_fraction - int(scaled_fraction // 1) > 0.4999
    )
    return whole + rounded_fraction / scale


def decode_notification(data: bytes) -> Optional[dict[str, Any]]:
    if len(data) != 8 or data[0] not in (0xAC, 0xCA):
        return None

    message_type = data[1]
    payload = data[2:]
    device_type = payload[0]
    raw_length = int.from_bytes(payload[1:3], "big")
    precision = payload[3]
    checksum_sum = sum(payload[:-1])
    checksum_ok = (
        (checksum_sum & 0x1F) == (payload[-1] & 0x1F)
        if message_type <= 0x53 or message_type == 0xD2
        else (checksum_sum & 0xFF) == payload[-1]
    )

    has_measurement = raw_length > 0x6D
    raw_cm = raw_length / 100.0 if has_measurement else 0.0
    raw_inches = (raw_length * 3937) / 1_000_000.0 if has_measurement else 0.0
    point_cm = precision & 0x03
    point_inches = (precision >> 2) & 0x03
    inches = _round_measurement(raw_inches, point_inches)
    feet = int(inches // 12)
    return {
        "type": "measurement",
        "message_type": f"0x{message_type:02X}",
        "device_type": f"0x{device_type:02X}",
        "button_pressed": bool(device_type & 0x01),
        "raw": raw_length,
        "length_cm": _round_measurement(raw_cm, point_cm),
        "length_mm": round(raw_length / 10.0, 1) if has_measurement else 0.0,
        "length_inch": inches,
        "length_ft": feet,
        "length_ft_in": round(inches - feet * 12, 2),
        "checksum_ok": checksum_ok,
    }
