"""Config flow: één stap, alles is optioneel."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_ADMIN_USER,
    CONF_BATTERY_SOC,
    CONF_SHOW_HOUSE_POWER,
    CONF_SOLAR_ENERGY,
    CONF_SOLAR_POWER,
    CONF_TUNNEL_EXTERNAL_CHECK,
    DEFAULT_ADMIN_USER,
    DOMAIN,
)


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    def pick(device_class: str) -> selector.EntitySelector:
        return selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class=[device_class], multiple=True)
        )

    return vol.Schema(
        {
            vol.Optional(CONF_SOLAR_ENERGY, default=defaults.get(CONF_SOLAR_ENERGY, [])): pick("energy"),
            vol.Optional(CONF_SOLAR_POWER, default=defaults.get(CONF_SOLAR_POWER, [])): pick("power"),
            vol.Optional(CONF_SHOW_HOUSE_POWER, default=defaults.get(CONF_SHOW_HOUSE_POWER, True)): selector.BooleanSelector(),
            vol.Optional(CONF_BATTERY_SOC, default=defaults.get(CONF_BATTERY_SOC, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class=["battery"], multiple=True)
            ),
            vol.Optional(CONF_ADMIN_USER, default=defaults.get(CONF_ADMIN_USER, DEFAULT_ADMIN_USER)): selector.TextSelector(),
            vol.Optional(
                CONF_TUNNEL_EXTERNAL_CHECK, default=defaults.get(CONF_TUNNEL_EXTERNAL_CHECK, False)
            ): selector.BooleanSelector(),
        }
    )


class MijnSlimHuisConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="Mijn Slim Huis", data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlowWithReload:  # noqa: ANN001
        return MijnSlimHuisOptionsFlow()


class MijnSlimHuisOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(step_id="init", data_schema=_schema(dict(self.config_entry.options)))
