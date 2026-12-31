import unittest

from devices.fg2415lb import (
    NotificationAssembler,
    build_ack_packet,
    build_packet,
    matches_advertisement,
    split_frames,
)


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
        frame = build_packet(bytes.fromhex("A2 01 00 01 04 28 00"))
        first_frames, remaining = split_frames(frame[:8])
        second_frames, final_remaining = split_frames(remaining + frame[8:])

        self.assertEqual(first_frames, [])
        self.assertEqual(final_remaining, b"")
        self.assertEqual(second_frames[0]["weight_grams"], 66600)
        self.assertEqual(second_frames[0]["weight_kg"], 66.6)
        self.assertFalse(second_frames[0]["stable"])
        self.assertEqual(second_frames[0]["reserved"], 0)

    def test_decodes_body_composition_impedances_and_user_id(self):
        packed_weight = (37 << 24) | 66600
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )
        frame = build_packet(b"\xA7" + payload, packet_id=9)
        frames, remainder = split_frames(frame)

        self.assertEqual(remainder, b"")
        self.assertEqual(frames[0]["packet_id"], 9)
        self.assertEqual(frames[0]["user_id"], 306856)
        self.assertEqual(frames[0]["bfa_type"], 37)
        self.assertEqual(frames[0]["weight_grams"], 66600)
        self.assertEqual(frames[0]["weight_kg"], 66.6)
        self.assertEqual(frames[0]["impedance_count"], 10)
        self.assertEqual(frames[0]["impedances_ohm"][0], 100.0)

    def test_a5_record_preserves_its_user_id_as_history(self):
        packed_weight = (37 << 24) | 66600
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (307041).to_bytes(4, "big")
        )
        frame = build_packet(b"\xA5" + payload, packet_id=10)
        frames, remainder = split_frames(frame)

        self.assertEqual(remainder, b"")
        self.assertEqual(frames[0]["command"], "0xA5")
        self.assertEqual(frames[0]["type"], "history_record")
        self.assertEqual(frames[0]["user_id"], 307041)

    def test_rejects_scale_packet_with_invalid_checksum(self):
        frame = bytearray(build_packet(bytes.fromhex("A2 00 00 01 04 28 00")))
        frame[-1] ^= 0x01

        frames, remainder = split_frames(bytes(frame))

        self.assertEqual(frames, [])
        self.assertEqual(remainder, b"")

    def test_reassembles_notifications_by_declared_length_and_fragment_index(self):
        body = bytes.fromhex("A2 00 00 01 04 28 00")
        first_body = body[:3]
        second_body = body[3:]

        def fragment(index: int, chunk: bytes) -> bytes:
            checksum = (sum(chunk) & 0x1F) | (2 << 5)
            return (
                b"\x07"
                + len(body).to_bytes(2, "big")
                + bytes((index,))
                + chunk
                + bytes((checksum,))
            )

        assembler = NotificationAssembler()
        self.assertEqual(assembler.feed(fragment(0, first_body)), [])
        packets = assembler.feed(fragment(1, second_body))

        self.assertEqual(len(packets), 1)
        self.assertEqual(packets[0]["packet_id"], 7)
        self.assertEqual(packets[0]["package_index"], 1)
        self.assertEqual(packets[0]["unit"], 2)
        self.assertEqual(packets[0]["body"], body)

    def test_builds_b0_ack_with_transport_checksum(self):
        packet = build_ack_packet(reply_package_index=9, packet_id=3, unit=1)

        frames, remainder = split_frames(packet)

        self.assertEqual(remainder, b"")
        self.assertEqual(frames, [])
        self.assertEqual(packet[0], 3)
        self.assertEqual(packet[1:3], b"\x00\x03")
        self.assertEqual(packet[3], 0)
        self.assertEqual(packet[4:7], b"\xB0\x09\x00")
        self.assertEqual(packet[-1] & 0x1F, sum(packet[4:-1]) & 0x1F)


if __name__ == "__main__":
    unittest.main()
