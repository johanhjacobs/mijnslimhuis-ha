"""Config flow: één stap, alles is optioneel. In de opties een tweede stap voor de stroomprijs."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry, ConfigFlow, ConfigFlowResult, ConfigSubentryFlow, OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .accu_flow import ThuisbatterijFlow
from .accusturing import SUBENTRY as SUBENTRY_ACCU
from .const import (
    CHART_BOTH,
    CHART_BUY,
    CHART_SELL,
    CONF_ADMIN_USER,
    CONF_DYNAMIC_PRICE,
    CONF_PRICE_START_CHART,
    CONF_SHOW_HOUSE_POWER,
    CONF_TUNNEL_EXTERNAL_CHECK,
    DEFAULT_ADMIN_USER,
    DOMAIN,
    STROOMTARIEVEN_PAGE,
)
from .regel_flow import SlimApparaatFlow
from .regelaar import SUBENTRY
from .verbruiker_flow import VerbruikerFlow
from .verbruikers import SUBENTRY as SUBENTRY_VERBRUIKER


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_SHOW_HOUSE_POWER, default=defaults.get(CONF_SHOW_HOUSE_POWER, True)): selector.BooleanSelector(),
            vol.Optional(CONF_ADMIN_USER, default=defaults.get(CONF_ADMIN_USER, DEFAULT_ADMIN_USER)): selector.TextSelector(),
            vol.Optional(
                CONF_TUNNEL_EXTERNAL_CHECK, default=defaults.get(CONF_TUNNEL_EXTERNAL_CHECK, False)
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_DYNAMIC_PRICE, default=defaults.get(CONF_DYNAMIC_PRICE, False)
            ): selector.BooleanSelector(),
        }
    )


def _price_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Stap 2: de grafiek op Start. Leverancier en opslagen staan in het stroomcontract, op dashboard Systeem."""
    return vol.Schema({
        vol.Optional(CONF_PRICE_START_CHART, default=defaults.get(CONF_PRICE_START_CHART, CHART_BOTH)):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=[CHART_BUY, CHART_SELL, CHART_BOTH], translation_key=CONF_PRICE_START_CHART,
                mode=selector.SelectSelectorMode.LIST)),
    })


class MijnSlimHuisConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            # De stroomprijs stel je daarna in bij de opties (daar staat de tweede stap).
            return self.async_create_entry(title="Mijn Slim Huis", data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlowWithReload:  # noqa: ANN001
        return MijnSlimHuisOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY: SlimApparaatFlow, SUBENTRY_ACCU: ThuisbatterijFlow, SUBENTRY_VERBRUIKER: VerbruikerFlow}


class MijnSlimHuisOptionsFlow(OptionsFlowWithReload):
    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._options = {**self.config_entry.options, **user_input}
            if user_input.get(CONF_DYNAMIC_PRICE):
                return await self.async_step_prices()
            return self.async_create_entry(data=self._options)
        return self.async_show_form(step_id="init", data_schema=_schema(dict(self.config_entry.options)))

    async def async_step_prices(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={**self._options, **user_input})
        return self.async_show_form(
            step_id="prices", data_schema=_price_schema(self._options), last_step=True,
            description_placeholders={"tarieven_url": STROOMTARIEVEN_PAGE},
        )
