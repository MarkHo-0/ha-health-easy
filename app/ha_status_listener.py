from __future__ import annotations

import logging
import re
import threading
from typing import Callable

from event import EventBus, event_bus


LOGGER = logging.getLogger("health_easy.ha_status")
MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
SendStatus = Callable[[str, bool], None]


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
