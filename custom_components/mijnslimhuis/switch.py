"""Schakelaars: beheer op afstand, automatisch bijwerken, beheervelden, huisverbruik en dynamische stroomprijzen."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import MshConfigEntry, MshData
from .const import CONF_AUTO_TARIFFS, CONF_COSTS, CONF_DYNAMIC_PRICE, CONF_KIOSK, CONF_PRICE_VAT_SELL, CONF_SHOW_HOUSE_POWER, CONF_SMART_RULES, DOMAIN
from .prices import PriceCoordinator
from .regel_entiteiten import voeg_toe

UNIQUE_VAT_SELL = "msh_switch_price_vat_sell"
UNIQUE_SECOND_CHOICE = "msh_switch_block_second_choice"      # bestond t/m 0.23.31b6; ruimen we op


class RemoteAccessSwitch(SwitchEntity):
    """Staat alleen "aan" bij vaste toegang; tijdelijke toegang heeft eigen knoppen."""

    _attr_has_entity_name = True
    _attr_translation_key = "remote_access"
    _attr_icon = "mdi:account-wrench"
    _attr_should_poll = False

    def __init__(self, data: MshData) -> None:
        self._access = data.access
        self._attr_unique_id = "msh_switch_remote_access"
        self._attr_device_info = data.hub.device_info

    @property
    def is_on(self) -> bool:
        return self._access.remote_allowed

    @property
    def available(self) -> bool:
        return self._access.user_found

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._access.async_add_listener(self.async_write_ha_state))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._access.async_set_remote_allowed(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._access.async_set_remote_allowed(False)


class AutoUpdateSwitch(SwitchEntity):
    """'s Nachts automatisch bijwerken (03:30) en zo nodig herstarten (04:30). Standaard uit."""

    _attr_has_entity_name = True
    _attr_translation_key = "auto_updates"
    _attr_icon = "mdi:update"
    _attr_should_poll = False

    def __init__(self, data: MshData) -> None:
        self._updater = data.updater
        self._attr_unique_id = "msh_switch_auto_updates"
        self._attr_device_info = data.hub.device_info

    @property
    def is_on(self) -> bool:
        return self._updater.auto

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._updater.async_add_listener(self.async_write_ha_state))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._updater.async_set_auto(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._updater.async_set_auto(False)


class ShowAdminFieldsSwitch(RestoreEntity, SwitchEntity):
    """Toont de beheervelden op het dashboard Systeem ook aan andere gebruikers (bv. de familie)."""

    _attr_has_entity_name = True
    _attr_translation_key = "show_admin_fields"
    _attr_icon = "mdi:eye-settings"
    _attr_should_poll = False

    def __init__(self, data: MshData) -> None:
        self._attr_unique_id = "msh_switch_show_admin_fields"
        self._attr_device_info = data.hub.device_info
        self._attr_is_on = False

    async def async_added_to_hass(self) -> None:
        if (last := await self.async_get_last_state()) is not None:
            self._attr_is_on = last.state == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class ColourBlindSwitch(ShowAdminFieldsSwitch):
    """Kleurenblind-vriendelijke kleuren (Okabe-Ito) in de prijsgrafieken en blokken. Voor iedereen, standaard uit;
    de dashboards lezen de stand bij het openen."""

    _attr_translation_key = "colourblind"
    _attr_icon = "mdi:palette-swatch-variant"

    def __init__(self, data: MshData) -> None:
        super().__init__(data)
        self._attr_unique_id = "msh_switch_colourblind"


class FestiveSwitch(ShowAdminFieldsSwitch):
    """Feestelijk: seizoensversiering in de energiestroom op Start (eerst Sinterklaas). Voor iedereen op
    Systeem, standaard uit; de kaart bepaalt zelf aan de hand van de datum wat er te zien is."""

    _attr_translation_key = "festive"
    _attr_icon = "mdi:party-popper"

    def __init__(self, data: MshData) -> None:
        super().__init__(data)
        self._attr_unique_id = "msh_switch_festive"


class Battery24hSwitch(ShowAdminFieldsSwitch):
    """Laden en ontladen van de batterij in de grafiek Afgelopen 24 uur op Start. Voor iedereen op Systeem,
    standaard uit; Systeem toont het vinkje alleen als er een batterij is."""

    _attr_translation_key = "show_battery_24h"
    _attr_icon = "mdi:home-battery"

    def __init__(self, data: MshData) -> None:
        super().__init__(data)
        self._attr_unique_id = "msh_switch_show_battery_24h"


class PhasesSwitch(ShowAdminFieldsSwitch):
    """Grafiekje onderaan Start met inkoop en verkoop per fase (L1, L2, L3). Beheerveld op Systeem, standaard uit."""

    _attr_translation_key = "show_phases"
    _attr_icon = "mdi:chart-bar"

    def __init__(self, data: MshData) -> None:
        super().__init__(data)
        self._attr_unique_id = "msh_switch_show_phases"


class OptionSwitch(SwitchEntity):
    """Zet een optie van de integratie aan/uit en laadt de integratie opnieuw (zoals de opties-flow)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, data: MshData, key: str, default: bool, icon: str) -> None:
        self._entry = entry
        self._key = key
        self._default = default
        self._attr_translation_key = key
        self._attr_icon = icon
        self._attr_unique_id = f"msh_switch_{key}"
        self._attr_device_info = data.hub.device_info

    @property
    def is_on(self) -> bool:
        return bool(self._entry.options.get(self._key, self._default))

    async def _set(self, on: bool) -> None:
        if on == self.is_on:
            return
        self.hass.config_entries.async_update_entry(self._entry, options={**self._entry.options, self._key: on})
        self.async_write_ha_state()
        # Sensoren, knoppen, keuzes en dashboards komen of gaan bij het herladen.
        self.hass.config_entries.async_schedule_reload(self._entry.entry_id)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class VatSellSwitch(SwitchEntity):
    """Btw ook over de beursprijs bij teruglevering (bij eigen opslag). Geen herladen nodig."""

    _attr_has_entity_name = True
    _attr_translation_key = "price_vat_sell"
    _attr_icon = "mdi:percent-circle"
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, data: MshData, prices: PriceCoordinator) -> None:
        self._entry = entry
        self._prices = prices
        self._attr_unique_id = UNIQUE_VAT_SELL
        self._attr_device_info = data.hub.device_info

    @property
    def is_on(self) -> bool:
        return self._prices.tariffs().vat_sell

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._prices.async_add_listener(self.async_write_ha_state))

    async def _set(self, on: bool) -> None:
        self.hass.config_entries.async_update_entry(self._entry, options={**self._entry.options, CONF_PRICE_VAT_SELL: on})
        self._prices.async_update_listeners()
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        [RemoteAccessSwitch(entry.runtime_data), AutoUpdateSwitch(entry.runtime_data), ShowAdminFieldsSwitch(entry.runtime_data),
         ColourBlindSwitch(entry.runtime_data), FestiveSwitch(entry.runtime_data), PhasesSwitch(entry.runtime_data),
         Battery24hSwitch(entry.runtime_data),
         OptionSwitch(entry, entry.runtime_data, CONF_SHOW_HOUSE_POWER, True, "mdi:home-lightning-bolt"),
         OptionSwitch(entry, entry.runtime_data, CONF_DYNAMIC_PRICE, False, "mdi:cash-clock"),
         OptionSwitch(entry, entry.runtime_data, CONF_SMART_RULES, False, "mdi:auto-mode"),
         OptionSwitch(entry, entry.runtime_data, CONF_COSTS, False, "mdi:currency-eur"),
         OptionSwitch(entry, entry.runtime_data, CONF_AUTO_TARIFFS, True, "mdi:cloud-sync-outline"),
         OptionSwitch(entry, entry.runtime_data, CONF_KIOSK, False, "mdi:tablet-dashboard")]
    )
    data = entry.runtime_data
    voeg_toe("switch", data.regelaar, data.hub, async_add_entities)
    registry = er.async_get(hass)
    eenvoudig = data.prices is not None and data.contracten.eenvoudig        # Kosten aan: de btw staat in het stroomcontract
    for uid in (UNIQUE_SECOND_CHOICE,) if eenvoudig else (UNIQUE_SECOND_CHOICE, UNIQUE_VAT_SELL):
        if (eid := registry.async_get_entity_id("switch", DOMAIN, uid)) is not None:
            registry.async_remove(eid)
    if eenvoudig:
        async_add_entities([VatSellSwitch(entry, data, data.prices)])
