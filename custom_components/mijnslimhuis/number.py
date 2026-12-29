"""Eigen opslag en btw voor de dynamische stroomprijs, op het dashboard Systeem in te stellen.

De klant kan niet bij Instellingen, dus alles wat in de opties staat, staat hier ook.
Opslagen worden opgeslagen in EUR/kWh (zoals in de opties) en getoond in ct/kWh.
"""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MshConfigEntry, MshData
from .const import (
    SIGNAL_SOLAR_THRESHOLD,
    CONF_SOLAR_THRESHOLD,
    DEFAULT_SOLAR_THRESHOLD,
    CONF_PRICE_MARKUP,
    CONF_PRICE_MARKUP_SELL,
    CONF_PRICE_VAT,
    DEFAULT_PRICE_MARKUP,
    DEFAULT_PRICE_MARKUP_SELL,
    DEFAULT_PRICE_VAT,
    DOMAIN,
)
from .laad_entiteiten import voeg_advies_toe
from .prices import PriceCoordinator
from .regel_entiteiten import voeg_toe


@dataclass(frozen=True, kw_only=True)
class PriceNumberDescription(NumberEntityDescription):
    option: str
    catalog_key: str            # standaardwaarde uit stroomtarieven.json
    fallback: float
    factor: float               # opgeslagen waarde x factor = getoonde waarde


NUMBERS = (
    PriceNumberDescription(
        key="price_markup", translation_key="price_markup", option=CONF_PRICE_MARKUP,
        catalog_key="inkoopopslag", fallback=DEFAULT_PRICE_MARKUP, factor=100,
        native_min_value=-50, native_max_value=50, native_step=0.01,
        native_unit_of_measurement="ct/kWh", mode=NumberMode.BOX, icon="mdi:cash-plus",
    ),
    PriceNumberDescription(
        key="price_markup_sell", translation_key="price_markup_sell", option=CONF_PRICE_MARKUP_SELL,
        catalog_key="terugleveropslag", fallback=DEFAULT_PRICE_MARKUP_SELL, factor=100,
        native_min_value=-50, native_max_value=50, native_step=0.01,
        native_unit_of_measurement="ct/kWh", mode=NumberMode.BOX, icon="mdi:cash-minus",
    ),
    PriceNumberDescription(
        key="price_vat", translation_key="price_vat", option=CONF_PRICE_VAT,
        catalog_key="btw", fallback=DEFAULT_PRICE_VAT, factor=1,
        native_min_value=0, native_max_value=100, native_step=0.1,
        native_unit_of_measurement="%", mode=NumberMode.BOX, icon="mdi:percent",
    ),
)


class PriceNumber(NumberEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: PriceNumberDescription

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator,
                 description: PriceNumberDescription) -> None:
        self.entity_description = description
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = f"msh_number_{description.key}"
        self._attr_device_info = data.hub.device_info

    @property
    def native_value(self) -> float:
        d = self.entity_description
        t = self._prices.tariffs()
        value = {CONF_PRICE_MARKUP: t.markup_buy, CONF_PRICE_MARKUP_SELL: t.markup_sell, CONF_PRICE_VAT: t.vat}[d.option]
        return round(float(value) * d.factor, 4)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._prices.async_add_listener(self.async_write_ha_state))

    async def async_set_native_value(self, value: float) -> None:
        d = self.entity_description
        stored = round(value / d.factor, 6)
        self.hass.config_entries.async_update_entry(self._entry, options={**self._entry.options, d.option: stored})
        self._prices.async_update_listeners()           # prijssensoren rekenen meteen opnieuw
        self.async_write_ha_state()


class SolarThresholdNumber(NumberEntity):
    """Vanaf hoeveel watt verwachte zonnestroom de blokkenkaart een gele balk "Zon" toont."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_name = "Zon-drempel"
    _attr_icon = "mdi:solar-power-variant"
    _attr_native_min_value = 0
    _attr_native_max_value = 50000
    _attr_native_step = 100
    _attr_native_unit_of_measurement = "W"
    _attr_mode = NumberMode.BOX

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator) -> None:
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = "msh_number_solar_threshold"
        self._attr_device_info = data.hub.device_info

    @property
    def native_value(self) -> float:
        return float(self._entry.options.get(CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD))

    async def async_set_native_value(self, value: float) -> None:
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, CONF_SOLAR_THRESHOLD: value})
        self._prices.async_update_listeners()
        async_dispatcher_send(self.hass, SIGNAL_SOLAR_THRESHOLD)   # de zon-sensor rekent meteen opnieuw
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    voeg_toe("number", data.regelaar, data.hub, async_add_entities)
    voeg_advies_toe(hass, "number", data.laadadvies, async_add_entities)
    if data.prices is not None:
        async_add_entities([SolarThresholdNumber(entry, data, data.prices)])
    weg = [] if data.prices else ["solar_threshold"]
    if data.prices is not None and data.contracten.eenvoudig:
        async_add_entities(PriceNumber(entry, data, data.prices, d) for d in NUMBERS)
    else:                                           # Kosten aan: de opslagen staan in het stroomcontract
        weg += [d.key for d in NUMBERS]
    reg = er.async_get(hass)
    for key in weg:
        if (eid := reg.async_get_entity_id("number", DOMAIN, f"msh_number_{key}")) is not None:
            reg.async_remove(eid)
