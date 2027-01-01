from __future__ import annotations

import asyncio
import copy
import logging
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from devices import DEVICE_MODULES, DEVICE_MODULES_BY_KIND
from event import event_bus


DISCOVERY_SECONDS = 180
FRONTEND_ACTIVE_SECONDS = 10.0
NORMAL_DISCONNECT_RETRY_SECONDS = 0.5
FAILED_CONNECT_RETRY_SCHEDULE = (1.0, 2.0, 3.0)
RULER_LONG_PRESS_SECONDS = 1.0
RULER_RELEASE_SECONDS = 1.0
PASSIVE_ADVERTISEMENT_PATTERNS = [
    (0, 0xFF, b"\xAC"),
    (0, 0xFF, b"\xCA"),
    (2, 0xFF, b"\xAC"),
    (2, 0xFF, b"\xCA"),
]

LOGGER = logging.getLogger("health_easy.ble")
PersistMeasurement = Callable[[dict[str, Any]], int | None]


class BLEManager:
    def __init__(self, persist_measurement: PersistMeasurement):
        self._persist_measurement = persist_measurement
        self._state_lock = threading.RLock()
        self._known_devices: dict[str, dict[str, Any]] = {}
        self._states: dict[str, dict[str, Any]] = {}
        self._connecting: set[str] = set()
        self._retry_after: dict[str, float] = {}
        self._connect_failures: dict[str, int] = {}
        self._frontend_active_until: float = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._scan_changed: asyncio.Event | None = None
        self._scanner_pause_count = 0
        self._current_scan_mode: str | None = None
        self._weight_state: dict[str, dict[str, Any]] = {}
        self._weight_lock = threading.RLock()
        self._notification_processors: dict[tuple[str, str], Any] = {}
        self._queue: asyncio.Queue[tuple[str, str, dict[str, Any]]] | None = None
        self._thread: threading.Thread | None = None
        self._discovery_lock = threading.Lock()
        self._discovery_deadline: float | None = None
        self._candidates: dict[str, dict[str, Any]] = {}
        self._pending_ruler_lock = threading.Lock()
        self._pending_ruler_readings: list[dict[str, Any]] = []
        self._ruler_live_readings: dict[str, dict[str, Any]] = {}
        self._next_ruler_reading_id = 1
        self._ruler_interaction_lock = threading.Lock()
        self._ruler_locked: dict[str, bool] = {}
        self._ruler_unlocked_since: dict[str, float | None] = {}
        self._ruler_button_started: dict[str, float] = {}
        self._ruler_button_last_pressed: dict[str, float] = {}
        self._ruler_long_press_emitted: set[str] = set()
        self._ruler_release_timers: dict[str, threading.Timer] = {}

    def load_registered_devices(self, devices: list[dict[str, Any]]) -> None:
        with self._state_lock:
            for device in devices:
                address = device["mac_address"].upper()
                module = DEVICE_MODULES.get(device["model"])
                if module is None:
                    LOGGER.warning(
                        "Ignoring registered device %s with unsupported model %s.",
                        address,
                        device["model"],
                    )
                    continue
                known = {
                    **module.DEVICE,
                    **device,
                    "mac_address": address,
                }
                self._known_devices[address] = known
                self._states[address] = self._new_state(known)

    @staticmethod
    def _new_state(device: dict[str, Any]) -> dict[str, Any]:
        return {
            "address": device["mac_address"],
            "name": device["name"],
            "model": device["model"],
            "kind": device["kind"],
            "added_at": device.get("added_at"),
            "home_assistant_registered": bool(
                device.get("home_assistant_registered", False)
            ),
            "status": "scanning",
            "last_seen": None,
            "rssi": None,
            "error": None,
        }

    def register_device(self, device: dict[str, Any]) -> None:
        address = device["mac_address"].upper()
        module = DEVICE_MODULES[device["model"]]
        known = {
            **module.DEVICE,
            **device,
            "mac_address": address,
        }
        with self._state_lock:
            self._known_devices[address] = known
            self._states[address] = self._new_state(known)
        self.stop_discovery(clear_candidates=True)

    def remove_registered_device(self, address: str) -> None:
        normalized = address.upper()
        with self._state_lock:
            self._known_devices.pop(normalized, None)
            self._states.pop(normalized, None)

    def mark_device_registered_in_home_assistant(self, address: str) -> None:
        normalized = address.upper()
        with self._state_lock:
            known = self._known_devices.get(normalized)
            state = self._states.get(normalized)
            if known is not None:
                known["home_assistant_registered"] = True
            if state is not None:
                state["home_assistant_registered"] = True

    def rename_device(self, address: str, name: str) -> None:
        normalized = address.upper()
        with self._state_lock:
            known = self._known_devices.get(normalized)
            state = self._states.get(normalized)
            if known is not None:
                known["name"] = name
            if state is not None:
                state["name"] = name

    def start(self) -> None:
        if os.environ.get("BLE_ENABLED", "true").lower() not in ("1", "true", "yes"):
            self._set_all_status("disabled")
            self._emit_disconnected_for_known_devices()
            LOGGER.info("Bluetooth scanning is disabled by configuration.")
            return
        if self._thread is not None:
            return
        self._set_all_status("scanning")
        self._emit_disconnected_for_known_devices()
        self._thread = threading.Thread(
            target=self._thread_main, name="ble-manager", daemon=True
        )
        self._thread.start()

    def _emit_disconnected_for_known_devices(self) -> None:
        with self._state_lock:
            addresses = tuple(self._known_devices)
        for address in addresses:
            event_bus.emit("disconnected", mac_address=address)

    def start_discovery(self) -> None:
        with self._discovery_lock:
            self._candidates.clear()
            self._discovery_deadline = time.monotonic() + DISCOVERY_SECONDS
        self._signal_scan_change()
        LOGGER.info("Started a %s-second BLE device discovery.", DISCOVERY_SECONDS)

    def stop_discovery(self, clear_candidates: bool = True) -> None:
        with self._discovery_lock:
            self._discovery_deadline = None
            if clear_candidates:
                self._candidates.clear()
        self._signal_scan_change()

    def notify_frontend_active(self) -> None:
        self._frontend_active_until = time.monotonic() + FRONTEND_ACTIVE_SECONDS
        if self._current_scan_mode != "active":
            self._signal_scan_change()

    def desired_scan_mode(self) -> str:
        now = time.monotonic()
        with self._discovery_lock:
            discovery_active = (
                self._discovery_deadline is not None
                and now < self._discovery_deadline
            )
        if discovery_active or now < self._frontend_active_until:
            return "active"
        return "passive"

    def _next_retry_delay(self, address: str, *, connected: bool) -> float:
        if connected:
            self._connect_failures.pop(address, None)
            return NORMAL_DISCONNECT_RETRY_SECONDS
        failures = self._connect_failures.get(address, 0) + 1
        self._connect_failures[address] = failures
        index = min(failures - 1, len(FAILED_CONNECT_RETRY_SCHEDULE) - 1)
        return FAILED_CONNECT_RETRY_SCHEDULE[index]

    def _signal_scan_change(self) -> None:
        loop = self._loop
        event = self._scan_changed
        if loop is not None and event is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass

    def _build_scanner(self, mode: str) -> BleakScanner:
        if mode == "active":
            return BleakScanner(
                detection_callback=self._on_advertisement,
                scanning_mode="active",
            )
        return BleakScanner(
            detection_callback=self._on_advertisement,
            scanning_mode="passive",
            bluez={"or_patterns": PASSIVE_ADVERTISEMENT_PATTERNS},
        )

    def discovery_snapshot(self) -> dict[str, Any]:
        with self._discovery_lock:
            seconds_left = (
                max(0.0, self._discovery_deadline - time.monotonic())
                if self._discovery_deadline is not None
                else 0.0
            )
            return {
                "active": seconds_left > 0,
                "remaining_seconds": math.ceil(seconds_left),
                "candidates": [dict(candidate) for candidate in self._candidates.values()],
            }

    def candidate_snapshot(self, address: str) -> dict[str, Any] | None:
        with self._discovery_lock:
            candidate = self._candidates.get(address.upper())
            return dict(candidate) if candidate is not None else None

    def dismiss_candidate(self, address: str) -> bool:
        with self._discovery_lock:
            return self._candidates.pop(address.upper(), None) is not None

    def status_snapshot(self) -> list[dict[str, Any]]:
        with self._state_lock:
            return [dict(state) for state in self._states.values()]

    def pending_ruler_snapshot(
        self, address: str | None = None
    ) -> list[dict[str, Any]]:
        with self._pending_ruler_lock:
            return [
                dict(reading)
                for reading in self._pending_ruler_readings
                if address is None or reading["mac_address"] == address.upper()
            ]

    def ruler_live_snapshot(self, address: str) -> dict[str, Any] | None:
        with self._pending_ruler_lock:
            reading = self._ruler_live_readings.get(address.upper())
            return dict(reading) if reading is not None else None

    def start_scale_measurement(self, address: str) -> None:
        normalized = address.upper()
        with self._weight_lock:
            self._weight_state[normalized] = {
                "signature": None,
                "live_weight_kg": None,
                "weight_stable": False,
                "stable_kg": None,
                "stage": "waiting_for_weight",
                "body_composition": None,
                "result_id": None,
                "weight_only": False,
            }

    def persist_scale_weight_only(self, address: str) -> int | None:
        normalized = address.upper()
        with self._weight_lock:
            state = self._weight_state.get(normalized)
            if state is None or state["stable_kg"] is None:
                return None
            if state["result_id"] is not None:
                return state["result_id"]
            body_composition = state["body_composition"]
            if (
                body_composition is not None
                and body_composition["persistence_error"] is None
            ):
                return None

            measurement = {
                "mac_address": normalized,
                "user_id": None,
                "weight_kg": state["stable_kg"],
                "bfa_type": None,
                "command": None,
                "device_timestamp": None,
                "raw_electrodes": [],
                "electrodes_ohm": [],
                "received_at": datetime.now(timezone.utc).isoformat(),
            }
            result_id = self._persist_measurement(measurement)
            if result_id is None:
                return None
            state["stage"] = "complete"
            state["body_composition"] = None
            state["result_id"] = result_id
            state["weight_only"] = True
            return result_id

    def scale_measurement_snapshot(self, address: str) -> dict[str, Any] | None:
        with self._weight_lock:
            state = self._weight_state.get(address.upper())
            return None if state is None else copy.deepcopy(state)

    def remove_ruler_readings(self, reading_ids: list[int]) -> None:
        confirmed_ids = set(reading_ids)
        with self._pending_ruler_lock:
            self._pending_ruler_readings = [
                reading
                for reading in self._pending_ruler_readings
                if reading["id"] not in confirmed_ids
            ]

    def _set_status(
        self, address: str, status: str, error: str | None = None
    ) -> None:
        with self._state_lock:
            state = self._states.get(address)
            if state is not None:
                state["status"] = status
                state["error"] = error

    def _set_all_status(self, status: str, error: str | None = None) -> None:
        with self._state_lock:
            for state in self._states.values():
                state["status"] = status
                state["error"] = error

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except (BleakError, OSError, ImportError) as error:
            LOGGER.exception("Bluetooth scanner stopped unexpectedly.")
            self._set_all_status("unavailable", str(error))
            self._emit_disconnected_for_known_devices()

    async def _run(self) -> None:
        self._queue = asyncio.Queue(maxsize=256)
        self._loop = asyncio.get_running_loop()
        self._scan_changed = asyncio.Event()
        persist_task = asyncio.create_task(self._persist_loop())
        scanner: BleakScanner | None = None
        try:
            while True:
                self._scan_changed.clear()
                target_mode = (
                    None
                    if self._scanner_pause_count > 0
                    else self.desired_scan_mode()
                )
                if target_mode != self._current_scan_mode:
                    if scanner is not None:
                        await scanner.stop()
                        scanner = None
                    if target_mode is not None:
                        scanner = self._build_scanner(target_mode)
                        await scanner.start()
                        LOGGER.info(
                            "Bluetooth scanning started (mode=%s).", target_mode
                        )
                    self._current_scan_mode = target_mode

                if self._current_scan_mode == "active":
                    now = time.monotonic()
                    with self._discovery_lock:
                        discovery_remaining = (
                            max(0.0, self._discovery_deadline - now)
                            if self._discovery_deadline is not None
                            else 0.0
                        )
                    frontend_remaining = max(
                        0.0, self._frontend_active_until - now
                    )
                    timeout = max(
                        0.1,
                        min(5.0, max(discovery_remaining, frontend_remaining)),
                    )
                    try:
                        await asyncio.wait_for(
                            self._scan_changed.wait(), timeout=timeout
                        )
                    except asyncio.TimeoutError:
                        continue
                else:
                    await self._scan_changed.wait()
        finally:
            if scanner is not None:
                await scanner.stop()
            self._current_scan_mode = None
            self._loop = None
            self._scan_changed = None
            persist_task.cancel()

    def _on_advertisement(self, device: Any, advertisement: Any) -> None:
        module = next(
            (
                item
                for item in DEVICE_MODULES.values()
                if item.matches_advertisement(
                    advertisement.manufacturer_data,
                    advertisement.local_name or device.name,
                )
            ),
            None,
        )
        if module is None:
            return

        address = device.address.upper()
        with self._state_lock:
            known = self._known_devices.get(address)
            if known is not None and known["model"] != module.DEVICE["model"]:
                return

        if known is None:
            with self._discovery_lock:
                if (
                    self._discovery_deadline is None
                    or time.monotonic() >= self._discovery_deadline
                ):
                    return
                name = advertisement.local_name or device.name or module.DEVICE["name"]
                self._candidates[address] = {
                    "address": address,
                    "name": name,
                    "model": module.DEVICE["model"],
                    "kind": module.DEVICE["kind"],
                    "manufacturer": module.DEVICE["manufacturer"],
                    "rssi": getattr(advertisement, "rssi", None),
                }
            return

        with self._state_lock:
            state = self._states[address]
            state["last_seen"] = datetime.now(timezone.utc).isoformat()
            state["rssi"] = getattr(advertisement, "rssi", None)
            state["address"] = address
        if address in self._connecting:
            return
        if time.monotonic() < self._retry_after.get(address, 0):
            return
        self._connecting.add(address)
        self._set_status(address, "connecting")
        target = {**module.DEVICE, **known, "address": address}
        asyncio.create_task(self._connect(device, target))

    async def _connect(self, device: Any, target: dict[str, Any]) -> None:
        address = target["mac_address"]
        connected = False
        scanner_paused = True
        self._scanner_pause_count += 1
        self._signal_scan_change()
        try:
            await asyncio.sleep(0)
            async with BleakClient(device) as client:
                connected = True
                self._connect_failures.pop(address, None)
                if scanner_paused:
                    self._scanner_pause_count = max(
                        0, self._scanner_pause_count - 1
                    )
                    scanner_paused = False
                    self._signal_scan_change()
                self._set_status(address, "connected")
                event_bus.emit("connected", mac_address=address)
                await self._subscribe(client, address, target)
                await self._initialize_device(client, address, target)
                LOGGER.info("Connected to %s (%s).", target["name"], address)
                while client.is_connected:
                    await asyncio.sleep(1)
        except (BleakError, OSError, asyncio.TimeoutError) as error:
            LOGGER.warning("BLE connection to %s failed: %s", target["name"], error)
            self._set_status(address, "disconnected", str(error))
        finally:
            if scanner_paused:
                self._scanner_pause_count = max(
                    0, self._scanner_pause_count - 1
                )
                self._signal_scan_change()
            self._connecting.discard(address)
            self._retry_after[address] = time.monotonic() + self._next_retry_delay(
                address, connected=connected
            )
            if connected:
                event_bus.emit("disconnected", mac_address=address)
                self._reset_ruler_interaction(address)
                if self.status_snapshot_for(address) != "disconnected":
                    self._set_status(address, "disconnected")
            with self._weight_lock:
                self._weight_state.pop(address, None)
            for key in [
                key for key in self._notification_processors if key[0] == address
            ]:
                self._notification_processors.pop(key, None)

    async def _subscribe(
        self,
        client: BleakClient,
        address: str,
        target: dict[str, Any],
    ) -> None:
        for characteristic in target["notify_characteristics"]:
            gatt_characteristic = client.services.get_characteristic(characteristic)
            if gatt_characteristic is None:
                error = f"Required notification characteristic {characteristic} not found."
                self._set_status(address, "unsupported_gatt", error)
                raise BleakError(error)
            await client.start_notify(
                gatt_characteristic,
                lambda _sender, data, char=characteristic: self._on_notification(
                    address, target["model"], char, bytes(data), client
                ),
            )
            LOGGER.info("Enabled notification %s for %s.", characteristic, address)

    async def _initialize_device(
        self, client: BleakClient, address: str, target: dict[str, Any]
    ) -> None:
        module = DEVICE_MODULES[target["model"]]
        build_initialization_packet = getattr(
            module, "build_initialization_packet", None
        )
        characteristic_uuid = target.get("write_characteristic")
        if build_initialization_packet is None or characteristic_uuid is None:
            return

        characteristic = client.services.get_characteristic(characteristic_uuid)
        if characteristic is None:
            error = f"Required write characteristic {characteristic_uuid} not found."
            self._set_status(address, "unsupported_gatt", error)
            raise BleakError(error)

        await asyncio.sleep(getattr(module, "INITIALIZATION_DELAY_SECONDS", 0.0))
        packet = build_initialization_packet()
        await client.write_gatt_char(
            characteristic,
            packet,
            response=getattr(module, "INITIALIZATION_WRITE_RESPONSE", False),
        )
        LOGGER.info("Initialized %s for %s.", target["model"], address)

    def status_snapshot_for(self, address: str) -> str:
        with self._state_lock:
            state = self._states.get(address)
            return state["status"] if state is not None else "removed"

    def _on_notification(
        self,
        address: str,
        device_identifier: str,
        characteristic: str,
        data: bytes,
        client: BleakClient | None = None,
    ) -> None:
        with self._state_lock:
            state = self._states.get(address)
            if state is not None:
                state["last_seen"] = datetime.now(timezone.utc).isoformat()
        module = DEVICE_MODULES.get(device_identifier)
        if module is None:
            module = DEVICE_MODULES_BY_KIND.get(device_identifier)
        if module is None:
            LOGGER.error(
                "Ignored notification from unsupported device identifier %s.",
                device_identifier,
            )
            return

        key = (address, characteristic)
        if key not in self._notification_processors:
            self._notification_processors[key] = (
                module.create_notification_processor()
            )
        processor = self._notification_processors[key]
        frames, write_packets, error = module.process_notification(processor, data)
        if error is not None:
            LOGGER.warning(
                "Ignored malformed notification from %s on %s: %s",
                address,
                characteristic,
                error,
            )
            return
        if client is not None and write_packets:
            self._schedule_device_writes(
                client,
                address,
                module.DEVICE["write_characteristic"],
                module.DEVICE.get("notification_write_response", False),
                write_packets,
            )
        with self._weight_lock:
            state = self._weight_state.setdefault(
                address,
                {
                    "signature": None,
                    "live_weight_kg": None,
                    "weight_stable": False,
                    "stable_kg": None,
                    "stage": "waiting_for_weight",
                    "body_composition": None,
                    "result_id": None,
                    "weight_only": False,
                },
            )
        for reading in frames:
            if reading["type"] == "measurement":
                self._collect_ruler_measurement(address, reading)
                continue
            if reading["type"] == "live_weight":
                with self._weight_lock:
                    if state["stage"] == "complete":
                        continue
                    signature = (reading["stable_flag"], reading["weight_grams"])
                    if signature == state["signature"]:
                        continue
                    state["signature"] = signature
                    state["live_weight_kg"] = reading["weight_kg"]
                    state["weight_stable"] = reading["stable"]
                    if reading["stable"]:
                        state["stable_kg"] = reading["weight_kg"]
                        state["stage"] = "body_composition"
                    else:
                        state["stable_kg"] = None
                        state["stage"] = "weight"
                continue

            if reading["type"] != "body_composition":
                continue
            if reading["impedance_count"] != 10:
                LOGGER.error(
                    "Ignored completed scale measurement with %s impedance values.",
                    reading["impedance_count"],
                )
                continue

            with self._weight_lock:
                if state["stage"] == "complete":
                    continue
                stable_weight = state["stable_kg"]
                completed_weight = reading.get("weight_kg")
                if completed_weight is None or completed_weight <= 0:
                    completed_weight = stable_weight
                if completed_weight is None:
                    LOGGER.error(
                        "Could not save completed scale measurement: no weight was available."
                    )
                    continue
                if (
                    stable_weight is not None
                    and abs(stable_weight - completed_weight) >= 0.01
                ):
                    LOGGER.warning(
                        "Scale A7 weight %.3f kg differs from stable A2 weight %.3f kg; "
                        "using A7 as the completed measurement.",
                        completed_weight,
                        stable_weight,
                    )
                measurement = {
                    "mac_address": address,
                    "user_id": reading["user_id"],
                    "weight_kg": completed_weight,
                    "bfa_type": reading["bfa_type"],
                    "command": reading["command"],
                    "device_timestamp": reading["timestamp"],
                    "raw_electrodes": reading["raw_impedances"],
                    "electrodes_ohm": reading["impedances_ohm"],
                    "received_at": datetime.now(timezone.utc).isoformat(),
                }
                state["stage"] = "complete"
                state["body_composition"] = {
                    **measurement,
                    "result_id": None,
                    "persistence_error": None,
                }
                state["result_id"] = None
                state["weight_only"] = False
            if not self._enqueue(address, "scale_measurement", measurement):
                self.mark_scale_measurement_persist_failed(
                    address, measurement, "Measurement queue is unavailable."
                )

    def _schedule_device_writes(
        self,
        client: BleakClient,
        address: str,
        characteristic_uuid: str,
        write_response: bool,
        packets: list[bytes],
    ) -> None:
        for packet in packets:
            asyncio.create_task(
                self._write_device_packet(
                    client, address, characteristic_uuid, packet, write_response
                ),
                name=f"device-write-{address}",
            )

    async def _write_device_packet(
        self,
        client: BleakClient,
        address: str,
        characteristic_uuid: str,
        packet: bytes,
        write_response: bool,
    ) -> None:
        characteristic = client.services.get_characteristic(characteristic_uuid)
        if characteristic is None:
            LOGGER.error(
                "Could not write protocol packet for %s: %s was not found.",
                address,
                characteristic_uuid,
            )
            return
        try:
            await client.write_gatt_char(
                characteristic, packet, response=write_response
            )
        except (BleakError, OSError) as error:
            LOGGER.warning(
                "Could not write protocol packet for %s: %s", address, error
            )

    def mark_scale_measurement_persisted(
        self, address: str, measurement: dict[str, Any], result_id: int | None
    ) -> None:
        if result_id is None:
            return
        with self._weight_lock:
            state = self._weight_state.get(address.upper())
            if state is None:
                return
            completed = state.get("body_composition")
            if (
                completed is not None
                and completed["user_id"] == measurement["user_id"]
                and completed["device_timestamp"] == measurement["device_timestamp"]
                and completed["command"] == measurement["command"]
            ):
                completed["result_id"] = result_id
                completed["persistence_error"] = None
                state["result_id"] = result_id
                state["weight_only"] = False

    def mark_scale_measurement_persist_failed(
        self, address: str, measurement: dict[str, Any], error: str
    ) -> None:
        with self._weight_lock:
            state = self._weight_state.get(address.upper())
            if state is None:
                return
            completed = state.get("body_composition")
            if (
                completed is not None
                and completed["user_id"] == measurement["user_id"]
                and completed["device_timestamp"] == measurement["device_timestamp"]
                and completed["command"] == measurement["command"]
            ):
                completed["persistence_error"] = error

    def _collect_ruler_measurement(
        self, address: str, reading: dict[str, Any]
    ) -> None:
        normalized_address = address.upper()
        now = time.monotonic()
        if reading.get("device_type") in ("0xA0", "0xA1"):
            with self._pending_ruler_lock:
                self._ruler_live_readings[normalized_address] = {
                    "mac_address": normalized_address,
                    "length_cm": reading["length_cm"],
                    "length_mm": reading["length_mm"],
                    "length_inch": reading["length_inch"],
                    "length_ft": reading["length_ft"],
                    "length_ft_in": reading["length_ft_in"],
                    "button_pressed": reading["button_pressed"],
                    "received_at": datetime.now(timezone.utc).isoformat(),
                }
        event_to_emit: tuple[str, float] | None = None
        should_buffer = False
        with self._ruler_interaction_lock:
            if not reading["button_pressed"]:
                unlocked_since = self._ruler_unlocked_since.get(normalized_address)
                if unlocked_since is None:
                    self._ruler_unlocked_since[normalized_address] = now
                    if (
                        normalized_address in self._ruler_button_started
                        and normalized_address not in self._ruler_release_timers
                    ):
                        self._schedule_ruler_release_locked(normalized_address)
                elif now - unlocked_since >= RULER_RELEASE_SECONDS:
                    self._cancel_ruler_release_locked(normalized_address)
                    self._ruler_locked[normalized_address] = False
                    event_to_emit = self._pop_ruler_button_event_locked(
                        normalized_address
                    )
            else:
                self._ruler_unlocked_since[normalized_address] = None
                self._schedule_ruler_release_locked(normalized_address)
                started_at = self._ruler_button_started.setdefault(
                    normalized_address, now
                )
                self._ruler_button_last_pressed[normalized_address] = now
                if (
                    now - started_at >= RULER_LONG_PRESS_SECONDS
                    and normalized_address not in self._ruler_long_press_emitted
                ):
                    self._ruler_long_press_emitted.add(normalized_address)
                    event_to_emit = ("long_pressed", now - started_at)
                if not self._ruler_locked.get(normalized_address, False):
                    self._ruler_locked[normalized_address] = True
                    should_buffer = True

        if should_buffer:
            with self._pending_ruler_lock:
                self._pending_ruler_readings.append(
                    {
                        "id": self._next_ruler_reading_id,
                        "mac_address": normalized_address,
                        "length_cm": reading["length_cm"],
                        "length_mm": reading["length_mm"],
                        "length_inch": reading["length_inch"],
                        "length_ft": reading["length_ft"],
                        "length_ft_in": reading["length_ft_in"],
                        "measured_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._next_ruler_reading_id += 1
        if event_to_emit is not None:
            event_type, duration_seconds = event_to_emit
            event_bus.emit(
                "confirm_button",
                mac_address=normalized_address,
                event_type=event_type,
                duration_seconds=duration_seconds,
            )

    def _schedule_ruler_release_locked(self, address: str) -> None:
        self._cancel_ruler_release_locked(address)
        timer = threading.Timer(
            RULER_RELEASE_SECONDS,
            self._complete_ruler_button,
            args=(address,),
        )
        timer.daemon = True
        self._ruler_release_timers[address] = timer
        timer.start()

    def _cancel_ruler_release_locked(self, address: str) -> None:
        timer = self._ruler_release_timers.pop(address, None)
        if timer is not None:
            timer.cancel()

    def _pop_ruler_button_event_locked(
        self, address: str
    ) -> tuple[str, float] | None:
        started_at = self._ruler_button_started.pop(address, None)
        last_pressed_at = self._ruler_button_last_pressed.pop(address, None)
        long_press_emitted = address in self._ruler_long_press_emitted
        self._ruler_long_press_emitted.discard(address)
        if started_at is None or last_pressed_at is None or long_press_emitted:
            return None
        duration = last_pressed_at - started_at
        event_type = (
            "long_pressed" if duration >= RULER_LONG_PRESS_SECONDS else "pressed"
        )
        return (event_type, duration)

    def _complete_ruler_button(self, address: str) -> None:
        with self._ruler_interaction_lock:
            self._ruler_release_timers.pop(address, None)
            self._ruler_locked[address] = False
            self._ruler_unlocked_since.pop(address, None)
            event_to_emit = self._pop_ruler_button_event_locked(address)
        if event_to_emit is not None:
            event_type, duration_seconds = event_to_emit
            event_bus.emit(
                "confirm_button",
                mac_address=address,
                event_type=event_type,
                duration_seconds=duration_seconds,
            )

    def _reset_ruler_interaction(self, address: str) -> None:
        normalized_address = address.upper()
        with self._ruler_interaction_lock:
            self._cancel_ruler_release_locked(normalized_address)
            event_to_emit = self._pop_ruler_button_event_locked(
                normalized_address
            )
            self._ruler_locked.pop(normalized_address, None)
            self._ruler_unlocked_since.pop(normalized_address, None)
        if event_to_emit is not None:
            event_type, duration_seconds = event_to_emit
            event_bus.emit(
                "confirm_button",
                mac_address=normalized_address,
                event_type=event_type,
                duration_seconds=duration_seconds,
            )

    def _enqueue(
        self, address: str, reading_type: str, reading: dict[str, Any]
    ) -> bool:
        if self._queue is None:
            LOGGER.error("Received BLE data before the persistence queue was ready.")
            return False
        try:
            self._queue.put_nowait((address, reading_type, reading))
        except asyncio.QueueFull:
            LOGGER.error("BLE reading queue is full; a reading from %s was dropped.", address)
            return False
        return True

    async def _persist_loop(self) -> None:
        assert self._queue is not None
        while True:
            address, reading_type, reading = await self._queue.get()
            try:
                result_id = await asyncio.to_thread(self._persist_measurement, reading)
                if reading_type == "scale_measurement":
                    self.mark_scale_measurement_persisted(
                        address, reading, result_id
                    )
            except (sqlite3.Error, OSError) as error:
                LOGGER.exception("Could not persist %s from %s.", reading_type, address)
                if reading_type == "scale_measurement":
                    self.mark_scale_measurement_persist_failed(
                        address, reading, str(error)
                    )
            finally:
                self._queue.task_done()
