from __future__ import annotations

import logging
import re
import threading
from typing import Callable

from event import EventBus, event_bus


LOGGER = logging.getLogger("health_easy.ha_status")
MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
SendStatus = Callable[[str, bool], None]
SendButtonEvent = Callable[[str, str, float], None]


class HomeAssistantStatusListener:
    def __init__(
        self,
        send_status: SendStatus,
        bus: EventBus = event_bus,
        retry_seconds: float = 15,
    ) -> None:
        self._send_status = send_status
        self._bus = bus
        self._retry_seconds = retry_seconds
        self._condition = threading.Condition()
        self._pending: dict[str, bool] = {}
        self._running = False
        self._thread: threading.Thread | None = None
        self._unsubscribers: list[Callable[[], None]] = []

    def start(self) -> None:
        with self._condition:
            if self._running:
                return
            self._running = True
            self._unsubscribers = [
                self._bus.subscribe("connected", self._on_connected),
                self._bus.subscribe("disconnected", self._on_disconnected),
            ]
            self._thread = threading.Thread(
                target=self._run,
                name="home-assistant-device-status",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._condition:
            if not self._running:
                return
            self._running = False
            self._condition.notify_all()
            unsubscribers, self._unsubscribers = self._unsubscribers, []
        for unsubscribe in unsubscribers:
            unsubscribe()

    def _on_connected(self, event: dict) -> None:
        self._queue_status(event, True)

    def _on_disconnected(self, event: dict) -> None:
        self._queue_status(event, False)

    def _queue_status(self, event: dict, online: bool) -> None:
        address = event.get("mac_address")
        if not isinstance(address, str) or not MAC_PATTERN.fullmatch(address):
            LOGGER.warning("Ignored connection event with an invalid MAC address.")
            return
        with self._condition:
            if not self._running:
                return
            self._pending[address.upper()] = online
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._running and not self._pending:
                    self._condition.wait()
                if not self._running:
                    return
                address, online = self._pending.popitem()

            try:
                self._send_status(address, online)
            except Exception as error:
                LOGGER.warning(
                    "Could not update Home Assistant connection status for %s: %s",
                    address,
                    error,
                )
                with self._condition:
                    self._pending.setdefault(address, online)
                    if self._running:
                        self._condition.wait(timeout=self._retry_seconds)


class HomeAssistantButtonListener:
    def __init__(
        self,
        send_button_event: SendButtonEvent,
        bus: EventBus = event_bus,
        retry_seconds: float = 15,
    ) -> None:
        self._send_button_event = send_button_event
        self._bus = bus
        self._retry_seconds = retry_seconds
        self._condition = threading.Condition()
        self._pending: list[tuple[str, str, float]] = []
        self._running = False
        self._thread: threading.Thread | None = None
        self._unsubscribe: Callable[[], None] | None = None

    def start(self) -> None:
        with self._condition:
            if self._running:
                return
            self._running = True
            self._unsubscribe = self._bus.subscribe(
                "confirm_button", self._on_confirm_button
            )
            self._thread = threading.Thread(
                target=self._run,
                name="home-assistant-confirm-button",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._condition:
            if not self._running:
                return
            self._running = False
            self._condition.notify_all()
            unsubscribe, self._unsubscribe = self._unsubscribe, None
        if unsubscribe is not None:
            unsubscribe()

    def _on_confirm_button(self, event: dict) -> None:
        address = event.get("mac_address")
        event_type = event.get("event_type")
        duration = event.get("duration_seconds")
        if (
            not isinstance(address, str)
            or not MAC_PATTERN.fullmatch(address)
            or event_type not in {"pressed", "long_pressed"}
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or duration < 0
        ):
            LOGGER.warning("Ignored invalid confirm-button event.")
            return
        with self._condition:
            if not self._running:
                return
            self._pending.append((address.upper(), event_type, float(duration)))
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._running and not self._pending:
                    self._condition.wait()
                if not self._running:
                    return
                address, event_type, duration = self._pending.pop(0)

            try:
                self._send_button_event(address, event_type, duration)
                LOGGER.info(
                    "Queued Home Assistant confirm button %s for %s (duration=%.2fs).",
                    event_type,
                    address,
                    duration,
                )
            except Exception as error:
                LOGGER.warning(
                    "Could not update Home Assistant confirm button %s for %s: %s",
                    event_type,
                    address,
                    error,
                )
                with self._condition:
                    self._pending.insert(0, (address, event_type, duration))
                    if self._running:
                        self._condition.wait(timeout=self._retry_seconds)
