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
ACKNOWLEDGED_COMMANDS = frozenset(
    (0xA1, 0xAA, 0xA3, 0xA4, 0xA5, 0xA7, 0xD0)
)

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
    "write_characteristic": "0000ffb1-0000-1000-8000-00805f9b34fb",
    "notification_write_response": False,
    "impedance_divisor": 10.0,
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
        body_length = int.from_bytes(buffer[offset + 1 : offset + 3], "big")
        end = offset + body_length + 5
        if end > len(buffer):
            break
        raw_packet = buffer[offset:end]
        packet, error = unpack_packet(raw_packet)
        if error is not None or packet is None:
            offset = end
            continue
        if packet["fragment_index"] != 0:
            offset = end
            continue
        reading = decode_packet(packet["body"])
        if reading is not None:
            reading.update(
                packet_id=packet["packet_id"],
                package_index=packet["fragment_index"],
                fragment_index=packet["fragment_index"],
                unit=packet["unit"],
            )
            frames.append(reading)
        offset = end
    return frames, buffer[offset:]


def unpack_packet(
    raw_packet: bytes,
    *,
    allow_fragment: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    if len(raw_packet) < 5:
        return None, "Scale notification is shorter than the protocol header."

    body_length = int.from_bytes(raw_packet[1:3], "big")
    actual_body_length = len(raw_packet) - 5
    if (
        actual_body_length > body_length
        or (not allow_fragment and actual_body_length != body_length)
    ):
        return None, (
            f"Scale notification length {len(raw_packet)} does not match the "
            f"declared body length {body_length}."
        )

    body = raw_packet[4:-1]
    checksum = raw_packet[-1]
    if (sum(body) & 0x1F) != (checksum & 0x1F):
        return None, "Scale notification checksum mismatch."

    return {
        "packet_id": raw_packet[0],
        "body_length": body_length,
        "fragment_index": raw_packet[3],
        "unit": (checksum >> 5) & 0x07,
        "body": body,
    }, None


class NotificationAssembler:
    def __init__(self) -> None:
        self._packet_id: int | None = None
        self._unit: int | None = None
        self._expected_length = 0
        self._expected_fragment = 0
        self._body = bytearray()
        self.last_error: str | None = None

    def reset(self) -> None:
        self._packet_id = None
        self._unit = None
        self._expected_length = 0
        self._expected_fragment = 0
        self._body.clear()
        self.last_error = None

    def feed(self, raw_packet: bytes) -> list[dict[str, Any]]:
        packet, error = unpack_packet(raw_packet, allow_fragment=True)
        if error is not None or packet is None:
            self.last_error = error
            self.reset()
            self.last_error = error
            return []

        fragment_index = packet["fragment_index"]
        if fragment_index == 0:
            self._start_packet(packet)
        elif (
            self._packet_id != packet["packet_id"]
            or self._unit != packet["unit"]
            or fragment_index != self._expected_fragment
        ):
            self.last_error = "Scale notification fragments are incomplete or out of order."
            self.reset()
            self.last_error = "Scale notification fragments are incomplete or out of order."
            return []

        remaining = self._expected_length - len(self._body)
        if len(packet["body"]) > remaining:
            self.last_error = "Scale notification contains more data than declared."
            self.reset()
            self.last_error = "Scale notification contains more data than declared."
            return []

        self._body.extend(packet["body"])
        self._expected_fragment += 1
        self.last_error = None
        if len(self._body) < self._expected_length:
            return []

        package_index = self._expected_fragment - 1
        complete = {
            "packet_id": self._packet_id,
            "package_index": package_index,
            "fragment_index": package_index,
            "unit": self._unit,
            "body": bytes(self._body),
        }
        self.reset()
        return [complete]

    def _start_packet(self, packet: dict[str, Any]) -> None:
        self._packet_id = packet["packet_id"]
        self._unit = packet["unit"]
        self._expected_length = packet["body_length"]
        self._expected_fragment = 0
        self._body.clear()
        self.last_error = None


def build_packet(
    body: bytes,
    *,
    packet_id: int = 0,
    unit: int = 0,
    fragment_index: int = 0,
) -> bytes:
    if not 0 <= packet_id <= 0xFF:
        raise ValueError("packet_id must fit in one byte")
    if not 0 <= unit <= 0x07:
        raise ValueError("unit must fit in three bits")
    if len(body) > 0xFFFF:
        raise ValueError("Scale packet body is too long")
    checksum = (sum(body) & 0x1F) | (unit << 5)
    return (
        bytes((packet_id,))
        + len(body).to_bytes(2, "big")
        + bytes((fragment_index,))
        + body
        + bytes((checksum,))
    )


def build_ack_packet(
    *,
    reply_package_index: int,
    packet_id: int = 0,
    unit: int = 0,
    state: int = 0,
) -> bytes:
    return build_packet(
        bytes((0xB0, reply_package_index & 0xFF, state & 0xFF)),
        packet_id=packet_id,
        unit=unit,
    )


class NotificationProcessor:
    def __init__(self) -> None:
        self._assembler = NotificationAssembler()
        self._tx_packet_id = 0

    def process(
        self, raw_packet: bytes
    ) -> tuple[list[dict[str, Any]], list[bytes], str | None]:
        packets = self._assembler.feed(raw_packet)
        if self._assembler.last_error is not None:
            return [], [], self._assembler.last_error

        readings: list[dict[str, Any]] = []
        write_packets: list[bytes] = []
        for packet in packets:
            command = packet["body"][0] if packet["body"] else None
            if command in ACKNOWLEDGED_COMMANDS:
                write_packets.append(
                    build_ack_packet(
                        reply_package_index=packet["package_index"],
                        packet_id=self._tx_packet_id,
                        unit=packet["unit"],
                    )
                )
                self._tx_packet_id = (self._tx_packet_id + 1) & 0xFF

            reading = decode_packet(packet["body"])
            if reading is not None:
                reading.update(
                    packet_id=packet["packet_id"],
                    package_index=packet["package_index"],
                    fragment_index=packet["fragment_index"],
                    unit=packet["unit"],
                )
                readings.append(reading)
        return readings, write_packets, None


def create_notification_processor() -> NotificationProcessor:
    return NotificationProcessor()


def process_notification(
    processor: NotificationProcessor, raw_packet: bytes
) -> tuple[list[dict[str, Any]], list[bytes], str | None]:
    return processor.process(raw_packet)


def decode_packet(body: bytes) -> Optional[dict[str, Any]]:
    if not body:
        return None
    return decode_payload(body[0], body[1:])


def decode_payload(command: int, payload: bytes) -> Optional[dict[str, Any]]:
    if command == 0xA2:
        if len(payload) < 6:
            return None
        grams = int.from_bytes(payload[1:5], "big")
        return {
            "type": "live_weight",
            "stable": payload[0] == 0,
            "stable_flag": payload[0],
            "weight_grams": grams,
            "weight_kg": round(grams / 1000.0, 2),
            "reserved": payload[5],
        }

    if command not in (0xA5, 0xA7) or len(payload) < 10:
        return None

    impedance_count = payload[9]
    impedance_end = 10 + impedance_count * 2
    if impedance_count > 32 or len(payload) < impedance_end + 4:
        return None

    raw_impedances = [
        int.from_bytes(payload[index : index + 2], "big")
        for index in range(10, impedance_end, 2)
    ]
    user_id = int.from_bytes(payload[impedance_end : impedance_end + 4], "big")
    packed_weight = int.from_bytes(payload[4:8], "big")
    weight_grams = packed_weight & 0x3FFFF
    return {
        "type": "body_composition" if command == 0xA7 else "history_record",
        "command": f"0x{command:02X}",
        "timestamp": int.from_bytes(payload[0:4], "big"),
        "bfa_type": (packed_weight >> 24) & 0xFF,
        "weight_grams": weight_grams,
        "weight_kg": round(weight_grams / 1000.0, 3),
        "kg_division": (packed_weight >> 18) & 0x07,
        "lb_division": (packed_weight >> 21) & 0x07,
        "impedance_count": impedance_count,
        "raw_impedances": raw_impedances,
        "impedances_ohm": [
            round(value / DEVICE["impedance_divisor"], 2) for value in raw_impedances
        ],
        "user_id": user_id,
        "record_type": (
            payload[impedance_end + 4]
            if len(payload) > impedance_end + 4
            else None
        ),
    }
