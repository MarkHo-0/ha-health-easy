# Health Easy Developer Guide

## Local development

Requires Docker Compose:

```sh
docker compose up --build
```

Open `http://localhost:8099`. Local Compose stores SQLite in the `app_data` volume and disables BLE scanning. Real hardware behavior needs validation on a Home Assistant host with BlueZ and Bluetooth hardware.

Stop the service:

```sh
docker compose down
```

To delete local SQLite data as well:

```sh
docker compose down --volumes
```

Run unit tests from the repository root.

PowerShell:

```powershell
$env:PYTHONPATH = "app"
python -m unittest discover -s app/tests -v
```

Linux/macOS:

```sh
PYTHONPATH=app python -m unittest discover -s app/tests -v
```

## Architecture

- `app/ble_service.py`: BLE scanning, registered-device connections, GATT notifications, and measurement buffering.
- `app/event.py`, `app/ha_status_listener.py`, and `app/ha_websocket.py`: thread-safe event handling and authenticated Home Assistant WebSocket updates.
- `app/devices/fg2415lb/` and `app/devices/er307uwb/`: model-specific BLE parsing, SQL schemas, persistence, pages, and assets.
- `app/main.py`, `app/person.py`, `app/templates/`, and `app/static/`: Flask API, shared Person binding, and frontend.
- `app/schema.sql`: shared registered-device and Person-binding schemas.
- `app/config.yaml`: Home Assistant App metadata and runtime configuration.
- `custom_components/health_easy/`: HACS integration, webhook, device registry, and `Online` binary sensors.

The App talks to Home Assistant Core over an authenticated persistent WebSocket at `ws://supervisor/core/websocket` using `SUPERVISOR_TOKEN` (requiring `homeassistant_api: true` in `app/config.yaml`), invoking the integration's webhook through `webhook/handle` and subscribing to integration events. SQLite lives at `/data/health_easy.sqlite3`; no external database is required. Each device model has its own measurement table; physical devices do not get separate tables. Measurement pages poll connection status every two seconds.

## Pitfalls and lessons learned

### Home Assistant communication and entities

- **Empty HTTP 200 on webhooks:** Core returns HTTP 200 with an empty body for unknown webhook IDs, `local_only` rejections, and handler exceptions alike. Validate registered webhooks via `webhook/list` and require a JSON `{"result": "ok"}` acknowledgment.
- **Supervisor WebSocket vs. direct HTTP:** Direct `http://homeassistant:8123` calls fail `local_only` checks when not sent over the Supervisor Unix socket, and HTTP proxies can hit redirects. Use `ws://supervisor/core/websocket` with `webhook/handle`, and keep `local_only=False` with a secret HMAC-derived webhook ID.
- **`SUPERVISOR_TOKEN` rotates on restart:** An App restart changes the token and derived `webhook_id`. On connect, adopt the active `domain == "health_easy"` webhook from `webhook/list` and reload the config entry (`reload_on_update=True`) when discovery updates `webhook_id`.
- **Always decorate HA listeners with `@callback`:** Functions passed to `async_dispatcher_connect()` or `hass.bus.async_listen()` without `@callback` run in executor threads, where `async_write_ha_state()` and `async_add_entities()` fail silently inside `catch_log_exception`.
- **Platform setup order and HA 2026+ APIs:** Register webhooks only after `async_forward_entry_setups()` completes so initial `SIGNAL_DEVICE_ADDED` signals are not dropped, and use `AddConfigEntryEntitiesCallback` with `homeassistant.helpers.device_registry.DeviceInfo`.

### App runtime and UI

- **Never block page loads on Home Assistant:** Calling `call_home_assistant_webhook()` synchronously during `GET /` can stall the homepage while the WebSocket is disconnected. Serve cached or fallback language immediately and refresh in the background on connect.
- **Database as source of truth:** `/api/status` should list devices from SQLite merged with live BLE state, not BLE runtime memory alone, so paired devices remain visible immediately after restarts.
- **Coalesce status, queue button events:** Coalesce repeated `set_online` updates to the latest value per device, but give discrete events like `set_button_event` unique queue keys so none are dropped across reconnects.

### Bluetooth and BLE

- **Scanning mode vs. connection speed:** `bleak` does not expose portable `scan_interval` / `scan_window` settings under BlueZ. Passive scanning with `or_patterns` saves power but is slow to catch wake-up bursts and skips Scan Responses; switch to `active` while a frontend page or discovery is open, and return to `passive` when idle.
- **Pause scanning while connecting:** Keeping `BleakScanner` running during `BleakClient` connection setup slows down or times out LE connections on single-radio adapters. Pause the scanner until the connection is established or fails.
- **Adaptive retry cooldown:** After a normal disconnect, use a short retry delay (`0.5s`); only apply backoff (`1s → 2s → 3s`) after failed connection attempts.
- **Button release detection cannot rely on follow-up frames:** Devices like ER307UWB may stop notifying right after a press or alternate `0xA0`/`0xA1`. Protect interaction state with a lock, use a release debounce timer so `pressed` fires even when notifications stop, and flush pending short presses on disconnect.

## Development and releases

This project currently does not use database migrations. Back up data before changing a schema; during development, remove the App's database to recreate it.

The App version is in `app/config.yaml`; the integration version is in `custom_components/health_easy/manifest.json`. Keep them aligned when publishing a shared release. The App is built by Supervisor from its Dockerfile because `app/config.yaml` does not specify a prebuilt image. GitHub Releases are optional for HACS; when publishing one, use a tag that matches the integration manifest version.

## References

- [Home Assistant Apps developer documentation](https://contributors.home-assistant.io/apps/)
- [App configuration reference](https://contributors.home-assistant.io/apps/reference/configuration/)
- [HACS custom repository documentation](https://www.hacs.xyz/docs/faq/custom_repositories/)
- [Home Assistant integration development](https://developers.home-assistant.io/docs/creating_integration_manifest/)
