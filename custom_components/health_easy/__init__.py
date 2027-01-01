from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from aiohttp.web import Request, Response
from homeassistant.components import persistent_notification, webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_CONFIRM_BUTTON,
    EVENT_DEVICE_NAME_UPDATED,
    EVENT_REFERENCE_UPDATED,
    OPTION_SIDEBAR_NOTICE_SHOWN,
    PLATFORMS,
    SIGNAL_CONFIRM_BUTTON,
    SIGNAL_DEVICE_ADDED,
    SIGNAL_DEVICE_ONLINE,
)


MAC_PATTERN = re.compile(r"^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
SUPPORTED_MODELS = {"FG2415LB": "scale", "ER307UWB": "ruler"}
LOGGER = logging.getLogger(__name__)
INTEGRATION_VERSION = json.loads(
    Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
)["version"]


def _success_response(**data) -> Response:
    return Response(
        text=json.dumps(
            {
                "result": "ok",
                "integration_version": INTEGRATION_VERSION,
                **data,
            }
        ),
        content_type="application/json",
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "online": {},
        "button_events": {},
    }
    if not entry.options.get(OPTION_SIDEBAR_NOTICE_SHOWN):
        if hass.config.language.casefold().startswith("zh"):
            title = "開啟 Health Easy"
            message = (
                "Health Easy 已完成設定。前往「設定 > Apps > Health Easy」並選擇"
                "「Open Web UI」；如希望保留入口，請在該頁啟用「Show in sidebar」。"
            )
        else:
            title = "Open Health Easy"
            message = (
                "Health Easy is configured. Open Settings > Apps > Health Easy "
                "and select Open Web UI. Enable Show in sidebar on that page "
                "if you want a persistent entry."
            )
        persistent_notification.async_create(
            hass,
            message,
            title=title,
            notification_id=f"{DOMAIN}_show_sidebar",
        )
        hass.config_entries.async_update_entry(
            entry,
            options={
                **entry.options,
                OPTION_SIDEBAR_NOTICE_SHOWN: True,
            },
        )
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    async def handle_device(
        _hass: HomeAssistant, _webhook_id: str, request: Request
    ) -> Response:
        return await async_handle_device(hass, entry.entry_id, request)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    device_registry = dr.async_get(hass)

    @callback
    def handle_device_registry_update(event: Event) -> None:
        data = event.data
        if data.get("action") != "update":
            return
        changes = data.get("changes")
        if not isinstance(changes, dict) or not (
            "name" in changes or "name_by_user" in changes
        ):
            return
        device_id = data.get("device_id")
        if not isinstance(device_id, str):
            return
        registered_device = device_registry.async_get(device_id)
        if (
            registered_device is None
            or entry.entry_id not in registered_device.config_entries
        ):
            return
        identifier = next(
            (
                value
                for domain, value in registered_device.identifiers
                if domain == DOMAIN
            ),
            None,
        )
        if identifier is None:
            return
        hass.bus.async_fire(
            EVENT_DEVICE_NAME_UPDATED,
            {
                "mac_address": identifier,
                "name": (
                    registered_device.name_by_user
                    or registered_device.name
                    or identifier
                ),
            },
        )

    @callback
    def handle_reference_update(event: Event) -> None:
        data = event.data
        entity_id = data.get("entity_id")
        old_state = data.get("old_state")
        new_state = data.get("new_state")
        if not isinstance(entity_id, str) or not entity_id.startswith("person."):
            return
        old_identity = (
            old_state.attributes.get("friendly_name"),
            old_state.attributes.get("entity_picture"),
        ) if old_state is not None else (None, None)
        new_identity = (
            new_state.attributes.get("friendly_name"),
            new_state.attributes.get("entity_picture"),
        ) if new_state is not None else (None, None)
        if old_identity != new_identity:
            hass.bus.async_fire(EVENT_REFERENCE_UPDATED)

    entry.async_on_unload(
        hass.bus.async_listen(
            dr.EVENT_DEVICE_REGISTRY_UPDATED,
            handle_device_registry_update,
        )
    )
    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_STATE_CHANGED,
            handle_reference_update,
        )
    )
    webhook.async_register(
        hass,
        DOMAIN,
        "Health Easy",
        entry.data[CONF_WEBHOOK_ID],
        handle_device,
        local_only=False,
        allowed_methods={"POST"},
    )


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True


async def async_handle_device(
    hass: HomeAssistant, entry_id: str, request: Request
) -> Response:
    try:
        payload = await request.json()
    except ValueError:
        return Response(status=400)
    if not isinstance(payload, dict):
        return Response(status=400)
    if payload.get("action") == "get_language":
        return _success_response(language=hass.config.language)
    if payload.get("action") == "list_people":
        people = []
        for state in hass.states.async_all("person"):
            name = state.attributes.get("friendly_name")
            person = {
                "entity_id": state.entity_id,
                "name": name if isinstance(name, str) and name else state.entity_id,
            }
            picture = state.attributes.get("entity_picture")
            if isinstance(picture, str) and picture:
                person["picture"] = picture
            people.append(person)
        people.sort(key=lambda person: person["name"].casefold())
        return _success_response(people=people)

    address = payload.get("mac_address")
    if payload.get("action") == "set_device_name":
        name = payload.get("name")
        if (
            not isinstance(address, str)
            or not MAC_PATTERN.fullmatch(address)
            or not isinstance(name, str)
            or not (1 <= len(name.strip()) <= 80)
        ):
            return Response(status=400)
        normalized_address = address.upper()
        device_registry = dr.async_get(hass)
        registered_device = device_registry.async_get_device(
            {(DOMAIN, normalized_address)}
        )
        if (
            registered_device is None
            or entry_id not in registered_device.config_entries
        ):
            return Response(status=404)
        normalized_name = name.strip()
        device_registry.async_update_device(
            registered_device.id, name_by_user=normalized_name
        )
        async_dispatcher_send(
            hass,
            SIGNAL_DEVICE_ADDED,
            {
                "mac_address": normalized_address,
                "name": normalized_name,
                "manufacturer": registered_device.manufacturer
                or "Health Easy",
                "model": registered_device.model,
            },
        )
        return _success_response(name=normalized_name)
    if payload.get("action") == "set_online":
        online = payload.get("online")
        if (
            not isinstance(address, str)
            or not MAC_PATTERN.fullmatch(address)
            or not isinstance(online, bool)
        ):
            return Response(status=400)
        normalized_address = address.upper()
        device_registry = dr.async_get(hass)
        registered_device = device_registry.async_get_device(
            {(DOMAIN, normalized_address)}
        )
        if (
            registered_device is None
            or entry_id not in registered_device.config_entries
        ):
            return Response(status=404)
        entry_data = hass.data.get(DOMAIN, {}).get(entry_id)
        if entry_data is None:
            return Response(status=503)
        entry_data["online"][normalized_address] = online
        async_dispatcher_send(
            hass, SIGNAL_DEVICE_ONLINE, normalized_address, online
        )
        return _success_response()
    if payload.get("action") == "set_button_event":
        event_type = payload.get("event_type")
        duration = payload.get("duration_seconds")
        if (
            not isinstance(address, str)
            or not MAC_PATTERN.fullmatch(address)
            or event_type not in {"pressed", "long_pressed"}
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or duration < 0
        ):
            return Response(status=400)
        normalized_address = address.upper()
        device_registry = dr.async_get(hass)
        registered_device = device_registry.async_get_device(
            {(DOMAIN, normalized_address)}
        )
        if (
            registered_device is None
            or entry_id not in registered_device.config_entries
            or registered_device.model != "ER307UWB"
        ):
            return Response(status=404)
        entry_data = hass.data.get(DOMAIN, {}).get(entry_id)
        if entry_data is None:
            return Response(status=503)
        previous = entry_data["button_events"].get(normalized_address, {})
        event = {
            "event_type": event_type,
            "duration_seconds": float(duration),
            "sequence": previous.get("sequence", 0) + 1,
        }
        entry_data["button_events"][normalized_address] = event
        LOGGER.info(
            "Confirm button event received for %s: %s (duration=%.2fs, seq=%s).",
            normalized_address,
            event_type,
            event["duration_seconds"],
            event["sequence"],
        )
        async_dispatcher_send(
            hass, SIGNAL_CONFIRM_BUTTON, normalized_address, event_type
        )
        hass.bus.async_fire(
            EVENT_CONFIRM_BUTTON,
            {
                "mac_address": normalized_address,
                "event_type": event_type,
                "duration_seconds": float(duration),
                "sequence": event["sequence"],
            },
        )
        return _success_response()

    model = payload.get("model")
    name = payload.get("name")
    manufacturer = payload.get("manufacturer")
    kind = payload.get("kind")
    if (
        not isinstance(address, str)
        or not MAC_PATTERN.fullmatch(address)
        or not all(
            isinstance(value, str) and value
            for value in (model, name, manufacturer)
        )
        or SUPPORTED_MODELS.get(model) != kind
    ):
        return Response(status=400)

    device_registry = dr.async_get(hass)
    registered_device = device_registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, address.upper())},
        name=name,
        manufacturer=manufacturer,
        model=model,
    )
    normalized_address = address.upper()
    effective_name = registered_device.name_by_user or name
    hass.data[DOMAIN][entry_id]["online"].setdefault(normalized_address, False)
    async_dispatcher_send(
        hass,
        SIGNAL_DEVICE_ADDED,
        {
            "mac_address": normalized_address,
            "name": effective_name,
            "manufacturer": manufacturer,
            "model": model,
        },
    )
    return _success_response(name=effective_name)
