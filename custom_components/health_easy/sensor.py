from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, SIGNAL_CONFIRM_BUTTON, SIGNAL_DEVICE_ADDED


MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
RULER_MODEL = "ER307UWB"
LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    entry_data = hass.data[DOMAIN][entry.entry_id]
    entities: dict[str, HealthEasyConfirmButtonSensor] = {}

    @callback
    def add_device(device: dict[str, Any]) -> None:
        address = device.get("mac_address")
        model = device.get("model")
        if (
            not isinstance(address, str)
            or not MAC_PATTERN.fullmatch(address)
            or model != RULER_MODEL
        ):
            return
        normalized_address = address.upper()
        if normalized_address in entities:
            return
        entity = HealthEasyConfirmButtonSensor(entry_data, device)
        entities[normalized_address] = entity
        async_add_entities([entity])
        LOGGER.info("Adding Confirm Button entity for %s.", normalized_address)

    device_registry = dr.async_get(hass)
    for registered_device in device_registry.devices.values():
        if entry.entry_id not in registered_device.config_entries:
            continue
        identifier = next(
            (
                identifier
                for identifier in registered_device.identifiers
                if identifier[0] == DOMAIN
            ),
            None,
        )
        if identifier is None:
            continue
        add_device(
            {
                "mac_address": identifier[1],
                "name": registered_device.name or identifier[1],
                "manufacturer": registered_device.manufacturer or "Health Easy",
                "model": registered_device.model,
            }
        )

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_DEVICE_ADDED, add_device)
    )

    @callback
    def update_button(address: str, _event_type: str) -> None:
        normalized_address = address.upper()
        entity = entities.get(normalized_address)
        if entity is None:
            registered_device = device_registry.async_get_device(
                {(DOMAIN, normalized_address)}
            )
            if (
                registered_device is None
                or entry.entry_id not in registered_device.config_entries
                or registered_device.model != RULER_MODEL
            ):
                return
            add_device(
                {
                    "mac_address": normalized_address,
                    "name": registered_device.name or normalized_address,
                    "manufacturer": registered_device.manufacturer
                    or "Health Easy",
                    "model": registered_device.model,
                }
            )
            return
        entity.async_write_ha_state()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIRM_BUTTON, update_button)
    )


class HealthEasyConfirmButtonSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:gesture-tap-button"
    _attr_name = "Confirm Button"
    _attr_should_poll = False

    def __init__(self, entry_data: dict[str, Any], device: dict[str, Any]) -> None:
        self._entry_data = entry_data
        self._address = device["mac_address"].upper()
        self._name = device["name"]
        self._manufacturer = device["manufacturer"]
        self._model = device["model"]
        self._attr_unique_id = f"{self._address}_confirm_button"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._address)},
            name=self._name,
            manufacturer=self._manufacturer,
            model=self._model,
        )

    @property
    def native_value(self) -> str:
        event = self._entry_data["button_events"].get(self._address)
        return event["event_type"] if event is not None else "idle"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        event = self._entry_data["button_events"].get(self._address)
        if event is None:
            return {}
        return dict(event)
