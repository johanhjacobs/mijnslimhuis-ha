"""Knoppen voor de klant (gebruiker "familie") en voor tijdelijke toegang."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MshConfigEntry, MshData
from .const import DOMAIN, NOTIFY_BACKUP
from .updates import is_busy

_LOGGER = logging.getLogger(__name__)


def _ensure_not_busy(data: MshData) -> None:
    if is_busy(data.hub.collect_updates(), data.updater.busy or data.updater.running):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="updates_busy")


@dataclass(frozen=True, kw_only=True)
class MshButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[HomeAssistant, MshData], Awaitable[None]]


async def _backup(hass: HomeAssistant, data: MshData) -> None:
    entry = data.coordinator.config_entry
    started = dt_util.utcnow()

    async def run() -> None:
        persistent_notification.async_create(hass, "Backup wordt gemaakt…", "Backup", NOTIFY_BACKUP)
        try:
            await hass.services.async_call("backup", "create_automatic", blocking=True)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Backup maken mislukt")
        await data.coordinator.async_refresh()
        last = data.coordinator.data.get("last_backup")
        if last is not None and last >= started:
            text = f"Backup klaar ({dt_util.as_local(last).strftime('%d-%m %H:%M')})."
        else:
            text = "Backup is niet gelukt. Neem contact op met Mijn Slim Huis."
        persistent_notification.async_create(hass, text, "Backup", NOTIFY_BACKUP)

    entry.async_create_background_task(hass, run(), "mijnslimhuis_backup")


async def _reboot(hass: HomeAssistant, data: MshData) -> None:
    _ensure_not_busy(data)
    await hass.services.async_call("hassio", "host_reboot", blocking=False)


async def _shutdown(hass: HomeAssistant, data: MshData) -> None:
    _ensure_not_busy(data)
    await hass.services.async_call("hassio", "host_shutdown", blocking=False)


async def _updates_now(hass: HomeAssistant, data: MshData) -> None:
    if data.updater.busy or data.updater.running:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="updates_busy")
    data.updater.async_start_now()


async def _temp_start(hass: HomeAssistant, data: MshData) -> None:
    await data.access.async_start_temporary()


async def _temp_stop(hass: HomeAssistant, data: MshData) -> None:
    await data.access.async_stop_temporary()


BUTTONS: tuple[MshButtonDescription, ...] = (
    MshButtonDescription(key="backup", translation_key="backup", icon="mdi:content-save", press_fn=_backup),
    MshButtonDescription(key="updates_now", translation_key="updates_now", icon="mdi:download", press_fn=_updates_now),
    MshButtonDescription(key="reboot", translation_key="reboot", icon="mdi:restart", press_fn=_reboot),
    MshButtonDescription(key="shutdown", translation_key="shutdown", icon="mdi:power", press_fn=_shutdown),
    MshButtonDescription(
        key="temp_access_start", translation_key="temp_access_start", icon="mdi:account-clock", press_fn=_temp_start
    ),
    MshButtonDescription(
        key="temp_access_stop", translation_key="temp_access_stop", icon="mdi:account-cancel", press_fn=_temp_stop
    ),
)


class MshButton(ButtonEntity):
    entity_description: MshButtonDescription
    _attr_has_entity_name = True

    def __init__(self, data: MshData, description: MshButtonDescription) -> None:
        self.entity_description = description
        self._data = data
        self._attr_unique_id = f"msh_button_{description.key}"
        self._attr_device_info = data.hub.device_info

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.hass, self._data)


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(MshButton(entry.runtime_data, d) for d in BUTTONS)
