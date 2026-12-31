from __future__ import annotations

import json
import logging
import os
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

import websocket


LOGGER = logging.getLogger("health_easy.ha_websocket")
StatusCallback = Callable[[bool], None]
EventCallback = Callable[[dict[str, Any]], None]


class HomeAssistantWebSocketError(RuntimeError):
    pass


@dataclass
class _PendingRequest:
    command: dict[str, Any]
    done: threading.Event = field(default_factory=threading.Event)
    key: str | None = None
    version: int = 0
    result: Any = None
    error: HomeAssistantWebSocketError | None = None
    cancelled: bool = False


class HomeAssistantWebSocketClient:
    def __init__(
        self,
        reconnect_seconds: float = 5.0,
        command_timeout: float = 20.0,
    ) -> None:
        self._reconnect_seconds = reconnect_seconds
        self._command_timeout = command_timeout
        self._condition = threading.Condition()
        self._requests: deque[_PendingRequest] = deque()
        self._coalesced: dict[str, _PendingRequest] = {}
        self._event_callbacks: dict[str, list[EventCallback]] = {}
        self._status_callback: StatusCallback | None = None
        self._connected_callback: Callable[[], None] | None = None
        self._socket: websocket.WebSocket | None = None
        self._request_id = 0
        self._expected_webhook_id: str | None = None
        self._active_webhook_id: str | None = None
        self._running = False
        self._connected = False
        self._thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        with self._condition:
            return self._connected

    def set_expected_webhook_id(self, webhook_id: str) -> None:
        with self._condition:
            self._expected_webhook_id = webhook_id
            if self._active_webhook_id is None:
                self._active_webhook_id = webhook_id

    def set_status_callback(self, callback: StatusCallback) -> None:
        with self._condition:
            self._status_callback = callback

    def set_connected_callback(self, callback: Callable[[], None]) -> None:
        with self._condition:
            self._connected_callback = callback

    def subscribe_event(self, event_type: str, callback: EventCallback) -> None:
        with self._condition:
            self._event_callbacks.setdefault(event_type, []).append(callback)

    def start(self) -> None:
        with self._condition:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(
                target=self._run,
                name="home-assistant-websocket",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._condition:
            if not self._running:
                return
            self._running = False
            self._condition.notify_all()
        self._close_socket()

    def call_webhook(self, webhook_id: str, payload: dict[str, Any]) -> str:
        self.set_expected_webhook_id(webhook_id)
        request = _PendingRequest(
            command=self._webhook_command(webhook_id, payload)
        )
        self.start()
        with self._condition:
            self._requests.append(request)
            self._condition.notify()
        if not request.done.wait(timeout=self._command_timeout):
            with self._condition:
                request.cancelled = True
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket command timed out."
            )
        if request.error is not None:
            raise request.error
        if request.result is None:
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket command returned no response."
            )
        if not isinstance(request.result, str):
            raise HomeAssistantWebSocketError(
                "Home Assistant webhook command returned no text."
            )
        return request.result

    def enqueue_webhook(
        self,
        key: str,
        webhook_id: str,
        payload: dict[str, Any],
    ) -> None:
        self.set_expected_webhook_id(webhook_id)
        self.start()
        with self._condition:
            existing = self._coalesced.get(key)
            if existing is not None and not existing.cancelled:
                existing.command = self._webhook_command(webhook_id, payload)
                existing.version += 1
                self._condition.notify()
                return
            request = _PendingRequest(
                command=self._webhook_command(webhook_id, payload),
                key=key,
            )
            self._coalesced[key] = request
            self._requests.append(request)
            self._condition.notify()

    @staticmethod
    def _webhook_command(
        webhook_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "type": "webhook/handle",
            "webhook_id": webhook_id,
            "method": "POST",
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(payload, separators=(",", ":")),
        }

    def _run(self) -> None:
        while True:
            with self._condition:
                if not self._running:
                    return
            try:
                socket = self._connect()
                self._subscribe_events(socket)
                self._verify_expected_webhook(socket)
                self._set_connected(True)
                self._notify_connected()
                self._drive(socket)
            except (
                OSError,
                TimeoutError,
                websocket.WebSocketException,
                HomeAssistantWebSocketError,
            ) as error:
                LOGGER.warning(
                    "Home Assistant WebSocket unavailable: %s", error
                )
                self._close_socket()
                self._set_connected(False)
                self._fail_pending_calls(
                    error
                    if isinstance(error, HomeAssistantWebSocketError)
                    else HomeAssistantWebSocketError(
                        "Home Assistant WebSocket connection failed."
                    )
                )
                with self._condition:
                    if not self._running:
                        return
                    self._condition.wait(timeout=self._reconnect_seconds)

    def _connect(self) -> websocket.WebSocket:
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            raise HomeAssistantWebSocketError(
                "Supervisor token is not available."
            )
        socket = websocket.create_connection(
            "ws://supervisor/core/websocket",
            timeout=10,
            http_no_proxy=["supervisor"],
        )
        self._socket = socket
        message = self._receive_json(socket)
        if message.get("type") != "auth_required":
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket did not request authentication."
            )
        socket.send(json.dumps({"type": "auth", "access_token": token}))
        message = self._receive_json(socket)
        if message.get("type") != "auth_ok":
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket authentication failed."
            )
        return socket

    def _subscribe_events(self, socket: websocket.WebSocket) -> None:
        with self._condition:
            event_types = tuple(self._event_callbacks)
        for event_type in event_types:
            request = _PendingRequest(
                command={
                    "type": "subscribe_events",
                    "event_type": event_type,
                }
            )
            self._send_and_wait(socket, request)

    def _verify_expected_webhook(self, socket: websocket.WebSocket) -> None:
        with self._condition:
            expected_id = self._expected_webhook_id
        if expected_id is None:
            return
        request = _PendingRequest(command={"type": "webhook/list"})
        webhooks = self._send_and_wait(socket, request)
        if not isinstance(webhooks, list):
            raise HomeAssistantWebSocketError(
                "Home Assistant returned an invalid webhook list."
            )
        health_easy_webhooks = [
            webhook["webhook_id"]
            for webhook in webhooks
            if (
                isinstance(webhook, dict)
                and webhook.get("domain") == "health_easy"
                and isinstance(webhook.get("webhook_id"), str)
                and webhook["webhook_id"]
            )
        ]
        if expected_id in health_easy_webhooks:
            active_id = expected_id
        elif health_easy_webhooks:
            active_id = health_easy_webhooks[0]
            LOGGER.info(
                "Using active Health Easy webhook registered in Home Assistant "
                "after Supervisor token change."
            )
        else:
            raise HomeAssistantWebSocketError(
                "Health Easy webhook is not registered in Home Assistant."
            )
        with self._condition:
            self._active_webhook_id = active_id

    def _fail_pending_calls(
        self, error: HomeAssistantWebSocketError
    ) -> None:
        with self._condition:
            remaining: deque[_PendingRequest] = deque()
            for pending in self._requests:
                if pending.key is not None:
                    remaining.append(pending)
                elif not pending.cancelled:
                    pending.error = error
                    pending.done.set()
            self._requests = remaining

    def _notify_connected(self) -> None:
        with self._condition:
            callback = self._connected_callback
        if callback is not None:
            threading.Thread(
                target=callback,
                name="home-assistant-websocket-connected",
                daemon=True,
            ).start()

    def _drive(self, socket: websocket.WebSocket) -> None:
        while True:
            with self._condition:
                if not self._running:
                    return
                request = self._requests.popleft() if self._requests else None
            if request is None:
                socket.settimeout(1)
                try:
                    message = self._receive_json(socket)
                except websocket.WebSocketTimeoutException:
                    continue
                self._handle_incoming(message)
                continue
            if request.cancelled:
                continue
            try:
                self._send_and_wait(socket, request)
            except HomeAssistantWebSocketError as error:
                if request.key:
                    LOGGER.warning(
                        "Could not deliver queued Home Assistant command: %s",
                        error,
                    )
                    with self._condition:
                        self._requests.appendleft(request)
                    raise
                request.error = error
                request.done.set()
            except (
                OSError,
                TimeoutError,
                websocket.WebSocketException,
            ):
                with self._condition:
                    if request.key:
                        self._requests.appendleft(request)
                    elif not request.cancelled:
                        self._requests.appendleft(request)
                raise

    def _send_and_wait(
        self,
        socket: websocket.WebSocket,
        request: _PendingRequest,
    ) -> Any:
        with self._condition:
            self._request_id += 1
            request_id = self._request_id
            command = {**request.command, "id": request_id}
            if (
                command.get("type") == "webhook/handle"
                and self._active_webhook_id is not None
            ):
                command["webhook_id"] = self._active_webhook_id
            sent_version = request.version
        socket.settimeout(self._command_timeout)
        socket.send(json.dumps(command, separators=(",", ":")))
        result = self._wait_for_response(
            socket,
            request_id,
            webhook=command["type"] == "webhook/handle",
        )
        if request.key is not None:
            with self._condition:
                if request.version != sent_version:
                    self._requests.appendleft(request)
                    self._condition.notify()
                    return None
                if self._coalesced.get(request.key) is request:
                    self._coalesced.pop(request.key, None)
        request.result = result
        request.done.set()
        return result

    def _wait_for_response(
        self,
        socket: websocket.WebSocket,
        request_id: int,
        *,
        webhook: bool,
    ) -> Any:
        while True:
            message = self._receive_json(socket)
            if message.get("id") != request_id:
                self._handle_incoming(message)
                continue
            if not message.get("success"):
                error = message.get("error")
                raise HomeAssistantWebSocketError(
                    f"Home Assistant WebSocket command failed: {error!r}."
                )
            result = message.get("result")
            if not webhook:
                return result
            if not isinstance(result, dict):
                raise HomeAssistantWebSocketError(
                    "Home Assistant WebSocket command returned an invalid result."
                )
            status = result.get("status")
            body = result.get("body")
            if (
                isinstance(status, int)
                and not 200 <= status < 300
            ) or not isinstance(body, str):
                raise HomeAssistantWebSocketError(
                    f"Home Assistant webhook command returned HTTP {status}."
                )
            try:
                acknowledgement = json.loads(body)
                if (
                    isinstance(acknowledgement, dict)
                    and acknowledgement.get("result") == "ok"
                    and isinstance(acknowledgement.get("data"), dict)
                    and acknowledgement["data"].get("result") == "ok"
                ):
                    acknowledgement = acknowledgement["data"]
            except json.JSONDecodeError as error:
                raise HomeAssistantWebSocketError(
                    "Home Assistant webhook command returned invalid JSON."
                ) from error
            if (
                not isinstance(acknowledgement, dict)
                or acknowledgement.get("result") != "ok"
            ):
                raise HomeAssistantWebSocketError(
                    "Home Assistant webhook command was not acknowledged."
                )
            return body

    def _handle_incoming(self, message: dict[str, Any]) -> None:
        if message.get("type") != "event":
            LOGGER.debug("Ignored Home Assistant WebSocket message %r.", message)
            return
        event = message.get("event")
        if not isinstance(event, dict):
            return
        event_type = event.get("event_type")
        if not isinstance(event_type, str):
            return
        with self._condition:
            callbacks = tuple(self._event_callbacks.get(event_type, ()))
        for callback in callbacks:
            try:
                callback(event.get("data") or {})
            except Exception:
                LOGGER.exception(
                    "Home Assistant event callback failed for %s.",
                    event_type,
                )

    @staticmethod
    def _receive_json(socket: websocket.WebSocket) -> dict[str, Any]:
        raw_message = socket.recv()
        if not isinstance(raw_message, str):
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket returned a non-text response."
            )
        try:
            message = json.loads(raw_message)
        except json.JSONDecodeError as error:
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket returned invalid JSON."
            ) from error
        if not isinstance(message, dict):
            raise HomeAssistantWebSocketError(
                "Home Assistant WebSocket returned an invalid message."
            )
        return message

    def _set_connected(self, connected: bool) -> None:
        with self._condition:
            changed = connected != self._connected
            self._connected = connected
            callback = self._status_callback if changed else None
            self._condition.notify_all()
        if callback is not None:
            try:
                callback(connected)
            except Exception:
                LOGGER.exception(
                    "Home Assistant WebSocket status callback failed."
                )

    def _close_socket(self) -> None:
        with self._condition:
            socket, self._socket = self._socket, None
        if socket is not None:
            socket.close()
