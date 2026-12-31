import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, abort, jsonify, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from ble_service import BLEManager
from devices import DEVICE_MODULES, er307uwb, fg2415lb
from ha_status_listener import (
    HomeAssistantButtonListener,
    HomeAssistantStatusListener,
)
from ha_websocket import (
    HomeAssistantWebSocketClient,
    HomeAssistantWebSocketError,
)
import person as person_manager


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOGGER = logging.getLogger("health_easy")

DB_PATH = os.environ.get("DB_PATH", "/data/health_easy.sqlite3")
APP_VERSION = "0.2.4"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
DISCOVERY_DOMAIN = "health_easy"
LENGTH_UNITS = {"cm", "in", "ft"}
WEIGHT_UNITS = {"kg", "香港斤", "中國斤"}
WEIGHT_KG_PER_UNIT = {
    "kg": 1.0,
    "香港斤": 0.60478982,
    "中國斤": 0.5,
}
_HOME_ASSISTANT_INTEGRATION_STATE = {
    "state": "unchecked",
    "message": None,
    "checked_at": None,
}
_HOME_ASSISTANT_INTEGRATION_LOCK = threading.Lock()
VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
home_assistant_websocket = HomeAssistantWebSocketClient()
_HOME_ASSISTANT_REFERENCE_LOCK = threading.Lock()
_HOME_ASSISTANT_LANGUAGE: str | None = None
_HOME_ASSISTANT_PEOPLE: list[dict] | None = None

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_prefix=1)
for device_module in DEVICE_MODULES.values():
    app.register_blueprint(device_module.blueprint)


class SupervisorDiscoveryError(RuntimeError):
    pass


class HomeAssistantSyncError(RuntimeError):
    pass


def connect_database():
    path = Path(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():
    with closing(connect_database()) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for device_module in DEVICE_MODULES.values():
            connection.executescript(
                device_module.SCHEMA_PATH.read_text(encoding="utf-8")
            )


def registered_devices():
    with closing(connect_database()) as connection:
        rows = connection.execute(
            """
            SELECT mac_address, model, name, manufacturer, kind, added_at,
                   home_assistant_registered
            FROM devices
            ORDER BY added_at, mac_address
            """
        ).fetchall()
    return [
        {
            **dict(row),
            "home_assistant_registered": bool(row["home_assistant_registered"]),
        }
        for row in rows
    ]


def get_registered_device(address):
    with closing(connect_database()) as connection:
        row = connection.execute(
            """
            SELECT mac_address, model, name, manufacturer, kind, added_at,
                   home_assistant_registered
            FROM devices WHERE mac_address = ?
            """,
            (address,),
        ).fetchone()
    if row is None:
        return None
    return {
        **dict(row),
        "home_assistant_registered": bool(row["home_assistant_registered"]),
    }


def save_registered_device(device):
    with closing(connect_database()) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO devices (
                    mac_address, model, name, manufacturer, kind, added_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    device["mac_address"],
                    device["model"],
                    device["name"],
                    device["manufacturer"],
                    device["kind"],
                    device["added_at"],
                ),
            )


def rename_registered_device(address, name):
    with closing(connect_database()) as connection:
        with connection:
            cursor = connection.execute(
                "UPDATE devices SET name = ? WHERE mac_address = ?",
                (name, address.upper()),
            )
            return cursor.rowcount == 1


def mark_device_registered_in_home_assistant(address):
    with closing(connect_database()) as connection:
        with connection:
            connection.execute(
                """
                UPDATE devices SET home_assistant_registered = 1
                WHERE mac_address = ?
                """,
                (address,),
            )


def persist_scale_measurement(measurement) -> int:
    with closing(connect_database()) as connection:
        with connection:
            return fg2415lb.persist_measurement(connection, measurement)


def persist_ruler_batch(measurements) -> int:
    confirmed_at = datetime.now(timezone.utc).isoformat()
    with closing(connect_database()) as connection:
        with connection:
            return er307uwb.persist_batch(connection, measurements, confirmed_at)


def home_assistant_webhook_id():
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise HomeAssistantSyncError("Supervisor token is not available.")
    return hmac.new(
        token.encode("utf-8"),
        b"health_easy:device-registry:v1",
        hashlib.sha256,
    ).hexdigest()


def _set_home_assistant_integration_state(state, message=None):
    with _HOME_ASSISTANT_INTEGRATION_LOCK:
        _HOME_ASSISTANT_INTEGRATION_STATE.update(
            {
                "state": state,
                "message": message,
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        )


def home_assistant_integration_snapshot():
    with _HOME_ASSISTANT_INTEGRATION_LOCK:
        snapshot = dict(_HOME_ASSISTANT_INTEGRATION_STATE)
    snapshot["websocket_connected"] = home_assistant_websocket.connected
    return snapshot


def _version_tuple(version):
    if not isinstance(version, str):
        return (0, 0, 0)
    match = VERSION_PATTERN.fullmatch(version)
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


def publish_integration_discovery(webhook_id):
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise SupervisorDiscoveryError("Supervisor token is not available.")
    payload = {"service": DISCOVERY_DOMAIN, "config": {"webhook_id": webhook_id}}
    data = json.dumps(payload).encode("utf-8")
    supervisor_request = Request(
        "http://supervisor/discovery",
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(supervisor_request, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (
        HTTPError,
        URLError,
        TimeoutError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ) as error:
        raise SupervisorDiscoveryError("Supervisor discovery request failed.") from error

    if not isinstance(result, dict):
        raise SupervisorDiscoveryError(
            "Supervisor returned an invalid discovery response."
        )
    response_data = result.get("data")
    if (
        result.get("result") != "ok"
        or not isinstance(response_data, dict)
        or not isinstance(response_data.get("uuid"), str)
        or not response_data["uuid"]
    ):
        raise SupervisorDiscoveryError(
            "Supervisor rejected the device discovery message."
        )
    return response_data["uuid"]


def call_home_assistant_webhook(payload):
    webhook_id = home_assistant_webhook_id()
    try:
        response_body = home_assistant_websocket.call_webhook(
            webhook_id, payload
        )
    except HomeAssistantWebSocketError as error:
        _set_home_assistant_integration_state(
            "unavailable",
            "Home Assistant WebSocket is unavailable.",
        )
        raise HomeAssistantSyncError(
            f"Home Assistant WebSocket request failed: {error}"
        ) from error

    try:
        if not response_body:
            raise json.JSONDecodeError(
                "Empty webhook response",
                "",
                0,
            )
        result = json.loads(response_body)
    except json.JSONDecodeError as error:
        if not response_body:
            _set_home_assistant_integration_state(
                "update_required",
                (
                    "The Health Easy Integration returned no response. "
                    "Update the Integration and restart Home Assistant."
                ),
            )
            raise HomeAssistantSyncError(
                "Health Easy Integration is outdated or not loaded; update the "
                "Integration and restart Home Assistant."
            ) from error
        preview = repr(response_body[:160])
        _set_home_assistant_integration_state(
            "unavailable",
            "Home Assistant returned invalid JSON.",
        )
        raise HomeAssistantSyncError(
            f"Home Assistant webhook returned invalid JSON ({preview})."
        ) from error

    if not isinstance(result, dict) or result.get("result") != "ok":
        _set_home_assistant_integration_state(
            "unavailable",
            "Home Assistant integration returned an invalid acknowledgment.",
        )
        raise HomeAssistantSyncError(
            f"Health Easy integration returned an invalid acknowledgment: {result!r}."
        )
    integration_version = result.get("integration_version")
    if _version_tuple(integration_version) < _version_tuple(APP_VERSION):
        _set_home_assistant_integration_state(
            "update_required",
            (
                "Update the Health Easy Integration before updating the App. "
                f"Required: {APP_VERSION}; detected: "
                f"{integration_version or 'older version'}."
            ),
        )
    else:
        _set_home_assistant_integration_state("ready")
    return result


def home_assistant_language():
    global _HOME_ASSISTANT_LANGUAGE
    with _HOME_ASSISTANT_REFERENCE_LOCK:
        if _HOME_ASSISTANT_LANGUAGE is not None:
            return _HOME_ASSISTANT_LANGUAGE
    try:
        result = call_home_assistant_webhook({"action": "get_language"})
    except HomeAssistantSyncError as error:
        LOGGER.warning(
            "Could not retrieve Home Assistant language; using English: %s", error
        )
        return "en"

    language = result.get("language")
    if not isinstance(language, str) or not language:
        LOGGER.warning(
            "Home Assistant returned an invalid language; using English."
        )
        return "en"

    normalized = language.replace("_", "-").casefold()
    if (
        normalized == "zh-hant"
        or normalized.startswith("zh-hant-")
        or normalized in {"zh-tw", "zh-hk", "zh-mo"}
    ):
        normalized_language = "zh-Hant"
    elif normalized == "en" or normalized.startswith("en-"):
        normalized_language = "en"
    else:
        LOGGER.info(
            "Home Assistant language %s is not supported; using English.", language
        )
        normalized_language = "en"

    with _HOME_ASSISTANT_REFERENCE_LOCK:
        _HOME_ASSISTANT_LANGUAGE = normalized_language
    return normalized_language


@app.context_processor
def inject_home_assistant_language():
    with _HOME_ASSISTANT_REFERENCE_LOCK:
        cached_language = _HOME_ASSISTANT_LANGUAGE
    if cached_language is not None:
        language = cached_language
    elif home_assistant_websocket.connected:
        language = home_assistant_language()
    else:
        language = "en"
    return {
        "app_language": language,
        "ha_is_admin": home_assistant_is_admin(),
        "length_unit": configured_length_unit(),
        "weight_unit": configured_weight_unit(),
        "format_weight": format_weight,
    }


def home_assistant_is_admin():
    if os.environ.get("HA_INGRESS_ONLY") != "true":
        return False
    groups = request.headers.get("X-Remote-User-Groups", "")
    return "system-admin" in {group.strip() for group in groups.split(",")}


def configured_length_unit():
    unit = os.environ.get("LENGTH_UNIT", "cm")
    return unit if unit in LENGTH_UNITS else "cm"


def configured_weight_unit():
    unit = os.environ.get("WEIGHT_UNIT", "kg")
    return unit if unit in WEIGHT_UNITS else "kg"


def format_weight(weight_kg, unit=None):
    selected_unit = configured_weight_unit() if unit is None else unit
    if selected_unit not in WEIGHT_UNITS:
        selected_unit = "kg"
    value = weight_kg / WEIGHT_KG_PER_UNIT[selected_unit]
    return f"{value:.2f} {selected_unit}"


def require_home_assistant_admin():
    if not home_assistant_is_admin():
        abort(403)


def send_device_to_home_assistant(device):
    return call_home_assistant_webhook(
        {
            "mac_address": device["mac_address"],
            "model": device["model"],
            "name": device["name"],
            "manufacturer": device["manufacturer"],
            "kind": device["kind"],
        }
    )


def send_device_name_to_home_assistant(device):
    return call_home_assistant_webhook(
        {
            "action": "set_device_name",
            "mac_address": device["mac_address"],
            "name": device["name"],
        }
    )


def person_webhook_request(payload):
    global _HOME_ASSISTANT_PEOPLE
    if payload.get("action") == "list_people":
        with _HOME_ASSISTANT_REFERENCE_LOCK:
            if _HOME_ASSISTANT_PEOPLE is not None:
                return {"result": "ok", "people": _HOME_ASSISTANT_PEOPLE}
    try:
        result = call_home_assistant_webhook(payload)
    except HomeAssistantSyncError as error:
        raise person_manager.PersonDirectoryUnavailable(str(error)) from error
    if payload.get("action") == "list_people":
        people = result.get("people")
        if isinstance(people, list):
            with _HOME_ASSISTANT_REFERENCE_LOCK:
                _HOME_ASSISTANT_PEOPLE = people
    return result


person_manager.configure(app, connect_database, person_webhook_request)


def sync_device_to_home_assistant(device):
    result = send_device_to_home_assistant(device)
    mark_device_registered_in_home_assistant(device["mac_address"])
    ble_manager.mark_device_registered_in_home_assistant(device["mac_address"])
    return result


def sync_home_assistant_device_data_once():
    states = {
        device["address"]: device["status"]
        for device in ble_manager.status_snapshot()
    }
    for device in registered_devices():
        if not device["home_assistant_registered"]:
            continue
        address = device["mac_address"]
        try:
            sync_result = send_device_to_home_assistant(device)
            home_assistant_name = (
                sync_result.get("name") if isinstance(sync_result, dict) else None
            )
            if (
                isinstance(home_assistant_name, str)
                and 1 <= len(home_assistant_name.strip()) <= 80
                and home_assistant_name.strip() != device["name"]
            ):
                normalized_name = home_assistant_name.strip()
                if rename_registered_device(address, normalized_name):
                    ble_manager.rename_device(address, normalized_name)
            send_device_online_status(address, states.get(address) == "connected")
        except HomeAssistantSyncError as error:
            LOGGER.info(
                "Home Assistant is not ready to sync %s yet: %s",
                address,
                error,
            )


def sync_pending_home_assistant_devices_once():
    for device in registered_devices():
        if device["home_assistant_registered"]:
            continue
        try:
            sync_device_to_home_assistant(device)
        except HomeAssistantSyncError as error:
            LOGGER.info(
                "Home Assistant is not ready to register %s yet: %s",
                device["mac_address"],
                error,
            )


def home_assistant_sync_loop():
    integration_announced = False
    while True:
        if not integration_announced:
            try:
                webhook_id = home_assistant_webhook_id()
                publish_integration_discovery(webhook_id)
            except (HomeAssistantSyncError, SupervisorDiscoveryError) as error:
                LOGGER.warning(
                    "Could not announce Health Easy to Home Assistant: %s", error
                )
            else:
                integration_announced = True
        try:
            sync_pending_home_assistant_devices_once()
        except sqlite3.Error:
            LOGGER.exception("Could not read pending Home Assistant device syncs.")
        time.sleep(15)


ble_manager = BLEManager(persist_scale_measurement)


def send_device_online_status(address, online):
    home_assistant_websocket.enqueue_webhook(
        f"online:{address.upper()}",
        home_assistant_webhook_id(),
        {
            "action": "set_online",
            "mac_address": address,
            "online": online,
        },
    )


def send_device_button_event(address, event_type, duration_seconds):
    home_assistant_websocket.enqueue_webhook(
        f"button:{address.upper()}:{time.monotonic_ns()}",
        home_assistant_webhook_id(),
        {
            "action": "set_button_event",
            "mac_address": address,
            "event_type": event_type,
            "duration_seconds": duration_seconds,
        },
    )


ha_status_listener = HomeAssistantStatusListener(send_device_online_status)
ha_button_listener = HomeAssistantButtonListener(send_device_button_event)


def invalidate_home_assistant_references() -> None:
    global _HOME_ASSISTANT_LANGUAGE, _HOME_ASSISTANT_PEOPLE
    with _HOME_ASSISTANT_REFERENCE_LOCK:
        _HOME_ASSISTANT_LANGUAGE = None
        _HOME_ASSISTANT_PEOPLE = None


def handle_home_assistant_device_name(data: dict) -> None:
    address = data.get("mac_address")
    name = data.get("name")
    if (
        not isinstance(address, str)
        or not MAC_PATTERN.fullmatch(address)
        or not isinstance(name, str)
        or not (1 <= len(name.strip()) <= 80)
    ):
        LOGGER.warning("Ignored invalid Home Assistant device-name event.")
        return
    normalized_address = address.upper()
    normalized_name = name.strip()
    try:
        if rename_registered_device(normalized_address, normalized_name):
            ble_manager.rename_device(normalized_address, normalized_name)
    except sqlite3.Error:
        LOGGER.exception(
            "Could not save Home Assistant name for %s.",
            normalized_address,
        )


def handle_home_assistant_reference_update(_data: dict) -> None:
    invalidate_home_assistant_references()


def handle_home_assistant_websocket_status(connected: bool) -> None:
    if not connected:
        _set_home_assistant_integration_state(
            "unavailable",
            "Home Assistant WebSocket is unavailable.",
        )


def sync_home_assistant_after_connect() -> None:
    invalidate_home_assistant_references()
    home_assistant_language()
    try:
        sync_pending_home_assistant_devices_once()
        sync_home_assistant_device_data_once()
    except sqlite3.Error:
        LOGGER.exception("Could not sync Home Assistant data after reconnect.")


home_assistant_websocket.subscribe_event(
    "health_easy_device_name_updated",
    handle_home_assistant_device_name,
)
home_assistant_websocket.subscribe_event(
    "health_easy_reference_updated",
    handle_home_assistant_reference_update,
)
home_assistant_websocket.set_status_callback(
    handle_home_assistant_websocket_status
)
home_assistant_websocket.set_connected_callback(
    sync_home_assistant_after_connect
)


@app.before_request
def enforce_ingress_source():
    if (
        os.environ.get("HA_INGRESS_ONLY") == "true"
        and request.remote_addr != "172.30.32.2"
    ):
        abort(403)


@app.get("/")
def index():
    return render_template("index.html")


def get_registered_device_view(address):
    if not isinstance(address, str) or not MAC_PATTERN.fullmatch(address):
        abort(404)
    device = get_registered_device(address.upper())
    if device is None:
        abort(404)
    module = DEVICE_MODULES.get(device["model"])
    if module is None:
        abort(404)
    return device, module


@app.get("/devices/<address>/measure")
def device_measurement_page(address):
    device, module = get_registered_device_view(address)
    ble_manager.notify_frontend_active()
    if device["kind"] == "scale":
        ble_manager.start_scale_measurement(device["mac_address"])
    return render_template(
        module.MEASURE_TEMPLATE,
        device_view={
            **device,
            "static_endpoint": f"{module.blueprint.name}.static",
        },
    )


@app.get("/devices/<address>/result/<int:result_id>")
def device_result_page(address, result_id):
    device, module = get_registered_device_view(address)
    with closing(connect_database()) as connection:
        if device["kind"] == "scale":
            result = fg2415lb.measurement_by_id(
                connection, result_id, device["mac_address"]
            )
            binding = (
                person_manager.get_binding(
                    connection, "scale", str(result["user_id"])
                )
                if (
                    result is not None
                    and result["user_id"] is not None
                    and result["user_id"] > 0
                )
                else None
            )
        elif device["kind"] == "ruler":
            result = er307uwb.batch_by_id(
                connection, result_id, device["mac_address"]
            )
            binding = None
        else:
            abort(404)
    if result is None:
        abort(404)
    return render_template(
        module.RESULT_TEMPLATE,
        device_view={
            **device,
            "static_endpoint": f"{module.blueprint.name}.static",
        },
        result=result,
        binding=binding,
    )


@app.get("/health")
def health():
    try:
        with closing(connect_database()) as connection:
            connection.execute("SELECT 1").fetchone()
    except sqlite3.Error:
        LOGGER.exception("SQLite health check failed.")
        return jsonify(status="error", database="unavailable"), 503
    return jsonify(status="ok", database="sqlite")


@app.get("/api/status")
def api_status():
    ble_manager.notify_frontend_active()
    return jsonify(
        status="ok",
        database="sqlite",
        database_path=Path(DB_PATH).name,
        app_version=APP_VERSION,
        integration=home_assistant_integration_snapshot(),
        devices=registered_device_status_snapshot(),
        discovery=(
            ble_manager.discovery_snapshot()
            if home_assistant_is_admin()
            else {"active": False, "remaining_seconds": 0, "candidates": []}
        ),
    )


def registered_device_status_snapshot():
    runtime_states = {
        state["address"]: state
        for state in ble_manager.status_snapshot()
    }
    try:
        registered = registered_devices()
    except sqlite3.OperationalError as error:
        if "no such table: devices" not in str(error):
            raise
        LOGGER.warning(
            "Device table is not initialized; showing BLE runtime state."
        )
        return list(runtime_states.values())
    devices = []
    for device in registered:
        state = runtime_states.get(device["mac_address"], {})
        devices.append(
            {
                **device,
                "address": device["mac_address"],
                "status": state.get("status", "stopped"),
                "last_seen": state.get("last_seen"),
                "rssi": state.get("rssi"),
                "error": state.get("error"),
            }
        )
    return devices


@app.put("/api/devices/<address>/name")
def api_rename_device(address):
    device, _module = get_registered_device_view(address)
    payload = request.get_json(silent=True)
    name = payload.get("name") if isinstance(payload, dict) else None
    if (
        not isinstance(name, str)
        or not (1 <= len(name.strip()) <= 80)
    ):
        return jsonify(error="invalid_device_name"), 400
    normalized_name = name.strip()
    if not rename_registered_device(device["mac_address"], normalized_name):
        abort(404)
    ble_manager.rename_device(device["mac_address"], normalized_name)
    updated_device = get_registered_device(device["mac_address"])
    if updated_device is not None and os.environ.get("SUPERVISOR_TOKEN"):
        try:
            send_device_name_to_home_assistant(updated_device)
        except HomeAssistantSyncError as error:
            LOGGER.warning(
                "Device %s was renamed locally but Home Assistant sync failed: %s",
                device["mac_address"],
                error,
            )
    return jsonify(device=updated_device)


@app.get("/api/readings")
def api_readings():
    with closing(connect_database()) as connection:
        scale_measurement = fg2415lb.latest_measurement(connection)
        ruler_batch = er307uwb.latest_batch(connection)

    return jsonify(
        scale_measurement=scale_measurement,
        ruler_batch=ruler_batch,
        ruler_pending=ble_manager.pending_ruler_snapshot(),
    )


@app.get("/api/devices/<address>/measurement")
def api_device_measurement(address):
    ble_manager.notify_frontend_active()
    device, _module = get_registered_device_view(address)
    if device["kind"] == "scale":
        return jsonify(
            kind="scale",
            measurement=ble_manager.scale_measurement_snapshot(
                device["mac_address"]
            ),
        )
    if device["kind"] == "ruler":
        return jsonify(
            kind="ruler",
            pending=ble_manager.pending_ruler_snapshot(device["mac_address"]),
            live=ble_manager.ruler_live_snapshot(device["mac_address"]),
        )
    abort(404)


@app.post("/api/devices/<address>/confirm")
def api_confirm_device_measurement(address):
    device, _module = get_registered_device_view(address)
    if device["kind"] == "scale":
        measurement = ble_manager.scale_measurement_snapshot(
            device["mac_address"]
        )
        if measurement is None:
            return jsonify(error="scale_measurement_not_complete"), 409
        result_id = measurement["result_id"]
        if result_id is None:
            try:
                result_id = ble_manager.persist_scale_weight_only(
                    device["mac_address"]
                )
            except (sqlite3.Error, OSError):
                LOGGER.exception("Could not save a weight-only scale measurement.")
                return jsonify(error="scale_measurement_save_failed"), 500
        if result_id is None:
            return jsonify(error="scale_measurement_not_complete"), 409
    elif device["kind"] == "ruler":
        pending = ble_manager.pending_ruler_snapshot(device["mac_address"])
        if not pending:
            return jsonify(error="no_pending_measurements"), 409
        result_id = persist_ruler_batch(pending)
        ble_manager.remove_ruler_readings([item["id"] for item in pending])
    else:
        abort(404)

    return jsonify(
        result_url=url_for(
            "device_result_page",
            address=device["mac_address"],
            result_id=result_id,
        )
    ), 200


@app.post("/api/discovery/start")
def start_device_discovery():
    require_home_assistant_admin()
    ble_manager.start_discovery()
    return jsonify(ble_manager.discovery_snapshot()), 202


@app.post("/api/discovery/stop")
def stop_device_discovery():
    require_home_assistant_admin()
    ble_manager.stop_discovery()
    return jsonify(ble_manager.discovery_snapshot())


@app.post("/api/discovery/dismiss")
def dismiss_discovery_candidate():
    require_home_assistant_admin()
    payload = request.get_json(silent=True)
    address = payload.get("address") if isinstance(payload, dict) else None
    if not isinstance(address, str) or not MAC_PATTERN.fullmatch(address):
        return jsonify(error="invalid_mac_address"), 400
    if not ble_manager.dismiss_candidate(address):
        return jsonify(error="candidate_not_found"), 404
    return jsonify(status="dismissed")


@app.post("/api/discovery/confirm")
def confirm_discovery_candidate():
    require_home_assistant_admin()
    payload = request.get_json(silent=True)
    address = payload.get("address") if isinstance(payload, dict) else None
    if not isinstance(address, str) or not MAC_PATTERN.fullmatch(address):
        return jsonify(error="invalid_mac_address"), 400
    address = address.upper()
    candidate = ble_manager.candidate_snapshot(address)
    if candidate is None:
        return jsonify(error="candidate_not_found"), 404
    if get_registered_device(address) is not None:
        return jsonify(error="device_already_registered"), 409

    device = {
        **candidate,
        "mac_address": address,
        "added_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        save_registered_device(device)
    except sqlite3.IntegrityError:
        return jsonify(error="device_already_registered"), 409

    ble_manager.register_device(device)
    try:
        sync_device_to_home_assistant(device)
    except HomeAssistantSyncError as error:
        LOGGER.info(
            "Device %s is saved in the App and will sync to Home Assistant when the integration is ready: %s",
            address,
            error,
        )
        home_assistant_registered = False
    else:
        home_assistant_registered = True
    return jsonify(
        device=device,
        home_assistant_registered=home_assistant_registered,
    ), 201


@app.post("/api/ruler/confirm")
def confirm_ruler_measurements():
    pending = ble_manager.pending_ruler_snapshot()
    if not pending:
        return jsonify(error="no_pending_measurements"), 409

    batch_id = persist_ruler_batch(pending)
    ble_manager.remove_ruler_readings([item["id"] for item in pending])
    return jsonify(batch_id=batch_id, saved_count=len(pending)), 201


if __name__ == "__main__":
    initialize_database()
    ble_manager.load_registered_devices(registered_devices())
    if os.environ.get("SUPERVISOR_TOKEN"):
        home_assistant_websocket.set_expected_webhook_id(
            home_assistant_webhook_id()
        )
        home_assistant_websocket.start()
        ha_status_listener.start()
        ha_button_listener.start()
    ble_manager.start()
    if os.environ.get("SUPERVISOR_TOKEN"):
        threading.Thread(
            target=home_assistant_sync_loop,
            name="home-assistant-device-sync",
            daemon=True,
        ).start()
    from waitress import serve

    LOGGER.info("Starting Health Easy on port 8099 with SQLite at %s.", DB_PATH)
    serve(app, host="0.0.0.0", port=8099)
