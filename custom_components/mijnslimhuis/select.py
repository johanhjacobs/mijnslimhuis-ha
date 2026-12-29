"""Keuzes voor de dynamische stroomprijs, op het dashboard Systeem in te stellen."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MshConfigEntry, MshData
from .blokken import REGELS
from .const import (
    CHART_BOTH,
    CHART_BUY,
    CHART_SELL,
    CONF_BLOCK_RULE,
    CONF_PRICE_RESOLUTION,
    CONF_PRICE_START_CHART,
    CONF_PRICE_SUPPLIER,
    CONF_HOUSE_STYLE,
    CONF_PHASE_FUSE,
    DEFAULT_HOUSE_STYLE,
    DEFAULT_PHASE_FUSE,
    HOUSE_STYLES,
    PHASE_FUSES,
    DOMAIN,
    RES_HOUR,
    RES_QUARTER,
    SUPPLIER_OWN,
)
from .prices import PriceCoordinator
from .regel_entiteiten import voeg_toe

OWN_LABEL = "Eigen opslag"
UNIQUE_SUPPLIER = "msh_select_price_supplier"
UNIQUE_CHART = "msh_select_price_start_chart"
UNIQUE_RESOLUTION = "msh_select_price_resolution"
UNIQUE_BLOCK_RULE = "msh_select_block_rule"
UNIQUE_HOUSE = "msh_select_house_style"
UNIQUE_FUSE = "msh_select_phase_fuse"


def _set_option(hass: HomeAssistant, entry: ConfigEntry, key: str, value: str) -> None:
    """Optie opslaan zonder herladen (de opties-flow herlaadt wel; dit hoeft niet)."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, key: value})


class SupplierSelect(SelectEntity):
    """Leverancier: opslagen uit stroomtarieven.json, of "Eigen opslag" (in te vullen bij de opties)."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_supplier"
    _attr_icon = "mdi:domain"
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator) -> None:
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = UNIQUE_SUPPLIER
        self._attr_device_info = data.hub.device_info

    def _choices(self) -> dict[str, str]:
        """id -> naam; een gekozen leverancier die niet meer in de lijst staat blijft zichtbaar."""
        choices = {SUPPLIER_OWN: OWN_LABEL, **self._prices.catalog.catalog.choices()}
        chosen = self._entry.options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
        choices.setdefault(chosen, chosen)
        return choices

    @property
    def options(self) -> list[str]:
        return list(self._choices().values())

    @property
    def current_option(self) -> str | None:
        return self._choices().get(self._entry.options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN))

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._prices.async_add_listener(self.async_write_ha_state))

    async def async_select_option(self, option: str) -> None:
        supplier = next((k for k, v in self._choices().items() if v == option), SUPPLIER_OWN)
        self._prices.switch_supplier(supplier)          # bewaart en herstelt de ingevulde opslagen
        self.async_write_ha_state()


class StartChartSelect(SelectEntity):
    """Welke grafiek op Start staat: inkoop, verkoop of beide."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_start_chart"
    _attr_icon = "mdi:chart-line"
    _attr_should_poll = False
    _attr_options = [CHART_BUY, CHART_SELL, CHART_BOTH]

    def __init__(self, entry: ConfigEntry, data: MshData) -> None:
        self._entry = entry
        self._attr_unique_id = UNIQUE_CHART
        self._attr_device_info = data.hub.device_info

    @property
    def current_option(self) -> str | None:
        return self._entry.options.get(CONF_PRICE_START_CHART, CHART_BOTH)

    async def async_select_option(self, option: str) -> None:
        # Start wordt bij elk openen opnieuw opgebouwd en leest dan deze optie.
        _set_option(self.hass, self._entry, CONF_PRICE_START_CHART, option)
        self.async_write_ha_state()


class ResolutionSelect(SelectEntity):
    """Prijs per uur (uurgemiddelde) of per kwartier. Een leverancier kiezen of de tarieven invullen
    zet hem zoals die leverancier afrekent; daarna kiest de klant zelf."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_resolution"
    _attr_icon = "mdi:clock-time-four-outline"
    _attr_should_poll = False
    _attr_options = [RES_HOUR, RES_QUARTER]

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator) -> None:
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = UNIQUE_RESOLUTION
        self._attr_device_info = data.hub.device_info

    @property
    def current_option(self) -> str | None:
        return self._prices.tariffs().resolution

    async def async_added_to_hass(self) -> None:
        # leverancier gewisseld of tarieven ingevuld: keuze kan meeveranderen
        self.async_on_remove(self._prices.async_add_listener(self.async_write_ha_state))

    async def async_select_option(self, option: str) -> None:
        _set_option(self.hass, self._entry, CONF_PRICE_RESOLUTION, option)
        self._prices.async_update_listeners()
        self.async_write_ha_state()


class BlockRuleSelect(SelectEntity):
    """Hoe de groene en rode blokken gekozen worden. Elke regel houdt zijn eigen vaste blokken bij, dus wisselen
    toont de blokken van die regel en verschuift er geen."""

    _attr_has_entity_name = True
    _attr_translation_key = "block_rule"
    _attr_icon = "mdi:chart-bell-curve"
    _attr_should_poll = False
    _attr_options = list(REGELS)

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator) -> None:
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = UNIQUE_BLOCK_RULE
        self._attr_device_info = data.hub.device_info

    @property
    def current_option(self) -> str | None:
        return self._prices.block_rule

    async def async_select_option(self, option: str) -> None:
        _set_option(self.hass, self._entry, CONF_BLOCK_RULE, option)
        self._prices.async_update_listeners()
        self.async_write_ha_state()


class HouseStyleSelect(SelectEntity):
    """Welk huisje er in de energiestroom op Start staat."""

    _attr_has_entity_name = True
    _attr_translation_key = "house_style"
    _attr_icon = "mdi:home-variant-outline"
    _attr_should_poll = False
    _attr_options = HOUSE_STYLES

    def __init__(self, entry: ConfigEntry, data: MshData) -> None:
        self._entry = entry
        self._attr_unique_id = UNIQUE_HOUSE
        self._attr_device_info = data.hub.device_info

    @property
    def current_option(self) -> str | None:
        return self._entry.options.get(CONF_HOUSE_STYLE, DEFAULT_HOUSE_STYLE)

    async def async_select_option(self, option: str) -> None:
        # de Start-kaart leest de toestand van deze entiteit; herladen is niet nodig
        _set_option(self.hass, self._entry, CONF_HOUSE_STYLE, option)
        self.async_write_ha_state()


class PhaseFuseSelect(SelectEntity):
    """Zekering per fase: bepaalt wanneer een balk in het grafiekje Fases op Start vol is (en daarboven rood)."""

    _attr_has_entity_name = True
    _attr_translation_key = "phase_fuse"
    _attr_icon = "mdi:fuse"
    _attr_should_poll = False
    _attr_options = PHASE_FUSES

    def __init__(self, entry: ConfigEntry, data: MshData) -> None:
        self._entry = entry
        self._attr_unique_id = UNIQUE_FUSE
        self._attr_device_info = data.hub.device_info

    @property
    def current_option(self) -> str | None:
        return self._entry.options.get(CONF_PHASE_FUSE, DEFAULT_PHASE_FUSE)

    async def async_select_option(self, option: str) -> None:
        _set_option(self.hass, self._entry, CONF_PHASE_FUSE, option)
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    async_add_entities([HouseStyleSelect(entry, data), PhaseFuseSelect(entry, data)])
    voeg_toe("select", data.regelaar, data.hub, async_add_entities)
    if data.prices is not None:
        async_add_entities([StartChartSelect(entry, data), BlockRuleSelect(entry, data, data.prices)])
    weg = [] if data.prices else [UNIQUE_CHART, UNIQUE_BLOCK_RULE]
    if data.prices is not None and data.contracten.eenvoudig:
        async_add_entities([SupplierSelect(entry, data, data.prices), ResolutionSelect(entry, data, data.prices)])
    else:                                           # Kosten aan: de leverancier staat in het stroomcontract
        weg += [UNIQUE_SUPPLIER, UNIQUE_RESOLUTION]
    reg = er.async_get(hass)
    for uid in weg:
        if (eid := reg.async_get_entity_id("select", DOMAIN, uid)) is not None:
            reg.async_remove(eid)
