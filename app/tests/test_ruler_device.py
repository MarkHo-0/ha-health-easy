import unittest

from devices.er307uwb import decode_notification, matches_advertisement


class RulerDeviceTests(unittest.TestCase):
    def test_identifies_ruler_from_advertisement(self):
        manufacturer_data = {0x52AC: bytes.fromhex("66 55 44 33 22 11")}

        self.assertTrue(matches_advertisement(manufacturer_data, "ER307UWB"))
        self.assertFalse(matches_advertisement(manufacturer_data, "unrelated"))

    def test_decodes_verified_measurement_and_checksum(self):
        reading = decode_notification(bytes.fromhex("AC 53 A0 3A 98 09 00 3B"))

        self.assertIsNotNone(reading)
        self.assertEqual(reading["length_cm"], 150.0)
        self.assertTrue(reading["checksum_ok"])

    def test_marks_invalid_checksum(self):
        reading = decode_notification(bytes.fromhex("AC 53 A0 3A 98 09 00 00"))

        self.assertIsNotNone(reading)
        self.assertFalse(reading["checksum_ok"])


if __name__ == "__main__":
    unittest.main()
