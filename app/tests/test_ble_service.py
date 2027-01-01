import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from ble_service import BLEManager
from devices import fg2415lb


class BLEServiceTests(unittest.TestCase):
    def setUp(self):
        self.manager = BLEManager(lambda _measurement: None)

    def test_completed_scale_record_prefers_a7_weight_and_user_id(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        stable_weight = fg2415lb.build_packet(
            bytes.fromhex("A2 00 00 01 04 28 00")
        )
        packed_weight = (37 << 24) | 65750
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )
        completed = fg2415lb.build_packet(b"\xA7" + payload, packet_id=9)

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
        self.assertEqual(saved["weight_kg"], 65.75)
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
        stable_weight = fg2415lb.build_packet(
            bytes.fromhex("A2 00 00 01 04 28 00")
        )
        packed_weight = (37 << 24) | 66600
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )
        completed = fg2415lb.build_packet(b"\xA7" + payload, packet_id=9)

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

    def test_completed_scale_record_uses_a7_weight_without_stable_a2(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        unstable_weight = fg2415lb.build_packet(
            bytes.fromhex("A2 01 00 01 04 28 00")
        )
        packed_weight = (37 << 24) | 66600
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )
        completed = fg2415lb.build_packet(b"\xA7" + payload, packet_id=9)

        self.manager._on_notification(address, "scale", characteristic, unstable_weight)
        self.manager._on_notification(address, "scale", characteristic, completed)

        _mac_address, reading_type, saved = self.manager._queue.get_nowait()
        self.assertEqual(reading_type, "scale_measurement")
        self.assertEqual(saved["weight_kg"], 66.6)

    def test_completed_scale_record_without_any_valid_weight_is_not_queued(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + (37 << 24).to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )

        self.manager._on_notification(
            address,
            "scale",
            characteristic,
            fg2415lb.build_packet(b"\xA7" + payload, packet_id=9),
        )

        self.assertTrue(self.manager._queue.empty())

    def test_a5_history_record_is_not_saved_as_live_measurement(self):
        self.manager._queue = asyncio.Queue()
        characteristic = "0000ffb2-0000-1000-8000-00805f9b34fb"
        address = "AA:BB:CC:DD:EE:FF"
        packed_weight = (37 << 24) | 66600
        payload = (
            (1_700_000_000).to_bytes(4, "big")
            + packed_weight.to_bytes(4, "big")
            + bytes.fromhex("00 0A")
            + b"".join(value.to_bytes(2, "big") for value in range(1000, 1010))
            + (306856).to_bytes(4, "big")
        )

        self.manager._on_notification(
            address,
            "scale",
            characteristic,
            fg2415lb.build_packet(b"\xA5" + payload, packet_id=10),
        )

        self.assertTrue(self.manager._queue.empty())

    def test_scale_ack_replies_with_package_index_not_transport_packet_id(self):
        async def exercise() -> bytes:
            self.manager._queue = asyncio.Queue()
            packed_weight = (37 << 24) | 66600
            payload = (
                (1_700_000_000).to_bytes(4, "big")
                + packed_weight.to_bytes(4, "big")
                + bytes.fromhex("00 0A")
                + b"".join(
                    value.to_bytes(2, "big") for value in range(1000, 1010)
                )
                + (306856).to_bytes(4, "big")
            )
            client = Mock()
            with patch.object(
                self.manager, "_write_device_packet", new_callable=AsyncMock
            ) as write_packet:
                self.manager._on_notification(
                    "AA:BB:CC:DD:EE:FF",
                    "scale",
                    "0000ffb2-0000-1000-8000-00805f9b34fb",
                    fg2415lb.build_packet(b"\xA7" + payload, packet_id=9),
                    client,
                )
                await asyncio.sleep(0)
                return write_packet.call_args.args[3]

        ack_packet = asyncio.run(exercise())

        self.assertEqual(ack_packet[0], 0)
        self.assertEqual(ack_packet[4:7], b"\xB0\x00\x00")

    def test_locked_ruler_measurement_is_buffered_once(self):
        locked = {
            "button_pressed": True,
            "length_cm": 150.0,
            "length_mm": 1500.0,
            "length_inch": 59.06,
            "length_ft": 4,
            "length_ft_in": 11.06,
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

    def test_generic_notification_path_supports_ruler(self):
        self.manager._on_notification(
            "AA:BB:CC:DD:EE:FF",
            "ER307UWB",
            "0000feb2-0000-1000-8000-00805f9b34fb",
            bytes.fromhex("AC 53 A1 3A 98 09 00 3C"),
        )

        pending = self.manager.pending_ruler_snapshot()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["length_cm"], 150.0)

    def test_ruler_live_snapshot_tracks_unlocked_and_locked_frames(self):
        address = "AA:BB:CC:DD:EE:FF"
        self.manager._on_notification(
            address,
            "ER307UWB",
            "0000feb2-0000-1000-8000-00805f9b34fb",
            bytes.fromhex("AC 53 A0 01 2C 09 00 16"),
        )

        live = self.manager.ruler_live_snapshot(address)
        self.assertIsNotNone(live)
        self.assertEqual(live["length_cm"], 3.0)
        self.assertFalse(live["button_pressed"])

        self.manager._on_notification(
            address,
            "ER307UWB",
            "0000feb2-0000-1000-8000-00805f9b34fb",
            bytes.fromhex("AC 53 A1 01 2C 09 00 17"),
        )

        live = self.manager.ruler_live_snapshot(address)
        self.assertTrue(live["button_pressed"])
        self.assertEqual(len(self.manager.pending_ruler_snapshot(address)), 1)

    def test_ruler_confirm_button_emits_short_and_long_press_events(self):
        address = "AA:BB:CC:DD:EE:FF"
        reading = {
            "length_cm": 150.0,
            "length_mm": 1500.0,
            "length_inch": 59.06,
            "length_ft": 4,
            "length_ft_in": 11.06,
        }
        with (
            patch(
                "ble_service.time.monotonic",
                side_effect=[100.0, 100.2, 101.3],
            ),
            patch("ble_service.event_bus.emit") as emit,
        ):
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": True}
            )
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": False}
            )
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": False}
            )

        emit.assert_called_once_with(
            "confirm_button",
            mac_address=address,
            event_type="pressed",
            duration_seconds=0.0,
        )

        with (
            patch(
                "ble_service.time.monotonic",
                side_effect=[200.0, 201.0],
            ),
            patch("ble_service.event_bus.emit") as emit,
        ):
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": True}
            )
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": True}
            )

        emit.assert_called_once_with(
            "confirm_button",
            mac_address=address,
            event_type="long_pressed",
            duration_seconds=1.0,
        )

    def test_ruler_single_press_emits_pressed_when_notifications_stop(self):
        address = "AA:BB:CC:DD:EE:FF"
        reading = {
            "length_cm": 150.0,
            "length_mm": 1500.0,
            "length_inch": 59.06,
            "length_ft": 4,
            "length_ft_in": 11.06,
            "button_pressed": True,
        }
        scheduled = []

        class FakeTimer:
            def __init__(self, _interval, function, args=()):
                self.function = function
                self.args = args
                self.daemon = False
                self.cancelled = False
                scheduled.append(self)

            def start(self):
                pass

            def cancel(self):
                self.cancelled = True

        with (
            patch("ble_service.threading.Timer", side_effect=FakeTimer),
            patch("ble_service.time.monotonic", side_effect=[300.0, 305.0]),
            patch("ble_service.event_bus.emit") as emit,
        ):
            self.manager._collect_ruler_measurement(address, reading)
            emit.assert_not_called()
            self.assertEqual(len(scheduled), 1)
            scheduled[-1].function(*scheduled[-1].args)
            self.assertEqual(emit.call_count, 1)

            self.manager._collect_ruler_measurement(address, reading)
            self.assertEqual(len(scheduled), 2)
            scheduled[-1].function(*scheduled[-1].args)
            self.assertEqual(emit.call_count, 2)

        for call in emit.call_args_list:
            self.assertEqual(call.kwargs["event_type"], "pressed")

    def test_ruler_unlocked_frame_does_not_extend_release_timer(self):
        address = "AA:BB:CC:DD:EE:FF"
        reading = {
            "length_cm": 150.0,
            "length_mm": 1500.0,
            "length_inch": 59.06,
            "length_ft": 4,
            "length_ft_in": 11.06,
        }
        scheduled = []

        class FakeTimer:
            def __init__(self, _interval, function, args=()):
                self.function = function
                self.args = args
                self.daemon = False
                self.cancelled = False
                scheduled.append(self)

            def start(self):
                pass

            def cancel(self):
                self.cancelled = True

        with (
            patch("ble_service.threading.Timer", side_effect=FakeTimer),
            patch("ble_service.time.monotonic", side_effect=[100.0, 100.2]),
            patch("ble_service.event_bus.emit") as emit,
        ):
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": True}
            )
            self.manager._collect_ruler_measurement(
                address, {**reading, "button_pressed": False}
            )
            self.assertEqual(len(scheduled), 1)
            self.assertFalse(scheduled[0].cancelled)
            scheduled[0].function(*scheduled[0].args)

        emit.assert_called_once_with(
            "confirm_button",
            mac_address=address,
            event_type="pressed",
            duration_seconds=0.0,
        )

    def test_ruler_disconnect_flushes_pending_short_press(self):
        address = "AA:BB:CC:DD:EE:FF"
        reading = {
            "length_cm": 150.0,
            "length_mm": 1500.0,
            "length_inch": 59.06,
            "length_ft": 4,
            "length_ft_in": 11.06,
            "button_pressed": True,
        }
        with (
            patch("ble_service.threading.Timer") as timer_cls,
            patch("ble_service.time.monotonic", return_value=400.0),
            patch("ble_service.event_bus.emit") as emit,
        ):
            self.manager._collect_ruler_measurement(address, reading)
            emit.assert_not_called()
            self.manager._reset_ruler_interaction(address)

        timer_cls.return_value.cancel.assert_called_once_with()
        emit.assert_called_once_with(
            "confirm_button",
            mac_address=address,
            event_type="pressed",
            duration_seconds=0.0,
        )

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
            "model": "ER307UWB",
            "write_characteristic": "0000feb1-0000-1000-8000-00805f9b34fb",
        }

        with (
            patch("ble_service.asyncio.sleep", new=AsyncMock()) as sleep,
            patch(
                "devices.er307uwb.build_initialization_packet",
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
            patch("devices.fg2415lb.matches_advertisement", return_value=True),
            patch("devices.er307uwb.matches_advertisement", return_value=False),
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
                patch("devices.fg2415lb.matches_advertisement", return_value=True),
                patch("devices.er307uwb.matches_advertisement", return_value=False),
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
            patch("devices.fg2415lb.matches_advertisement", return_value=True),
            patch("devices.er307uwb.matches_advertisement", return_value=False),
            patch("ble_service.asyncio.create_task", side_effect=close_coroutine),
        ):
            self.manager._on_advertisement(FakeDevice(), FakeAdvertisement())

        self.assertIn("AA:BB:CC:DD:EE:FF", self.manager._connecting)
        self.assertEqual(self.manager.status_snapshot()[0]["status"], "connecting")
        self.assertEqual(self.manager.status_snapshot()[0]["rssi"], -40)
        self.assertIsNotNone(self.manager.status_snapshot()[0]["last_seen"])

    def test_gatt_lifetime_emits_connected_and_disconnected_events(self):
        address = "AA:BB:CC:DD:EE:FF"
        target = {
            "mac_address": address,
            "name": "FG2415LB",
            "kind": "scale",
            "model": "FG2415LB",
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

        async def disconnect_after_one_check(seconds):
            if seconds > 0:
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

    def test_scan_mode_switches_to_active_for_frontend_and_back_to_passive(self):
        with patch("ble_service.time.monotonic", side_effect=[100.0, 100.0, 105.0, 111.0]):
            self.assertEqual(self.manager.desired_scan_mode(), "passive")
            self.manager.notify_frontend_active()
            self.assertEqual(self.manager.desired_scan_mode(), "active")
            self.assertEqual(self.manager.desired_scan_mode(), "passive")

    def test_adaptive_retry_delay_resets_after_successful_connection(self):
        address = "AA:BB:CC:DD:EE:FF"
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=False), 1.0
        )
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=False), 2.0
        )
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=False), 3.0
        )
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=False), 3.0
        )
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=True), 0.5
        )
        self.assertEqual(
            self.manager._next_retry_delay(address, connected=False), 1.0
        )

    def test_connect_pauses_scanner_until_connected(self):
        address = "AA:BB:CC:DD:EE:FF"
        target = {
            "mac_address": address,
            "name": "ER307UWB",
            "kind": "ruler",
            "model": "ER307UWB",
            "notify_characteristics": ("0000feb2-0000-1000-8000-00805f9b34fb",),
        }
        self.manager.register_device({**target, "manufacturer": "WELLAND"})
        pause_counts = []
        manager = self.manager

        class FakeClient:
            is_connected = True

            async def __aenter__(self):
                pause_counts.append(("connecting", manager._scanner_pause_count))
                return self

            async def __aexit__(self, _type, _value, _traceback):
                self.is_connected = False

        client = FakeClient()

        async def record_and_disconnect(seconds):
            if seconds > 0:
                pause_counts.append(("connected", manager._scanner_pause_count))
                client.is_connected = False

        with (
            patch("ble_service.BleakClient", return_value=client),
            patch.object(self.manager, "_subscribe", new=AsyncMock()),
            patch("ble_service.asyncio.sleep", side_effect=record_and_disconnect),
            patch("ble_service.event_bus.emit"),
        ):
            asyncio.run(self.manager._connect(object(), target))

        self.assertEqual(pause_counts, [("connecting", 1), ("connected", 0)])
        self.assertEqual(self.manager._scanner_pause_count, 0)


if __name__ == "__main__":
    unittest.main()
