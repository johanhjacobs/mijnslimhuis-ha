"""Knoppen voor de klant (gebruiker "familie") en voor tijdelijke toegang."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MshConfigEntry, MshData
from .const import CONF_PRICE_SUPPLIER, DOMAIN, NOTIFY_BACKUP, SUPPLIER_OWN
from .prices import PriceCoordinator, local_today
from .regel_entiteiten import voeg_toe
from .updates import is_busy

_LOGGER = logging.getLogger(__name__)


def _ensure_not_busy(data: MshData) -> None:
    if is_busy(data.hub.collect_updates(), data.updater.busy or data.updater.running):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="updates_busy")


@dataclass(frozen=True, kw_only=True)
class MshButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[HomeAssistant, MshData], Awaitable[None]]
    admin_only: bool = False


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
    MshButtonDescription(key="backup", translation_key="backup", icon="mdi:content-save", press_fn=_backup, admin_only=True),
    MshButtonDescription(key="updates_now", translation_key="updates_now", icon="mdi:download", press_fn=_updates_now),
    MshButtonDescription(key="reboot", translation_key="reboot", icon="mdi:restart", press_fn=_reboot, admin_only=True),
    MshButtonDescription(key="shutdown", translation_key="shutdown", icon="mdi:power", press_fn=_shutdown, admin_only=True),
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
        if self.entity_description.admin_only:
            await self._ensure_admin()
        await self.entity_description.press_fn(self.hass, self._data)

    async def _ensure_admin(self) -> None:
        """Een gewone gebruiker (familie) mag dit niet. Zonder gebruiker is het een automatisering: die maakt alleen een beheerder."""
        user_id = self._context.user_id if self._context else None
        if user_id is None:
            return
        user = await self.hass.auth.async_get_user(user_id)
        if user is None or not user.is_admin:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="admin_only")


NOTIFY_TARIFFS = "msh_stroomtarieven"


class TariffsButton(ButtonEntity):
    """Stroomtarieven nu ophalen bij mijnslimhuis.nl; de naam toont de peildatum."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:cloud-download-outline"
    # Alleen voor beheer (apparaatpagina van de integratie), niet op de klantdashboards.
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, data: MshData, prices: PriceCoordinator) -> None:
        self._data = data
        self._prices = prices
        self._attr_unique_id = "msh_button_tariffs_refresh"
        self._attr_device_info = data.hub.device_info
        self.entity_id = "button.mijn_slim_huis_stroomtarieven_ophalen"   # vast, los van de wisselende naam

    @property
    def name(self) -> str:
        peil = self._prices.catalog.catalog.peildatum
        when = peil.strftime("%d-%m-%Y") if peil else "nog niet opgehaald"
        return f"Dynamische prijzen ophalen bij mijnslimhuis.nl, peildatum {when}"

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        cat = self._prices.catalog.catalog
        return {"peildatum": cat.peildatum.isoformat() if cat.peildatum else None, "bijgewerkt": cat.bijgewerkt}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._prices.async_add_listener(self.async_write_ha_state))

    async def async_press(self) -> None:
        if not await self._prices.catalog.async_refresh(local_today(), force=True):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="tariffs_unreachable")
        if self._data.contracten.eenvoudig:
            self._prices.apply_catalog(everything=True)                # opslagen van de gekozen leverancier invullen
        await self._prices.async_refresh()                             # Kosten aan: neemt nieuwe tarieven over in het contract
        self.async_write_ha_state()
        peil = self._prices.catalog.catalog.peildatum
        persistent_notification.async_create(
            self.hass,
            "De stroomtarieven van Mijn Slim Huis zijn opgehaald"
            + (f" (peildatum {peil.strftime('%d-%m-%Y')})." if peil else "."),
            "Stroomprijzen", NOTIFY_TARIFFS,
        )


class TariffsFillButton(ButtonEntity):
    """Voor de klant: de nieuwste tarieven ophalen bij mijnslimhuis.nl en de opslagen van de gekozen leverancier
    invullen. Overschrijft eigen getallen; daarna volgen ze weer automatisch nieuwe tarieven, tot de klant ze opnieuw
    aanpast. Staat Kosten aan, dan zit deze knop in het formulier van het stroomcontract."""

    _attr_has_entity_name = True
    _attr_name = "Tarieven van Mijn Slim Huis invullen"
    _attr_icon = "mdi:auto-fix"

    def __init__(self, data: MshData, prices: PriceCoordinator) -> None:
        self._prices = prices
        self._attr_unique_id = "msh_button_tariffs_fill"
        self._attr_device_info = data.hub.device_info

    async def async_press(self) -> None:
        entry = self._prices.config_entry
        await self._prices.catalog.async_refresh(local_today(), force=True)      # lukt dat niet: de laatst bekende
        supplier = entry.options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
        if supplier == SUPPLIER_OWN or not self._prices.catalog.catalog.supplier(supplier, local_today()):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="tariffs_no_supplier")
        self._prices.apply_catalog(everything=True)
        await self._prices.async_refresh()


class BlocksResetButton(ButtonEntity):
    """Beheer/test: het hele blokschema (goedkoopste en duurste uren) vergeten en opnieuw plannen."""

    _attr_has_entity_name = True
    _attr_name = "Blokschema opnieuw plannen"
    _attr_icon = "mdi:calendar-refresh"

    def __init__(self, data: MshData, prices: PriceCoordinator) -> None:
        self._prices = prices
        self._attr_unique_id = "msh_button_blocks_reset"
        self._attr_device_info = data.hub.device_info

    async def async_press(self) -> None:
        await self._prices.async_reset_blocks()


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    async_add_entities(MshButton(data, d) for d in BUTTONS)
    voeg_toe("button", data.regelaar, data.hub, async_add_entities)
    if data.prices is not None:
        async_add_entities([TariffsButton(data, data.prices), BlocksResetButton(data, data.prices)])
    weg = [] if data.prices else ["msh_button_tariffs_refresh", "msh_button_blocks_reset"]
    if data.prices is not None and data.contracten.eenvoudig:
        async_add_entities([TariffsFillButton(data, data.prices)])
    else:                               # Kosten aan: invullen kan in het stroomcontract
        weg.append("msh_button_tariffs_fill")
    reg = er.async_get(hass)
    for uid in weg:
        if (eid := reg.async_get_entity_id("button", DOMAIN, uid)) is not None:
            reg.async_remove(eid)
