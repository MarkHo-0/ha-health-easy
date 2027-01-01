import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    return module


def _fake_callback(func):
    func._hass_callback = True
    return func


class HomeAssistantOnlineSensorTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_event_recreates_missing_online_sensor(self):
        address = "C0:60:50:00:61:19"
        callbacks = {}
        added_entities = []

        class FakeBinarySensorEntity:
            state_writes = 0

            def async_write_ha_state(self):
                self.state_writes += 1

        class FakeDeviceRegistry:
            devices = {}

            def async_get_device(self, identifiers):
                if identifiers == {("health_easy", address)}:
                    return registered_device
                return None

        registered_device = types.SimpleNamespace(
            config_entries={"entry-id"},
            name="ER307UWB",
            manufacturer="WELLAND",
            model="ER307UWB",
        )
        registry = FakeDeviceRegistry()
        entry = types.SimpleNamespace(
            entry_id="entry-id",
            async_on_unload=Mock(),
        )
        entry_data = {"online": {address: True}}
        hass = types.SimpleNamespace(
            data={"health_easy": {"entry-id": entry_data}}
        )

        binary_sensor = _module(
            "homeassistant.components.binary_sensor",
            BinarySensorDeviceClass=types.SimpleNamespace(CONNECTIVITY="connectivity"),
            BinarySensorEntity=FakeBinarySensorEntity,
        )
        device_registry = _module(
            "homeassistant.helpers.device_registry",
            DeviceInfo=dict,
            async_get=lambda _hass: registry,
        )
        dispatcher = _module(
            "homeassistant.helpers.dispatcher",
            async_dispatcher_connect=lambda _hass, signal, callback: callbacks.setdefault(
                signal, callback
            )
            and (lambda: None),
        )
        modules = {
            "homeassistant": _module("homeassistant"),
            "homeassistant.components": _module("homeassistant.components"),
            "homeassistant.components.binary_sensor": binary_sensor,
            "homeassistant.config_entries": _module(
                "homeassistant.config_entries", ConfigEntry=object
            ),
            "homeassistant.core": _module(
                "homeassistant.core", HomeAssistant=object, callback=_fake_callback
            ),
            "homeassistant.helpers": _module("homeassistant.helpers"),
            "homeassistant.helpers.device_registry": device_registry,
            "homeassistant.helpers.dispatcher": dispatcher,
            "homeassistant.helpers.entity_platform": _module(
                "homeassistant.helpers.entity_platform",
                AddConfigEntryEntitiesCallback=object,
            ),
        }
        package = _module("health_easy_online_test")
        package.__path__ = []
        const = _module(
            "health_easy_online_test.const",
            DOMAIN="health_easy",
            SIGNAL_DEVICE_ADDED="health_easy_device_added",
            SIGNAL_DEVICE_ONLINE="health_easy_device_online",
        )

        source = (
            Path(__file__).resolve().parents[2]
            / "custom_components"
            / "health_easy"
            / "binary_sensor.py"
        )
        spec = importlib.util.spec_from_file_location(
            "health_easy_online_test.binary_sensor", source
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        sensor_module = importlib.util.module_from_spec(spec)

        with patch.dict(
            sys.modules,
            {
                **modules,
                "health_easy_online_test": package,
                "health_easy_online_test.const": const,
            },
        ):
            spec.loader.exec_module(sensor_module)
            await sensor_module.async_setup_entry(
                hass, entry, lambda entities: added_entities.extend(entities)
            )
            callbacks["health_easy_device_online"](address.lower(), True)

        self.assertEqual(len(added_entities), 1)
        self.assertTrue(added_entities[0].is_on)
        entry_data["online"][address] = False
        callbacks["health_easy_device_online"](address, False)
        self.assertEqual(added_entities[0].state_writes, 1)
        for listener in callbacks.values():
            self.assertTrue(getattr(listener, "_hass_callback", False))

    async def test_confirm_button_event_updates_ruler_event_entity(self):
        address = "C0:60:50:00:61:19"
        callbacks = {}
        added_entities = []

        class FakeEventEntity:
            state_writes = 0

            def _trigger_event(self, event_type, event_attributes=None):
                if not hasattr(self, "triggered"):
                    self.triggered = []
                self.triggered.append((event_type, event_attributes))

            def async_write_ha_state(self):
                self.state_writes += 1

        class FakeDeviceRegistry:
            devices = {}

            def async_get_device(self, identifiers):
                if identifiers == {("health_easy", address)}:
                    return registered_device
                return None

        registered_device = types.SimpleNamespace(
            config_entries={"entry-id"},
            name="ER307UWB",
            manufacturer="WELLAND",
            model="ER307UWB",
        )
        registry = FakeDeviceRegistry()
        entry_data = {
            "button_events": {
                address: {
                    "event_type": "pressed",
                    "duration_seconds": 0.2,
                    "sequence": 1,
                }
            }
        }
        hass = types.SimpleNamespace(
            data={"health_easy": {"entry-id": entry_data}}
        )
        entry = types.SimpleNamespace(
            entry_id="entry-id",
            async_on_unload=Mock(),
        )
        modules = {
            "homeassistant": _module("homeassistant"),
            "homeassistant.components": _module("homeassistant.components"),
            "homeassistant.components.event": _module(
                "homeassistant.components.event",
                EventDeviceClass=types.SimpleNamespace(BUTTON="button"),
                EventEntity=FakeEventEntity,
            ),
            "homeassistant.config_entries": _module(
                "homeassistant.config_entries", ConfigEntry=object
            ),
            "homeassistant.core": _module(
                "homeassistant.core", HomeAssistant=object, callback=_fake_callback
            ),
            "homeassistant.helpers": _module("homeassistant.helpers"),
            "homeassistant.helpers.device_registry": _module(
                "homeassistant.helpers.device_registry",
                DeviceInfo=dict,
                async_get=lambda _hass: registry,
            ),
            "homeassistant.helpers.dispatcher": _module(
                "homeassistant.helpers.dispatcher",
                async_dispatcher_connect=lambda _hass, signal, callback: callbacks.setdefault(
                    signal, callback
                )
                and (lambda: None),
            ),
            "homeassistant.helpers.entity_platform": _module(
                "homeassistant.helpers.entity_platform",
                AddConfigEntryEntitiesCallback=object,
            ),
        }
        package = _module("health_easy_confirm_test")
        package.__path__ = []
        const = _module(
            "health_easy_confirm_test.const",
            DOMAIN="health_easy",
            SIGNAL_CONFIRM_BUTTON="health_easy_confirm_button",
            SIGNAL_DEVICE_ADDED="health_easy_device_added",
        )
        source = (
            Path(__file__).resolve().parents[2]
            / "custom_components"
            / "health_easy"
            / "event.py"
        )
        spec = importlib.util.spec_from_file_location(
            "health_easy_confirm_test.event", source
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        event_module = importlib.util.module_from_spec(spec)

        with patch.dict(
            sys.modules,
            {
                **modules,
                "health_easy_confirm_test": package,
                "health_easy_confirm_test.const": const,
            },
        ):
            spec.loader.exec_module(event_module)
            await event_module.async_setup_entry(
                hass, entry, lambda entities: added_entities.extend(entities)
            )
            callbacks["health_easy_confirm_button"](
                address.lower(), "pressed"
            )

        self.assertEqual(len(added_entities), 1)
        entity = added_entities[0]
        self.assertEqual(
            entity.triggered,
            [("pressed", {"duration_seconds": 0.2, "sequence": 1})],
        )
        self.assertEqual(entity.state_writes, 0)
        entry_data["button_events"][address] = {
            "event_type": "pressed",
            "duration_seconds": 0.15,
            "sequence": 2,
        }
        callbacks["health_easy_confirm_button"](address, "pressed")
        self.assertEqual(
            entity.triggered[-1],
            ("pressed", {"duration_seconds": 0.15, "sequence": 2}),
        )
        self.assertEqual(entity.state_writes, 1)
        for listener in callbacks.values():
            self.assertTrue(getattr(listener, "_hass_callback", False))


if __name__ == "__main__":
    unittest.main()
