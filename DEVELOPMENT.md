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

The App uses Home Assistant's fixed internal `homeassistant:8123` local webhook endpoint and SQLite at `/data/health_easy.sqlite3`. This container-network address is independent of a user's external URL or configured public port. No external database is required. Each device model has its own measurement table; physical devices do not get separate tables. Measurement pages poll connection status every two seconds.

## Development and releases

This project currently does not use database migrations. Back up data before changing a schema; during development, remove the App's database to recreate it.

The App version is in `app/config.yaml`; the integration version is in `custom_components/health_easy/manifest.json`. Keep them aligned when publishing a shared release. The App is built by Supervisor from its Dockerfile because `app/config.yaml` does not specify a prebuilt image. GitHub Releases are optional for HACS; when publishing one, use a tag that matches the integration manifest version.

## References

- [Home Assistant Apps developer documentation](https://contributors.home-assistant.io/apps/)
- [App configuration reference](https://contributors.home-assistant.io/apps/reference/configuration/)
- [HACS custom repository documentation](https://www.hacs.xyz/docs/faq/custom_repositories/)
- [Home Assistant integration development](https://developers.home-assistant.io/docs/creating_integration_manifest/)
