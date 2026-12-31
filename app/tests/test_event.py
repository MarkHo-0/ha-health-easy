import threading
import unittest

from event import EventBus
from ha_status_listener import HomeAssistantStatusListener


class EventBusTests(unittest.TestCase):
    def test_emit_notifies_subscribers_and_unsubscribe_removes_them(self):
        bus = EventBus()
        received = []
        unsubscribe = bus.subscribe("connected", received.append)

        bus.emit("connected", mac_address="AA:BB:CC:DD:EE:FF")
        unsubscribe()
        bus.emit("connected", mac_address="AA:BB:CC:DD:EE:FF")

        self.assertEqual(
            received,
            [
                {
                    "type": "connected",
                    "mac_address": "AA:BB:CC:DD:EE:FF",
                }
            ],
        )

    def test_home_assistant_listener_forwards_connection_transitions(self):
        bus = EventBus()
        received = []
        connected = threading.Event()
        disconnected = threading.Event()

        def send_status(address, online):
            received.append((address, online))
            (connected if online else disconnected).set()

        listener = HomeAssistantStatusListener(send_status, bus, retry_seconds=0.01)
        listener.start()
        try:
            bus.emit("connected", mac_address="AA:BB:CC:DD:EE:FF")
            self.assertTrue(connected.wait(timeout=2))
            bus.emit("disconnected", mac_address="AA:BB:CC:DD:EE:FF")
            self.assertTrue(disconnected.wait(timeout=2))
        finally:
            listener.stop()

        self.assertEqual(
            received,
            [
                ("AA:BB:CC:DD:EE:FF", True),
                ("AA:BB:CC:DD:EE:FF", False),
            ],
        )

    def test_home_assistant_listener_retries_failed_status_updates(self):
        bus = EventBus()
        received = []
        updated = threading.Event()

        def send_status(address, online):
            received.append((address, online))
            if len(received) == 1:
                raise OSError("Home Assistant is unavailable")
            updated.set()

        listener = HomeAssistantStatusListener(send_status, bus, retry_seconds=0.01)
        listener.start()
        try:
            bus.emit("connected", mac_address="AA:BB:CC:DD:EE:FF")
            self.assertTrue(updated.wait(timeout=2))
        finally:
            listener.stop()

        self.assertEqual(
            received,
            [
                ("AA:BB:CC:DD:EE:FF", True),
                ("AA:BB:CC:DD:EE:FF", True),
            ],
        )


if __name__ == "__main__":
    unittest.main()
