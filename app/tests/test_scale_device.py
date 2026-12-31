import unittest

from devices.fg2415lb import matches_advertisement, split_frames


class ScaleDeviceTests(unittest.TestCase):
    def test_identifies_scale_from_advertisement(self):
        manufacturer_data = {
            0x2CAC: bytes.fromhex(
                "66 55 44 33 22 11 33 91 1E 1A 0A 01 25 00 00 D4 00"
            )
        }

        self.assertTrue(matches_advertisement(manufacturer_data, "icomon"))
        self.assertFalse(matches_advertisement(manufacturer_data, "unrelated"))

    def test_reassembles_and_decodes_live_weight(self):
        frame = bytes.fromhex("00 00 07 00 A2 01 00 01 04 28 00 10")
        first_frames, remaining = split_frames(frame[:8])
        second_frames, final_remaining = split_frames(remaining + frame[8:])

        self.assertEqual(first_frames, [])
        self.assertEqual(final_remaining, b"")
        self.assertEqual(second_frames[0]["weight_grams"], 66600)
        self.assertEqual(second_frames[0]["weight_kg"], 66.6)
        self.assertFalse(second_frames[0]["stable"])

    def test_decodes_body_composition_impedances_and_user_id(self):
        payload = (
            bytes.fromhex("65 53 F1 00 25 00 00 00 00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
            + b"\x01"
        )
        frame = b"\x09\x00" + len(payload).to_bytes(2, "little") + b"\xA7" + payload
        frames, remainder = split_frames(frame)

        self.assertEqual(remainder, b"")
        self.assertEqual(frames[0]["user_id"], 306856)
        self.assertEqual(frames[0]["bfa_type"], 37)
        self.assertEqual(frames[0]["impedance_count"], 10)
        self.assertEqual(frames[0]["impedances_ohm"][0], 100.0)

    def test_a5_record_preserves_its_user_id(self):
        payload = (
            bytes.fromhex("65 53 F1 00 25 00 00 00 00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (307041).to_bytes(4, "big")
            + b"\x01"
        )
        frame = b"\x09\x00" + len(payload).to_bytes(2, "little") + b"\xA5" + payload
        frames, remainder = split_frames(frame)

        self.assertEqual(remainder, b"")
        self.assertEqual(frames[0]["command"], "0xA5")
        self.assertEqual(frames[0]["user_id"], 307041)


if __name__ == "__main__":
    unittest.main()
