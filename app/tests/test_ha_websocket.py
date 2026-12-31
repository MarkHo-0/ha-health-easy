import json
import os
import unittest
from unittest.mock import patch

import websocket

from ha_websocket import (
    HomeAssistantWebSocketClient,
    HomeAssistantWebSocketError,
)


class HomeAssistantWebSocketTests(unittest.TestCase):
    def test_webhook_call_authenticates_and_uses_websocket_command(self):
        class FakeSocket:
            def __init__(self):
                self.sent = []
                self.responses = [
                    json.dumps({"type": "auth_required"}),
                    json.dumps({"type": "auth_ok"}),
                    json.dumps(
                        {
                            "id": 1,
                            "type": "result",
                            "success": True,
                            "result": [
                                {
                                    "webhook_id": "a" * 64,
                                    "domain": "health_easy",
                                }
                            ],
                        }
                    ),
                    json.dumps(
                        {
                            "id": 2,
                            "type": "result",
                            "success": True,
                            "result": {
                                "body": '{"result":"ok"}',
                                "status": 200,
                            },
                        }
                    ),
                ]

            def send(self, message):
                self.sent.append(json.loads(message))

            def settimeout(self, _timeout):
                return None

            def recv(self):
                if not self.responses:
                    raise websocket.WebSocketTimeoutException()
                return self.responses.pop(0)

            def close(self):
                return None

        socket = FakeSocket()
        client = HomeAssistantWebSocketClient()
        with (
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch(
                "ha_websocket.websocket.create_connection",
                return_value=socket,
            ) as create_connection,
        ):
            result = client.call_webhook(
                "a" * 64, {"action": "set_online", "online": True}
            )
            client.stop()

        self.assertEqual(result, '{"result":"ok"}')
        self.assertEqual(
            create_connection.call_args.args[0],
            "ws://supervisor/core/websocket",
        )
        self.assertEqual(socket.sent[0]["type"], "auth")
        self.assertEqual(socket.sent[0]["access_token"], "test-token")
        self.assertEqual(socket.sent[1]["type"], "webhook/list")
        command = socket.sent[2]
        self.assertEqual(command["type"], "webhook/handle")
        self.assertEqual(command["webhook_id"], "a" * 64)
        self.assertEqual(
            json.loads(command["body"]),
            {"action": "set_online", "online": True},
        )

    def test_queued_status_updates_keep_only_latest_value(self):
        client = HomeAssistantWebSocketClient()
        with patch.object(client, "start"):
            client.enqueue_webhook(
                "online:AA:BB:CC:DD:EE:FF",
                "a" * 64,
                {"action": "set_online", "online": True},
            )
            client.enqueue_webhook(
                "online:AA:BB:CC:DD:EE:FF",
                "a" * 64,
                {"action": "set_online", "online": False},
            )

        self.assertEqual(len(client._requests), 1)
        self.assertEqual(
            json.loads(client._requests[0].command["body"])["online"],
            False,
        )

    def test_incoming_event_invokes_registered_callback(self):
        received = []
        client = HomeAssistantWebSocketClient()
        client.subscribe_event("health_easy_device_name_updated", received.append)

        client._handle_incoming(
            {
                "type": "event",
                "event": {
                    "event_type": "health_easy_device_name_updated",
                    "data": {
                        "mac_address": "AA:BB:CC:DD:EE:FF",
                        "name": "Kitchen ruler",
                    },
                },
            }
        )

        self.assertEqual(received[0]["name"], "Kitchen ruler")

    def test_webhook_result_requires_handler_acknowledgment(self):
        client = HomeAssistantWebSocketClient()

        class FakeSocket:
            @staticmethod
            def recv():
                return json.dumps(
                    {
                        "id": 4,
                        "type": "result",
                        "success": True,
                        "result": {
                            "status": 200,
                            "body": '{"result":"error"}',
                        },
                    }
                )

        with self.assertRaisesRegex(
            HomeAssistantWebSocketError,
            "not acknowledged",
        ):
            client._wait_for_response(
                FakeSocket(),
                4,
                webhook=True,
            )

    def test_expected_webhook_must_be_registered(self):
        client = HomeAssistantWebSocketClient()
        client.set_expected_webhook_id("a" * 64)

        class FakeSocket:
            @staticmethod
            def recv():
                return json.dumps(
                    {
                        "id": 1,
                        "type": "result",
                        "success": True,
                        "result": [],
                    }
                )

            @staticmethod
            def send(_message):
                return None

            @staticmethod
            def settimeout(_timeout):
                return None

        with self.assertRaisesRegex(
            HomeAssistantWebSocketError,
            "not registered",
        ):
            client._verify_expected_webhook(FakeSocket())


if __name__ == "__main__":
    unittest.main()
