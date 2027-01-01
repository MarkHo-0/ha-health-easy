import unittest

from devices.er307uwb import (
    build_initialization_packet,
    decode_notification,
    matches_advertisement,
    process_notification,
)


class RulerDeviceTests(unittest.TestCase):
    def test_identifies_ruler_from_advertisement(self):
        manufacturer_data = {0x52AC: bytes.fromhex("66 55 44 33 22 11")}

        self.assertTrue(matches_advertisement(manufacturer_data, "ER307UWB"))
        self.assertFalse(matches_advertisement(manufacturer_data, "unrelated"))

    def test_decodes_verified_measurement_and_checksum(self):
        reading = decode_notification(bytes.fromhex("AC 53 A0 3A 98 09 00 3B"))

        self.assertIsNotNone(reading)
        self.assertEqual(reading["length_cm"], 150.0)
        self.assertEqual(reading["measurement_type"], 0)
        self.assertEqual(reading["unit"], 1)
        self.assertTrue(reading["has_measurement"])
        self.assertTrue(reading["checksum_ok"])

    def test_marks_invalid_checksum(self):
        reading = decode_notification(bytes.fromhex("AC 53 A0 3A 98 09 00 00"))

        self.assertIsNotNone(reading)
        self.assertFalse(reading["checksum_ok"])

    def test_rejects_non_measurement_ruler_packets(self):
        self.assertIsNone(
            decode_notification(bytes.fromhex("AC 53 C0 3A 98 09 00 3B"))
        )
        self.assertFalse(
            decode_notification(bytes.fromhex("AC 53 A1 00 6D 09 00 3B"))[
                "has_measurement"
            ]
        )

    def test_decodes_a4_a5_packet_with_explicit_body_and_unit(self):
        reading = decode_notification(
            bytes.fromhex("AC 53 A5 3A 98 09 01 02 01 04")
        )

        self.assertIsNotNone(reading)
        self.assertTrue(reading["button_pressed"])
        self.assertEqual(reading["measurement_type"], 1)
        self.assertEqual(reading["body_type"], 2)
        self.assertEqual(reading["unit"], 1)
        self.assertTrue(reading["checksum_ok"])

    def test_builds_original_initialization_packet(self):
        packet = build_initialization_packet(
            timestamp=0,
            utc_offset_seconds=8 * 60 * 60,
        )

        self.assertEqual(len(packet), 20)
        self.assertEqual(
            packet,
            bytes.fromhex("AC 52 C0 01 01 00 00 00 00 01 E0 00 00 00 00 00 00 00 00 A3"),
        )

    def test_encodes_negative_utc_offset_with_sign_bit(self):
        packet = build_initialization_packet(
            timestamp=1,
            utc_offset_seconds=-5 * 60 * 60,
        )

        self.assertEqual(packet[9:11], b"\x81\x2C")

    def test_ignores_measurements_above_apk_max_length(self):
        payload = bytearray(b"\xA0" + (35001).to_bytes(2, "big") + b"\x09\x00")
        payload.append((1 << 5) | (sum(payload) & 0x1F))
        frames, write_packets, error = process_notification(
            None, b"\xAC\x53" + bytes(payload)
        )

        self.assertEqual(frames, [])
        self.assertEqual(write_packets, [])
        self.assertIsNone(error)


if __name__ == "__main__":
    unittest.main()
