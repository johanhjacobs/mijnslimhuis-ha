"""Zon-drempel, en de getallen van slimme regels en het laadadvies."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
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
    DOMAIN,
)
from .laad_entiteiten import voeg_advies_toe
from .prices import PriceCoordinator
from .regel_entiteiten import voeg_toe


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
    reg = er.async_get(hass)                        # uit het register: opslagen en btw staan nu in het stroomcontract
    for key in ("price_markup", "price_markup_sell", "price_vat", *(() if data.prices else ("solar_threshold",))):
        if (eid := reg.async_get_entity_id("number", DOMAIN, f"msh_number_{key}")) is not None:
            reg.async_remove(eid)
