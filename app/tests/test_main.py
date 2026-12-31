import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import main


class AppTests(unittest.TestCase):
    def setUp(self):
        self.client = main.app.test_client()
        main._HOME_ASSISTANT_LANGUAGE = None
        main._HOME_ASSISTANT_PEOPLE = None
        self.home_assistant_language = main.home_assistant_language
        language = patch.object(main, "home_assistant_language", return_value="en")
        language.start()
        self.addCleanup(language.stop)

    def test_ingress_page_uses_relative_assets(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<html lang="en">', response.data)
        self.assertIn(b'<meta name="color-scheme" content="light dark">', response.data)
        self.assertIn(b'data-i18n="home.title"', response.data)
        self.assertIn(b'href="static/app.css"', response.data)
        self.assertIn(b'src="static/i18n/en.js"', response.data)
        self.assertIn(b'src="static/i18n.js"', response.data)
        self.assertNotIn(b"static/i18n/zh-Hant.js", response.data)
        self.assertLess(
            response.data.index(b"static/i18n/en.js"),
            response.data.index(b"static/i18n.js"),
        )
        self.assertIn(b'src="static/app.js"', response.data)
        self.assertNotIn(b"language-select", response.data)
        self.assertIn(b'id="registered-devices"', response.data)
        self.assertIn(b'id="device-details-dialog"', response.data)
        self.assertNotIn(b"Connecting to database", response.data)
        self.assertNotIn(b"home.databaseConnected", response.data)

    def test_device_name_can_be_renamed_from_shared_details_popup(self):
        address = "AA:BB:CC:DD:EE:FF"
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                main.save_registered_device(
                    {
                        "mac_address": address,
                        "model": "ER307UWB",
                        "name": "ER307UWB",
                        "manufacturer": "WELLAND",
                        "kind": "ruler",
                        "added_at": "2026-12-31T15:00:00+00:00",
                    }
                )
                main.ble_manager.register_device(
                    {
                        "mac_address": address,
                        "model": "ER307UWB",
                        "name": "ER307UWB",
                        "manufacturer": "WELLAND",
                        "kind": "ruler",
                    }
                )

                response = self.client.put(
                    f"/api/devices/{address}/name",
                    json={"name": "Bedroom ruler"},
                )
                invalid = self.client.put(
                    f"/api/devices/{address}/name",
                    json={"name": "   "},
                )
                saved = main.get_registered_device(address)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json["error"], "invalid_device_name")
        self.assertEqual(response.json["device"]["name"], "Bedroom ruler")
        self.assertEqual(saved["name"], "Bedroom ruler")
        state = next(
            item
            for item in main.ble_manager.status_snapshot()
            if item["address"] == address
        )
        self.assertEqual(state["name"], "Bedroom ruler")

    def test_device_name_syncs_from_app_to_home_assistant(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "model": "ER307UWB",
            "name": "Bedroom ruler",
            "manufacturer": "WELLAND",
            "kind": "ruler",
        }
        with (
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(main, "get_registered_device", side_effect=[device, device]),
            patch.object(main, "rename_registered_device", return_value=True),
            patch.object(main.ble_manager, "rename_device"),
            patch.object(
                main, "send_device_name_to_home_assistant"
            ) as send_name,
        ):
            response = self.client.put(
                f"/api/devices/{device['mac_address']}/name",
                json={"name": "Bedroom ruler"},
            )

        self.assertEqual(response.status_code, 200)
        send_name.assert_called_once_with(device)

    def test_dockerfile_copies_all_runtime_python_modules(self):
        dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text(
            encoding="utf-8"
        )
        config = (Path(__file__).parents[1] / "config.yaml").read_text(
            encoding="utf-8"
        )
        manifest = json.loads(
            (
                Path(__file__).parents[2]
                / "custom_components"
                / "health_easy"
                / "manifest.json"
            ).read_text(encoding="utf-8")
        )

        self.assertIn("apk add --no-cache bluez python3 py3-pip", dockerfile)
        self.assertIn("COPY *.py schema.sql ./", dockerfile)
        self.assertIn('panel_title: "Health"', config)
        self.assertIn(f'version: "{main.APP_VERSION}"', config)
        self.assertEqual(manifest["version"], main.APP_VERSION)

    def test_theme_follows_system_dark_mode(self):
        stylesheet = (Path(__file__).parents[1] / "static" / "app.css").read_text(
            encoding="utf-8"
        )

        self.assertIn("color-scheme: light dark", stylesheet)
        self.assertIn("@media (prefers-color-scheme: dark)", stylesheet)
        self.assertIn("--card-background-color: #1c1f26", stylesheet)

    def test_native_unit_options_validate_and_format_display_values(self):
        config = (Path(__file__).parents[1] / "config.yaml").read_text(
            encoding="utf-8"
        )

        with patch.dict(
            os.environ,
            {"LENGTH_UNIT": "in", "WEIGHT_UNIT": "中國斤"},
        ):
            self.assertEqual(main.configured_length_unit(), "in")
            self.assertEqual(main.configured_weight_unit(), "中國斤")
            self.assertEqual(main.format_weight(66.6), "133.20 中國斤")

        self.assertIn("length_unit: list(cm|in|ft)", config)
        self.assertIn("weight_unit: list(kg|香港斤|中國斤)", config)

    def test_app_uses_home_assistant_language(self):
        with (
            patch.object(main.home_assistant_websocket, "_connected", True),
            patch.object(main, "home_assistant_language", return_value="zh-Hant"),
        ):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn('<html lang="zh-Hant">'.encode("utf-8"), response.data)
        self.assertIn(b"static/i18n/zh-Hant.js", response.data)
        self.assertNotIn(b"static/i18n/en.js", response.data)

    def test_homepage_does_not_block_when_websocket_is_disconnected(self):
        with (
            patch.object(main.home_assistant_websocket, "_connected", False),
            patch.object(main, "home_assistant_language") as get_language,
        ):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<html lang="en">', response.data)
        get_language.assert_not_called()

    def test_only_admins_see_device_discovery_controls(self):
        supervisor = {"REMOTE_ADDR": "172.30.32.2"}
        with patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}):
            admin = self.client.get(
                "/",
                headers={"X-Remote-User-Groups": "system-users,system-admin"},
                environ_overrides=supervisor,
            )
            non_admin = self.client.get(
                "/",
                headers={"X-Remote-User-Groups": "system-users"},
                environ_overrides=supervisor,
            )

        self.assertIn(b'id="discovery-toggle"', admin.data)
        self.assertNotIn(b'id="discovery-toggle"', non_admin.data)
        self.assertIn(b'id="registered-devices"', non_admin.data)
        self.assertIn(b'data-is-admin="false"', non_admin.data)

    def test_admin_identity_header_is_not_trusted_outside_ingress(self):
        with patch.dict(os.environ, {"HA_INGRESS_ONLY": "false"}):
            response = self.client.get(
                "/",
                headers={"X-Remote-User-Groups": "system-admin"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'id="discovery-toggle"', response.data)

    def test_unsupported_home_assistant_language_falls_back_to_english(self):
        with patch.object(
            main,
            "call_home_assistant_webhook",
            return_value={"result": "ok", "language": "fr"},
        ):
            language = self.home_assistant_language()

        self.assertEqual(language, "en")

    def test_home_assistant_language_falls_back_when_webhook_is_unavailable(self):
        with patch.object(
            main,
            "call_home_assistant_webhook",
            side_effect=main.HomeAssistantSyncError("Integration is unavailable."),
        ):
            language = self.home_assistant_language()

        self.assertEqual(language, "en")

    def test_home_assistant_language_comes_from_integration_webhook(self):
        with patch.object(
            main,
            "call_home_assistant_webhook",
            return_value={"result": "ok", "language": "zh-Hant"},
        ) as webhook:
            language = self.home_assistant_language()

        self.assertEqual(language, "zh-Hant")
        webhook.assert_called_once_with({"action": "get_language"})

    def test_home_assistant_language_and_people_are_cached(self):
        with patch.object(
            main,
            "call_home_assistant_webhook",
            side_effect=[
                {"result": "ok", "language": "en"},
                {
                    "result": "ok",
                    "people": [
                        {"entity_id": "person.mark", "name": "Mark"}
                    ],
                },
            ],
        ) as webhook:
            first_language = self.home_assistant_language()
            second_language = self.home_assistant_language()
            first_people = main.person_webhook_request(
                {"action": "list_people"}
            )
            second_people = main.person_webhook_request(
                {"action": "list_people"}
            )

        self.assertEqual(first_language, second_language)
        self.assertEqual(first_people, second_people)
        self.assertEqual(webhook.call_count, 2)

    def test_scale_measurement_page_shows_two_stage_flow(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        with (
            patch.object(main, "get_registered_device", return_value=device),
            patch.object(main.ble_manager, "start_scale_measurement") as start,
        ):
            response = self.client.get("/devices/AA:BB:CC:DD:EE:FF/measure")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Waiting for weight", response.data)
        self.assertNotIn(b"language-select", response.data)
        self.assertIn(b"static/i18n/en.js", response.data)
        self.assertIn(b"static/i18n.js", response.data)
        self.assertIn(b'id="device-connection-state"', response.data)
        self.assertIn(b'data-status-url="/api/status"', response.data)
        self.assertIn(b"static/device_status.js", response.data)
        self.assertIn(b"/device-assets/fg2415lb/measure.js", response.data)
        start.assert_called_once_with(device["mac_address"])

    def test_person_binding_is_saved_and_returned(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with patch.object(
                    main,
                    "call_home_assistant_webhook",
                    return_value={
                        "result": "ok",
                        "people": [
                            {
                                "entity_id": "person.mark",
                                "name": "Mark",
                                "picture": "/api/image/serve/mark/512x512",
                            }
                        ],
                    },
                ):
                    response = self.client.put(
                        "/api/persons/scale/306856",
                        json={"person_entity_id": "person.mark"},
                    )

                with closing(main.connect_database()) as connection:
                    binding = main.person_manager.get_binding(
                        connection, "scale", "306856"
                    )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["binding"]["name"], "Mark")
        self.assertEqual(response.json["binding"]["source"], "scale")
        self.assertEqual(response.json["binding"]["external_id"], "306856")
        self.assertEqual(
            response.json["binding"]["picture"],
            "/api/image/serve/mark/512x512",
        )
        self.assertEqual(binding["person_entity_id"], "person.mark")
        self.assertEqual(binding["person_name"], "Mark")

    def test_person_bindings_are_namespaced_by_source(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with closing(main.connect_database()) as connection:
                    with connection:
                        main.person_manager.save_binding(
                            connection,
                            "scale",
                            "123",
                            "person.scale_user",
                            "Scale User",
                            "2026-12-30T12:00:00+00:00",
                        )
                        main.person_manager.save_binding(
                            connection,
                            "another_device",
                            "123",
                            "person.other_user",
                            "Other User",
                            "2026-12-30T12:00:01+00:00",
                        )
                    scale_binding = main.person_manager.get_binding(
                        connection, "scale", "123"
                    )
                    other_binding = main.person_manager.get_binding(
                        connection, "another_device", "123"
                    )

        self.assertEqual(scale_binding["person_entity_id"], "person.scale_user")
        self.assertEqual(other_binding["person_entity_id"], "person.other_user")

    def test_guest_user_cannot_be_bound(self):
        with patch.object(main, "call_home_assistant_webhook") as get_people:
            response = self.client.put(
                "/api/persons/scale/0",
                json={"person_entity_id": "person.mark"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "guest_user_cannot_be_bound")
        get_people.assert_not_called()

    def test_home_assistant_people_endpoint_returns_person_entities(self):
        people = [
            {
                "entity_id": "person.mark",
                "name": "Mark",
                "picture": "/api/image/serve/mark/512x512",
            }
        ]
        with patch.object(
            main,
            "call_home_assistant_webhook",
            return_value={"result": "ok", "people": people},
        ):
            response = self.client.get("/api/persons")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["people"], people)

    def test_home_assistant_people_endpoint_ignores_external_picture_urls(self):
        people = [
            {
                "entity_id": "person.mark",
                "name": "Mark",
                "picture": "https://example.com/avatar.png",
            }
        ]
        with patch.object(
            main,
            "call_home_assistant_webhook",
            return_value={"result": "ok", "people": people},
        ):
            response = self.client.get("/api/persons")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["people"],
            [{"entity_id": "person.mark", "name": "Mark"}],
        )

    def test_scale_result_page_uses_saved_person_binding(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        measurement = {
            "mac_address": device["mac_address"],
            "user_id": 306856,
            "weight_kg": 66.6,
            "bfa_type": 37,
            "command": "0xA7",
            "device_timestamp": 1700000000,
            "raw_electrodes": [1000],
            "electrodes_ohm": [100.0],
            "received_at": "2026-12-30T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                result_id = main.persist_scale_measurement(measurement)
                with closing(main.connect_database()) as connection:
                    with connection:
                        main.person_manager.save_binding(
                            connection,
                            "scale",
                            "306856",
                            "person.mark",
                            "Mark",
                            "2026-12-30T12:00:00+00:00",
                        )
                with patch.object(main, "get_registered_device", return_value=device):
                    response = self.client.get(
                        f"/devices/{device['mac_address']}/result/{result_id}"
                    )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Mark", response.data)
        self.assertIn(b"userId 306856", response.data)
        self.assertIn(b'id="person-profile"', response.data)
        self.assertIn(b'data-person-id="person.mark"', response.data)
        self.assertIn(b"api/persons", response.data)
        self.assertIn(b"static/person_binding.js", response.data)

    def test_scale_result_page_requests_first_person_binding(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        measurement = {
            "mac_address": device["mac_address"],
            "user_id": 306856,
            "weight_kg": 66.6,
            "bfa_type": 37,
            "command": "0xA7",
            "device_timestamp": 1700000000,
            "raw_electrodes": [1000],
            "electrodes_ohm": [100.0],
            "received_at": "2026-12-30T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                result_id = main.persist_scale_measurement(measurement)
                with patch.object(main, "get_registered_device", return_value=device):
                    response = self.client.get(
                        f"/devices/{device['mac_address']}/result/{result_id}"
                    )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Choose the Home Assistant Person linked to this identifier", response.data)
        self.assertIn(b"306856", response.data)
        self.assertIn(b'id="person-select"', response.data)
        self.assertIn(b"person_binding.js", response.data)

    def test_scale_confirmation_waits_until_result_is_persisted(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        with (
            patch.object(main, "get_registered_device", return_value=device),
            patch.object(
                main.ble_manager,
                "scale_measurement_snapshot",
                return_value={"stage": "complete", "result_id": None},
            ),
        ):
            response = self.client.post(
                f"/api/devices/{device['mac_address']}/confirm"
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json["error"], "scale_measurement_not_complete")

    def test_scale_confirmation_saves_stable_weight_only(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        measurement = {
            "stage": "body_composition",
            "stable_kg": 66.6,
            "result_id": None,
        }
        with (
            patch.object(main, "get_registered_device", return_value=device),
            patch.object(
                main.ble_manager,
                "scale_measurement_snapshot",
                return_value=measurement,
            ),
            patch.object(
                main.ble_manager,
                "persist_scale_weight_only",
                return_value=23,
            ) as save_weight,
        ):
            response = self.client.post(
                f"/api/devices/{device['mac_address']}/confirm"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            f"/devices/{device['mac_address']}/result/23".encode("ascii"),
            response.data,
        )
        save_weight.assert_called_once_with(device["mac_address"])

    def test_ruler_confirmation_returns_the_result_page_url(self):
        address = "AA:BB:CC:DD:EE:FF"
        device = {
            "mac_address": address,
            "name": "ER307UWB",
            "model": "ER307UWB",
            "kind": "ruler",
        }
        pending = [
            {
                "id": 1,
                "mac_address": address,
                "length_cm": 150.0,
                "length_mm": 1500.0,
                "measured_at": "2026-12-30T12:00:00+00:00",
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with (
                    patch.object(main, "get_registered_device", return_value=device),
                    patch.object(
                        main.ble_manager,
                        "pending_ruler_snapshot",
                        return_value=pending,
                    ),
                    patch.object(
                        main.ble_manager, "remove_ruler_readings"
                    ) as remove,
                ):
                    response = self.client.post(f"/api/devices/{address}/confirm")

        self.assertEqual(response.status_code, 200)
        self.assertIn(f"/devices/{address}/result/".encode("ascii"), response.data)
        remove.assert_called_once_with([1])

    def test_database_creates_device_and_measurement_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "health_easy.sqlite3"
            with patch.object(main, "DB_PATH", str(path)):
                main.initialize_database()

            with closing(sqlite3.connect(path)) as connection:
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                    )
                }
                device_columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(devices)")
                }
                scale_columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(scale_measurements)"
                    )
                }

        self.assertEqual(
            tables,
            {
                "devices",
                "scale_measurements",
                "ruler_batches",
                "person_bindings",
            },
        )
        self.assertIn("home_assistant_registered", device_columns)
        self.assertNotIn("weight_stable", scale_columns)

    def test_scale_measurement_is_persisted_and_returned(self):
        measurement = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "user_id": 306856,
            "weight_kg": 66.6,
            "bfa_type": 37,
            "command": "0xA7",
            "device_timestamp": 1700000000,
            "raw_electrodes": [1000, 1001],
            "electrodes_ohm": [100.0, 100.1],
            "received_at": "2026-12-30T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                main.persist_scale_measurement(measurement)
                response = self.client.get("/api/readings")

        saved = response.json["scale_measurement"]
        self.assertEqual(saved["mac_address"], "AA:BB:CC:DD:EE:FF")
        self.assertEqual(saved["user_id"], 306856)
        self.assertEqual(saved["weight_kg"], 66.6)
        self.assertNotIn("weight_stable", saved)
        self.assertEqual(saved["electrodes_ohm"], [100.0, 100.1])

    def test_weight_only_scale_measurement_is_persisted_and_returned(self):
        measurement = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "user_id": None,
            "weight_kg": 66.6,
            "bfa_type": None,
            "command": None,
            "device_timestamp": None,
            "raw_electrodes": [],
            "electrodes_ohm": [],
            "received_at": "2026-12-30T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                main.persist_scale_measurement(measurement)
                response = self.client.get("/api/readings")

        saved = response.json["scale_measurement"]
        self.assertIsNone(saved["user_id"])
        self.assertEqual(saved["weight_kg"], 66.6)
        self.assertIsNone(saved["command"])
        self.assertEqual(saved["electrodes_ohm"], [])

    def test_weight_only_scale_result_does_not_prompt_for_person_binding(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
        }
        measurement = {
            "mac_address": device["mac_address"],
            "user_id": None,
            "weight_kg": 66.6,
            "bfa_type": None,
            "command": None,
            "device_timestamp": None,
            "raw_electrodes": [],
            "electrodes_ohm": [],
            "received_at": "2026-12-30T12:00:00+00:00",
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                result_id = main.persist_scale_measurement(measurement)
                with patch.object(main, "get_registered_device", return_value=device):
                    response = self.client.get(
                        f"/devices/{device['mac_address']}/result/{result_id}"
                    )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"66.60 kg", response.data)
        self.assertIn(b"Weight-only result", response.data)
        self.assertIn(b'data-i18n="scale.result.weightOnly"', response.data)
        self.assertNotIn(b"userId", response.data)
        self.assertNotIn(b"person_binding.js", response.data)

    def test_ruler_confirm_saves_pending_measurements_as_one_batch(self):
        pending = [
            {
                "id": 1,
                "mac_address": "AA:BB:CC:DD:EE:FF",
                "length_cm": 150.0,
                "length_mm": 1500.0,
                "measured_at": "2026-12-30T12:00:00+00:00",
            },
            {
                "id": 2,
                "mac_address": "AA:BB:CC:DD:EE:FF",
                "length_cm": 151.2,
                "length_mm": 1512.0,
                "measured_at": "2026-12-30T12:01:00+00:00",
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with (
                    patch.object(
                        main.ble_manager, "pending_ruler_snapshot", return_value=pending
                    ),
                    patch.object(main.ble_manager, "remove_ruler_readings") as remove,
                ):
                    response = self.client.post("/api/ruler/confirm")

                with closing(sqlite3.connect(main.DB_PATH)) as connection:
                    row = connection.execute(
                        "SELECT measurement_count, measurements_json FROM ruler_batches"
                    ).fetchone()

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["saved_count"], 2)
        self.assertEqual(row[0], 2)
        self.assertIn("2026-12-30T12:01:00+00:00", row[1])
        self.assertIn("AA:BB:CC:DD:EE:FF", row[1])
        remove.assert_called_once_with([1, 2])

    def test_confirm_discovery_saves_device_and_syncs_to_home_assistant(self):
        candidate = {
            "address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
            "manufacturer": "ICOMON",
            "rssi": -40,
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with (
                    patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}),
                    patch.object(
                        main.ble_manager, "candidate_snapshot", return_value=candidate
                    ),
                    patch.object(main, "send_device_to_home_assistant") as send_device,
                    patch.object(main.ble_manager, "register_device") as register,
                ):
                    response = self.client.post(
                        "/api/discovery/confirm",
                        json={"address": "aa:bb:cc:dd:ee:ff"},
                        headers={"X-Remote-User-Groups": "system-admin"},
                        environ_overrides={"REMOTE_ADDR": "172.30.32.2"},
                    )

                saved = main.get_registered_device("AA:BB:CC:DD:EE:FF")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(saved["model"], "FG2415LB")
        self.assertTrue(saved["home_assistant_registered"])
        self.assertTrue(response.json["home_assistant_registered"])
        send_device.assert_called_once()
        register.assert_called_once()

    def test_supervisor_discovery_announces_one_integration_webhook(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{"result":"ok","data":{"uuid":"discovery-uuid"}}'

        with (
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(main, "urlopen", return_value=response) as urlopen,
        ):
            discovery_uuid = main.publish_integration_discovery("a" * 64)

        supervisor_request = urlopen.call_args.args[0]
        self.assertEqual(supervisor_request.full_url, "http://supervisor/discovery")
        self.assertEqual(supervisor_request.get_method(), "POST")
        self.assertEqual(
            json.loads(supervisor_request.data),
            {
                "service": "health_easy",
                "config": {"webhook_id": "a" * 64},
            },
        )
        self.assertEqual(discovery_uuid, "discovery-uuid")

    def test_webhook_id_is_stable_for_the_same_supervisor_token(self):
        with patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}):
            first = main.home_assistant_webhook_id()
            second = main.home_assistant_webhook_id()

        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_device_sync_sends_websocket_webhook_command(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "model": "FG2415LB",
            "name": "FG2415LB",
            "manufacturer": "ICOMON",
            "kind": "scale",
        }

        with (
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                return_value=json.dumps({"result": "ok"}),
            ) as call_webhook,
        ):
            webhook_id = main.home_assistant_webhook_id()
            main.send_device_to_home_assistant(device)

        call_webhook.assert_called_once_with(
            webhook_id,
            {
                "mac_address": "AA:BB:CC:DD:EE:FF",
                "model": "FG2415LB",
                "name": "FG2415LB",
                "manufacturer": "ICOMON",
                "kind": "scale",
            },
        )

    def test_confirm_button_queues_websocket_webhook_command(self):
        with (
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "enqueue_webhook",
            ) as enqueue,
            patch.object(
                main.time, "monotonic_ns", return_value=123
            ),
        ):
            webhook_id = main.home_assistant_webhook_id()
            main.send_device_button_event(
                "AA:BB:CC:DD:EE:FF", "long_pressed", 1.2
            )

        enqueue.assert_called_once_with(
            "button:AA:BB:CC:DD:EE:FF:123",
            webhook_id,
            {
                "action": "set_button_event",
                "mac_address": "AA:BB:CC:DD:EE:FF",
                "event_type": "long_pressed",
                "duration_seconds": 1.2,
            }
        )

    def test_home_assistant_reconnect_replays_device_data(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "model": "ER307UWB",
            "name": "ER307UWB",
            "manufacturer": "WELLAND",
            "kind": "ruler",
            "home_assistant_registered": True,
        }
        with (
            patch.object(main, "registered_devices", return_value=[device]),
            patch.object(
                main.ble_manager,
                "status_snapshot",
                return_value=[
                    {
                        "address": device["mac_address"],
                        "status": "connected",
                    }
                ],
            ),
            patch.object(main, "send_device_to_home_assistant") as send_device,
            patch.object(main, "send_device_online_status") as send_status,
        ):
            main.sync_home_assistant_device_data_once()

        send_device.assert_called_once_with(device)
        send_status.assert_called_once_with(device["mac_address"], True)

    def test_home_assistant_sync_accepts_user_name_from_device_registry(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "model": "ER307UWB",
            "name": "Old ruler name",
            "manufacturer": "WELLAND",
            "kind": "ruler",
            "home_assistant_registered": True,
        }
        with (
            patch.object(main, "registered_devices", return_value=[device]),
            patch.object(main.ble_manager, "status_snapshot", return_value=[]),
            patch.object(
                main,
                "send_device_to_home_assistant",
                return_value={"result": "ok", "name": "Kitchen ruler"},
            ),
            patch.object(
                main, "rename_registered_device", return_value=True
            ) as rename,
            patch.object(main.ble_manager, "rename_device") as rename_memory,
            patch.object(main, "send_device_online_status"),
        ):
            main.sync_home_assistant_device_data_once()

        rename.assert_called_once_with(device["mac_address"], "Kitchen ruler")
        rename_memory.assert_called_once_with(
            device["mac_address"], "Kitchen ruler"
        )

    def test_websocket_reconnect_invalidates_cache_and_resyncs(self):
        with (
            patch.object(main, "invalidate_home_assistant_references") as clear,
            patch.object(
                main, "sync_pending_home_assistant_devices_once"
            ) as pending,
            patch.object(
                main, "sync_home_assistant_device_data_once"
            ) as registered,
        ):
            main.sync_home_assistant_after_connect()

        clear.assert_called_once_with()
        pending.assert_called_once_with()
        registered.assert_called_once_with()

    def test_home_assistant_device_name_event_updates_app_state(self):
        with (
            patch.object(
                main, "rename_registered_device", return_value=True
            ) as rename,
            patch.object(main.ble_manager, "rename_device") as rename_runtime,
        ):
            main.handle_home_assistant_device_name(
                {
                    "mac_address": "aa:bb:cc:dd:ee:ff",
                    "name": "Kitchen ruler",
                }
            )

        rename.assert_called_once_with(
            "AA:BB:CC:DD:EE:FF", "Kitchen ruler"
        )
        rename_runtime.assert_called_once_with(
            "AA:BB:CC:DD:EE:FF", "Kitchen ruler"
        )

    def test_pending_registration_sync_does_not_poll_registered_devices(self):
        pending = {
            "mac_address": "AA:BB:CC:DD:EE:01",
            "home_assistant_registered": False,
        }
        registered = {
            "mac_address": "AA:BB:CC:DD:EE:02",
            "home_assistant_registered": True,
        }
        with (
            patch.object(
                main, "registered_devices", return_value=[pending, registered]
            ),
            patch.object(main, "sync_device_to_home_assistant") as sync_device,
        ):
            main.sync_pending_home_assistant_devices_once()

        sync_device.assert_called_once_with(pending)

    def test_older_integration_reports_update_required(self):
        with (
            patch.object(
                main,
                "_HOME_ASSISTANT_INTEGRATION_STATE",
                {
                    "state": "unchecked",
                    "message": None,
                    "checked_at": None,
                },
            ),
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                return_value=json.dumps(
                    {
                        "result": "ok",
                        "language": "en",
                        "integration_version": "0.1.7",
                    }
                ),
            ),
        ):
            main.call_home_assistant_webhook({"action": "get_language"})
            state = main.home_assistant_integration_snapshot()

        self.assertEqual(state["state"], "update_required")
        self.assertIn(main.APP_VERSION, state["message"])

    def test_integration_without_version_reports_update_required(self):
        with (
            patch.object(
                main,
                "_HOME_ASSISTANT_INTEGRATION_STATE",
                {
                    "state": "unchecked",
                    "message": None,
                    "checked_at": None,
                },
            ),
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                return_value=json.dumps(
                    {"result": "ok", "language": "en"}
                ),
            ),
        ):
            main.call_home_assistant_webhook({"action": "get_language"})
            state = main.home_assistant_integration_snapshot()

        self.assertEqual(state["state"], "update_required")

    def test_empty_integration_response_reports_update_required(self):
        with (
            patch.object(
                main,
                "_HOME_ASSISTANT_INTEGRATION_STATE",
                {
                    "state": "unchecked",
                    "message": None,
                    "checked_at": None,
                },
            ),
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                return_value="",
            ),
        ):
            with self.assertRaisesRegex(
                main.HomeAssistantSyncError,
                "outdated or not loaded",
            ):
                main.call_home_assistant_webhook({"action": "set_online"})
            state = main.home_assistant_integration_snapshot()

        self.assertEqual(state["state"], "update_required")

    def test_matching_integration_version_reports_ready(self):
        with (
            patch.object(
                main,
                "_HOME_ASSISTANT_INTEGRATION_STATE",
                {
                    "state": "unchecked",
                    "message": None,
                    "checked_at": None,
                },
            ),
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                return_value=json.dumps(
                    {
                        "result": "ok",
                        "language": "en",
                        "integration_version": main.APP_VERSION,
                    }
                ),
            ),
        ):
            main.call_home_assistant_webhook({"action": "get_language"})
            state = main.home_assistant_integration_snapshot()

        self.assertEqual(state["state"], "ready")

    def test_status_keeps_database_devices_when_ble_state_is_empty(self):
        device = {
            "mac_address": "AA:BB:CC:DD:EE:FF",
            "model": "ER307UWB",
            "name": "Kitchen ruler",
            "manufacturer": "WELLAND",
            "kind": "ruler",
            "added_at": "2027-01-01T00:00:00+00:00",
            "home_assistant_registered": True,
        }
        with (
            patch.object(main, "registered_devices", return_value=[device]),
            patch.object(main.ble_manager, "status_snapshot", return_value=[]),
        ):
            snapshot = main.registered_device_status_snapshot()

        self.assertEqual(snapshot[0]["address"], device["mac_address"])
        self.assertEqual(snapshot[0]["name"], device["name"])
        self.assertEqual(snapshot[0]["status"], "stopped")
        self.assertIsNone(snapshot[0]["rssi"])

    def test_websocket_failure_reports_unavailable_integration(self):
        with (
            patch.object(
                main,
                "_HOME_ASSISTANT_INTEGRATION_STATE",
                {
                    "state": "unchecked",
                    "message": None,
                    "checked_at": None,
                },
            ),
            patch.dict(os.environ, {"SUPERVISOR_TOKEN": "test-token"}),
            patch.object(
                main.home_assistant_websocket,
                "call_webhook",
                side_effect=main.HomeAssistantWebSocketError(
                    "authentication failed"
                ),
            ),
        ):
            with self.assertRaisesRegex(
                main.HomeAssistantSyncError,
                "WebSocket request failed",
            ):
                main.call_home_assistant_webhook({"action": "get_language"})
            state = main.home_assistant_integration_snapshot()

        self.assertEqual(state["state"], "unavailable")

    def test_failed_home_assistant_sync_keeps_app_device_pending(self):
        candidate = {
            "address": "AA:BB:CC:DD:EE:FF",
            "name": "FG2415LB",
            "model": "FG2415LB",
            "kind": "scale",
            "manufacturer": "ICOMON",
            "rssi": -40,
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(
                main, "DB_PATH", str(Path(directory) / "health_easy.sqlite3")
            ):
                main.initialize_database()
                with (
                    patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}),
                    patch.object(
                        main.ble_manager, "candidate_snapshot", return_value=candidate
                    ),
                    patch.object(
                        main,
                        "send_device_to_home_assistant",
                        side_effect=main.HomeAssistantSyncError("integration not configured"),
                    ),
                    patch.object(main.ble_manager, "register_device") as register,
                ):
                    response = self.client.post(
                        "/api/discovery/confirm",
                        json={"address": "AA:BB:CC:DD:EE:FF"},
                        headers={"X-Remote-User-Groups": "system-admin"},
                        environ_overrides={"REMOTE_ADDR": "172.30.32.2"},
                    )

                saved = main.get_registered_device("AA:BB:CC:DD:EE:FF")

        self.assertEqual(response.status_code, 201)
        self.assertIsNotNone(saved)
        self.assertFalse(saved["home_assistant_registered"])
        self.assertFalse(response.json["home_assistant_registered"])
        register.assert_called_once()

    def test_ruler_confirm_rejects_empty_batch(self):
        with patch.object(main.ble_manager, "pending_ruler_snapshot", return_value=[]):
            response = self.client.post("/api/ruler/confirm")

        self.assertEqual(response.status_code, 409)

    def test_ingress_rejects_non_supervisor_requests(self):
        with patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}):
            response = self.client.get("/")

        self.assertEqual(response.status_code, 403)

    def test_ingress_accepts_supervisor_requests(self):
        with patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}):
            response = self.client.get(
                "/", environ_overrides={"REMOTE_ADDR": "172.30.32.2"}
            )

        self.assertEqual(response.status_code, 200)

    def test_discovery_api_routes_require_admin(self):
        paths = (
            "/api/discovery/start",
            "/api/discovery/stop",
            "/api/discovery/dismiss",
            "/api/discovery/confirm",
        )
        with patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}):
            for path in paths:
                with self.subTest(path=path):
                    response = self.client.post(
                        path,
                        json={"address": "AA:BB:CC:DD:EE:FF"},
                        environ_overrides={"REMOTE_ADDR": "172.30.32.2"},
                    )

                    self.assertEqual(response.status_code, 403)

    def test_admin_can_start_device_discovery(self):
        discovery = {"active": True, "remaining_seconds": 180, "candidates": []}
        with (
            patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}),
            patch.object(main.ble_manager, "start_discovery") as start,
            patch.object(
                main.ble_manager, "discovery_snapshot", return_value=discovery
            ),
        ):
            response = self.client.post(
                "/api/discovery/start",
                headers={"X-Remote-User-Groups": "system-admin"},
                environ_overrides={"REMOTE_ADDR": "172.30.32.2"},
            )

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json, discovery)
        start.assert_called_once_with()

    def test_non_admin_status_does_not_expose_discovery_candidates(self):
        discovery = {
            "active": True,
            "remaining_seconds": 100,
            "candidates": [{"address": "AA:BB:CC:DD:EE:FF"}],
        }
        with (
            patch.dict(os.environ, {"HA_INGRESS_ONLY": "true"}),
            patch.object(main.ble_manager, "discovery_snapshot", return_value=discovery),
        ):
            response = self.client.get(
                "/api/status",
                headers={"X-Remote-User-Groups": "system-users"},
                environ_overrides={"REMOTE_ADDR": "172.30.32.2"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["discovery"],
            {"active": False, "remaining_seconds": 0, "candidates": []},
        )

    def test_status_exposes_home_assistant_integration_setup_state(self):
        with patch.object(
            main,
            "home_assistant_integration_snapshot",
            return_value={
                "state": "setup_required",
                "message": "Health Easy integration is not configured.",
                "checked_at": "2026-12-31T19:28:00+00:00",
            },
        ):
            response = self.client.get("/api/status")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["integration"]["state"], "setup_required")


if __name__ == "__main__":
    unittest.main()
