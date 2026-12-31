from __future__ import annotations

import re
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .const import CONF_WEBHOOK_ID, DOMAIN


WEBHOOK_ID_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class HealthEasyConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _webhook_id: str

    async def async_step_hassio(
        self, discovery_info: HassioServiceInfo
    ) -> ConfigFlowResult:
        webhook_id = discovery_info.config.get(CONF_WEBHOOK_ID)
        if not isinstance(webhook_id, str) or not WEBHOOK_ID_PATTERN.fullmatch(
            webhook_id
        ):
            return self.async_abort(reason="invalid_discovery")

        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured(
            updates={CONF_WEBHOOK_ID: webhook_id},
            reload_on_update=True,
        )
        self._webhook_id = webhook_id
        self.context["title_placeholders"] = {"name": "Health Easy"}
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="Health Easy",
                data={CONF_WEBHOOK_ID: self._webhook_id},
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="hassio_confirm",
            description_placeholders={"name": "Health Easy"},
        )
