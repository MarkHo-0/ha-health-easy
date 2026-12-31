import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from ble_service import BLEManager


class BLEServiceTests(unittest.TestCase):
    def setUp(self):
        self.manager = BLEManager(lambda _measurement: None)

    def test_completed_scale_record_uses_stable_a2_weight_and_user_id(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        stable_weight = bytes.fromhex("00 00 07 00 A2 00 00 01 04 28 00 0F")
        payload = (
            bytes.fromhex("65 53 F1 00 25 00 00 00 00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
            + b"\x01"
        )
        completed = (
            b"\x09\x00"
            + len(payload).to_bytes(2, "little")
            + b"\xA7"
            + payload
        )

        self.manager._on_notification(address, "scale", characteristic, stable_weight)
        self.assertEqual(
            self.manager.scale_measurement_snapshot(address)["stage"],
            "body_composition",
        )
        self.manager._on_notification(address, "scale", characteristic, completed)

        mac_address, reading_type, saved = self.manager._queue.get_nowait()
        self.assertEqual(mac_address, address)
        self.assertEqual(reading_type, "scale_measurement")
        self.assertEqual(saved["mac_address"], address)
        self.assertEqual(saved["user_id"], 306856)
        self.assertEqual(saved["weight_kg"], 66.6)
        self.assertNotIn("weight_stable", saved)
        self.assertEqual(len(saved["raw_electrodes"]), 10)
        snapshot = self.manager.scale_measurement_snapshot(address)
        self.assertEqual(snapshot["stage"], "complete")
        self.assertEqual(snapshot["body_composition"]["user_id"], 306856)
        self.manager.mark_scale_measurement_persisted(address, saved, 17)
        self.assertEqual(
            self.manager.scale_measurement_snapshot(address)["result_id"], 17
        )

    def test_scale_can_save_stable_weight_without_body_composition(self):
        persist = Mock(return_value=18)
        manager = BLEManager(persist)
        manager._queue = asyncio.Queue()
        address = "AA:BB:CC:DD:EE:FF"
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        stable_weight = bytes.fromhex("00 00 07 00 A2 00 00 01 04 28 00 0F")
        payload = (
            bytes.fromhex("65 53 F1 00 25 00 00 00 00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
            + b"\x01"
        )
        completed = (
            b"\x09\x00"
            + len(payload).to_bytes(2, "little")
            + b"\xA7"
            + payload
        )

        manager.start_scale_measurement(address)
        manager._on_notification(address, "scale", characteristic, stable_weight)
        self.assertEqual(
            manager.persist_scale_weight_only(address),
            18,
        )

        saved = persist.call_args.args[0]
        self.assertEqual(saved["weight_kg"], 66.6)
        self.assertIsNone(saved["user_id"])
        self.assertIsNone(saved["command"])
        self.assertEqual(saved["raw_electrodes"], [])
        snapshot = manager.scale_measurement_snapshot(address)
        self.assertEqual(snapshot["stage"], "complete")
        self.assertTrue(snapshot["weight_only"])

        manager._on_notification(address, "scale", characteristic, completed)
        self.assertTrue(manager._queue.empty())
        persist.assert_called_once()

    def test_completed_scale_record_without_stable_weight_is_not_queued(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        unstable_weight = bytes.fromhex("00 00 07 00 A2 01 00 01 04 28 00 0F")
        payload = (
            bytes.fromhex("65 53 F1 00 25 00 00 00 00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
            + b"\x01"
        )
        completed = (
            b"\x09\x00"
            + len(payload).to_bytes(2, "little")
            + b"\xA7"
            + payload
        )

        self.manager._on_notification(address, "scale", characteristic, unstable_weight)
        self.manager._on_notification(address, "scale", characteristic, completed)

        self.assertTrue(self.manager._queue.empty())

    def test_locked_ruler_measurement_is_buffered_once(self):
        locked = {
            "button_pressed": True,
            "length_cm": 150.0,
            "length_mm": 1500.0,
        }
        unlocked = {**locked, "button_pressed": False}
        with patch(
            "ble_service.time.monotonic",
            side_effect=[100.0, 100.1, 100.2, 100.3],
        ):
            self.manager._collect_ruler_measurement("AA:BB:CC:DD:EE:FF", locked)
            self.manager._collect_ruler_measurement("AA:BB:CC:DD:EE:FF", locked)
            self.manager._collect_ruler_measurement("AA:BB:CC:DD:EE:FF", unlocked)
            self.manager._collect_ruler_measurement("AA:BB:CC:DD:EE:FF", locked)

        pending = self.manager.pending_ruler_snapshot()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["length_cm"], 150.0)
        self.assertEqual(pending[0]["mac_address"], "AA:BB:CC:DD:EE:FF")

    def test_ruler_initialization_writes_after_subscribe_delay(self):
        address = "AA:BB:CC:DD:EE:FF"
        characteristic = object()

        class FakeServices:
            @staticmethod
            def get_characteristic(characteristic_uuid):
                assert characteristic_uuid.endswith("feb1-0000-1000-8000-00805f9b34fb")
                return characteristic

        client = Mock()
        client.services = FakeServices()
        client.write_gatt_char = AsyncMock()
        target = {
            "kind": "ruler",
            "write_characteristic": "0000feb1-0000-1000-8000-00805f9b34fb",
        }

        with (
            patch("ble_service.asyncio.sleep", new=AsyncMock()) as sleep,
            patch(
                "ble_service.er307uwb.build_initialization_packet",
                return_value=b"initialization",
            ) as build_packet,
        ):
            asyncio.run(self.manager._initialize_device(client, address, target))

        sleep.assert_awaited_once_with(0.3)
        build_packet.assert_called_once_with()
        client.write_gatt_char.assert_awaited_once_with(
            characteristic, b"initialization", response=True
        )

    def test_discovery_expires_after_three_minutes(self):
        with patch("ble_service.time.monotonic", side_effect=[10.0, 189.0, 190.0]):
            self.manager.start_discovery()
            active = self.manager.discovery_snapshot()
            expired = self.manager.discovery_snapshot()

        self.assertTrue(active["active"])
        self.assertEqual(active["remaining_seconds"], 1)
        self.assertFalse(expired["active"])

    def test_unknown_device_is_ignored_when_discovery_is_off(self):
        class FakeDevice:
            address = "AA:BB:CC:DD:EE:FF"
            name = "FG2415LB"

        class FakeAdvertisement:
            manufacturer_data = {}
            local_name = "FG2415LB"
            rssi = -40

        with (
            patch("ble_service.fg2415lb.matches_advertisement", return_value=True),
            patch("ble_service.er307uwb.matches_advertisement", return_value=False),
        ):
            self.manager._on_advertisement(FakeDevice(), FakeAdvertisement())

        self.assertEqual(self.manager.discovery_snapshot()["candidates"], [])
        self.assertEqual(self.manager.status_snapshot(), [])

    def test_unknown_device_is_only_a_candidate_during_discovery(self):
        class FakeDevice:
            address = "AA:BB:CC:DD:EE:FF"
            name = "FG2415LB"

        class FakeAdvertisement:
            manufacturer_data = {}
            local_name = "FG2415LB"
            rssi = -40

        with patch("ble_service.time.monotonic", return_value=100.0):
            self.manager.start_discovery()
            with (
                patch("ble_service.fg2415lb.matches_advertisement", return_value=True),
                patch("ble_service.er307uwb.matches_advertisement", return_value=False),
            ):
                self.manager._on_advertisement(FakeDevice(), FakeAdvertisement())

        candidates = self.manager.discovery_snapshot()["candidates"]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["address"], "AA:BB:CC:DD:EE:FF")
        self.assertEqual(self.manager.status_snapshot(), [])

    def test_registered_device_starts_a_gatt_connection(self):
        class FakeDevice:
            address = "AA:BB:CC:DD:EE:FF"
            name = "FG2415LB"

        class FakeAdvertisement:
            manufacturer_data = {}
            local_name = "FG2415LB"
            rssi = -40

        self.manager.register_device(
            {
                "mac_address": "AA:BB:CC:DD:EE:FF",
                "model": "FG2415LB",
                "name": "FG2415LB",
                "manufacturer": "ICOMON",
                "kind": "scale",
            }
        )

        def close_coroutine(coroutine):
            coroutine.close()

        with (
            patch("ble_service.fg2415lb.matches_advertisement", return_value=True),
            patch("ble_service.er307uwb.matches_advertisement", return_value=False),
            patch("ble_service.asyncio.create_task", side_effect=close_coroutine),
        ):
            self.manager._on_advertisement(FakeDevice(), FakeAdvertisement())

        self.assertIn("AA:BB:CC:DD:EE:FF", self.manager._connecting)
        self.assertEqual(self.manager.status_snapshot()[0]["status"], "connecting")

    def test_gatt_lifetime_emits_connected_and_disconnected_events(self):
        address = "AA:BB:CC:DD:EE:FF"
        target = {
            "mac_address": address,
            "name": "FG2415LB",
            "kind": "scale",
            "notify_characteristics": ("0000ffb2-0000-1000-8000-00805f9b34fb",),
        }
        self.manager.register_device(
            {
                **target,
                "model": "FG2415LB",
                "manufacturer": "ICOMON",
            }
        )

        class FakeClient:
            is_connected = True

            async def __aenter__(self):
                return self

            async def __aexit__(self, _type, _value, _traceback):
                self.is_connected = False

        client = FakeClient()

        async def disconnect_after_one_check(_seconds):
            client.is_connected = False

        with (
            patch("ble_service.BleakClient", return_value=client),
            patch.object(self.manager, "_subscribe", new=AsyncMock()),
            patch("ble_service.asyncio.sleep", side_effect=disconnect_after_one_check),
            patch("ble_service.event_bus.emit") as emit,
        ):
            asyncio.run(self.manager._connect(object(), target))

        self.assertEqual(
            [call.args[0] for call in emit.call_args_list],
            ["connected", "disconnected"],
        )
        self.assertEqual(
            [call.kwargs["mac_address"] for call in emit.call_args_list],
            [address, address],
        )
        self.assertEqual(self.manager.status_snapshot_for(address), "disconnected")


if __name__ == "__main__":
    unittest.main()
