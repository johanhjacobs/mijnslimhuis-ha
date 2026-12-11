"""Schakelaar: mag Mijn Slim Huis op afstand beheren (vaste toegang)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import MshConfigEntry, MshData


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


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(
        [RemoteAccessSwitch(entry.runtime_data), AutoUpdateSwitch(entry.runtime_data), ShowAdminFieldsSwitch(entry.runtime_data)]
    )
