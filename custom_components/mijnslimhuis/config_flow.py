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
    CONF_PRICE_AUTO,
    CONF_PRICE_FILLED,
    CONF_PRICE_MARKUP,
    CONF_PRICE_MARKUP_SELL,
    CONF_PRICE_RESOLUTION,
    CONF_PRICE_START_CHART,
    CONF_PRICE_SUPPLIER,
    CONF_PRICE_VAT,
    CONF_PRICE_VAT_SELL,
    CONF_SHOW_HOUSE_POWER,
    CONF_TUNNEL_EXTERNAL_CHECK,
    DEFAULT_ADMIN_USER,
    DEFAULT_PRICE_MARKUP,
    DEFAULT_PRICE_MARKUP_SELL,
    DEFAULT_PRICE_VAT,
    DEFAULT_PRICE_VAT_SELL,
    DOMAIN,
    RES_HOUR,
    RES_QUARTER,
    STROOMTARIEVEN_PAGE,
    SUPPLIER_OWN,
)
from .prices import local_today
from .regel_flow import SlimApparaatFlow
from .regelaar import SUBENTRY
from .tarieven import Catalog, CatalogManager, catalog_values, supplier_resolution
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


def _eur(minimum: float) -> selector.NumberSelector:
    return selector.NumberSelector(selector.NumberSelectorConfig(
        min=minimum, max=1, step="any", mode=selector.NumberSelectorMode.BOX, unit_of_measurement="€/kWh"))


def _price_schema(defaults: dict[str, Any], catalog: Catalog) -> vol.Schema:
    """Stap 2: leverancier, grafiek op Start, opslagen en btw. Standaardwaarden uit mijnslimhuis.nl."""
    suppliers = [selector.SelectOptionDict(value=SUPPLIER_OWN, label="Zelf invullen (hieronder)")] + [
        selector.SelectOptionDict(value=i, label=n) for i, n in catalog.choices().items()
    ]
    chosen = defaults.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
    if chosen not in {o["value"] for o in suppliers}:
        chosen = SUPPLIER_OWN
    return vol.Schema(
        {
            vol.Optional(CONF_PRICE_START_CHART, default=defaults.get(CONF_PRICE_START_CHART, CHART_BOTH)):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=[CHART_BUY, CHART_SELL, CHART_BOTH], translation_key=CONF_PRICE_START_CHART,
                    mode=selector.SelectSelectorMode.LIST)),
            vol.Optional(CONF_PRICE_SUPPLIER, default=chosen): selector.SelectSelector(
                selector.SelectSelectorConfig(options=suppliers, mode=selector.SelectSelectorMode.DROPDOWN)),
            vol.Optional(CONF_PRICE_RESOLUTION, default=defaults.get(CONF_PRICE_RESOLUTION) if defaults.get(
                CONF_PRICE_RESOLUTION) in (RES_HOUR, RES_QUARTER) else supplier_resolution(catalog, chosen, local_today())):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=[RES_HOUR, RES_QUARTER], translation_key=CONF_PRICE_RESOLUTION,
                    mode=selector.SelectSelectorMode.LIST)),
            vol.Optional(CONF_PRICE_MARKUP, default=defaults.get(
                CONF_PRICE_MARKUP, catalog.default("inkoopopslag", DEFAULT_PRICE_MARKUP))): _eur(-1),
            vol.Optional(CONF_PRICE_MARKUP_SELL, default=defaults.get(
                CONF_PRICE_MARKUP_SELL, catalog.default("terugleveropslag", DEFAULT_PRICE_MARKUP_SELL))): _eur(-1),
            vol.Optional(CONF_PRICE_VAT_SELL, default=defaults.get(
                CONF_PRICE_VAT_SELL, catalog.default("btw_teruglevering", DEFAULT_PRICE_VAT_SELL))):
                selector.BooleanSelector(),
            vol.Optional(CONF_PRICE_VAT, default=defaults.get(CONF_PRICE_VAT, catalog.default("btw", DEFAULT_PRICE_VAT))):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=0, max=100, step=0.1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="%")),
        }
    )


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

    async def _catalog(self) -> Catalog:
        """De tarieven van mijnslimhuis.nl: van de draaiende integratie, of nu even ophalen."""
        data = getattr(self.config_entry, "runtime_data", None)
        manager = data.prices.catalog if data is not None and getattr(data, "prices", None) else None
        if manager is None:
            manager = CatalogManager(self.hass)
            await manager.async_load()
        await manager.async_refresh(local_today())
        return manager.catalog

    async def async_step_prices(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            options = {**self._options, **user_input}
            if options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN) != SUPPLIER_OWN:
                # leverancier gekozen: diens opslagen overnemen (aanpassen kan daarna op Systeem)
                values = catalog_values(await self._catalog(), options[CONF_PRICE_SUPPLIER], local_today())
                auto = dict(options.get(CONF_PRICE_AUTO) or {}) | {options[CONF_PRICE_SUPPLIER]: values}
                options |= {**values, CONF_PRICE_FILLED: True, CONF_PRICE_AUTO: auto}
            return self.async_create_entry(data=options)
        return self.async_show_form(
            step_id="prices", data_schema=_price_schema(self._options, await self._catalog()), last_step=True,
            description_placeholders={"tarieven_url": STROOMTARIEVEN_PAGE},
        )
