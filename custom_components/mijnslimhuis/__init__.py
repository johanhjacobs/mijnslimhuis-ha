"""Mijn Slim Huis: standaardinrichting voor klant-installaties."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.auth import EVENT_USER_ADDED
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.loader import async_get_integration

from .const import CONF_DYNAMIC_PRICE, DOMAIN
from .access import AccessManager
from .coordinator import SystemCoordinator
from .energy_link import async_link_energy_dashboard, async_repair_energy_dashboard
from .dashboards import async_remove_dashboards, async_setup_dashboards
from .hub import MshHub
from .nordpool import async_setup_nordpool
from .prices import PriceCoordinator
from .sidebar import async_apply_default_sidebar, async_setup_sidebar_ws
from .updater import UpdateManager
from .weer import async_setup_hourly_weather

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]


@dataclass
class MshData:
    hub: MshHub
    coordinator: SystemCoordinator
    access: AccessManager
    updater: UpdateManager
    prices: PriceCoordinator | None = None


type MshConfigEntry = ConfigEntry[MshData]


async def async_setup_entry(hass: HomeAssistant, entry: MshConfigEntry) -> bool:
    integration = await async_get_integration(hass, DOMAIN)
    hub = MshHub(hass, entry, str(integration.version))
    await hub.async_load_solar_signs()
    await hub.async_load_energy()
    coordinator = SystemCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    access = AccessManager(hass, entry)
    await access.async_start()
    entry.async_on_unload(access.async_stop)
    updater = UpdateManager(
        hass, entry, hub.collect_updates, lambda: bool((coordinator.data or {}).get("restart_required"))
    )
    await updater.async_start()
    prices: PriceCoordinator | None = None
    if entry.options.get(CONF_DYNAMIC_PRICE):
        prices = PriceCoordinator(hass, entry)
        await prices.async_setup()
        # Geen first_refresh: ontbreekt Nord Pool even, dan moet de rest gewoon starten.
        await prices.async_refresh()
    entry.runtime_data = MshData(hub, coordinator, access, updater, prices)

    @callback
    def _registry_changed(_event: Event) -> None:
        """P1-meter of zon-label erbij/weg: opnieuw laden als de bronnen veranderen."""
        if hub.resolve() != hub.sources:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _registry_changed))
    async def _check_batteries(_now: datetime) -> None:
        """Batterij of zonnepaneel erbij of weg in het Energiedashboard: opnieuw laden. Verwijzingen naar
        sensoren die niet meer bestaan (oud package) eerst herstellen."""
        await async_repair_energy_dashboard(hass)
        if await hub.async_load_energy():
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(async_track_time_interval(hass, _check_batteries, timedelta(minutes=10)))
    await _listen_energy(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(await async_setup_dashboards(hass, entry, access.async_admin_user_id))
    async_setup_sidebar_ws(hass)
    await async_apply_default_sidebar(hass)
    await async_link_energy_dashboard(hass)
    entry.async_on_unload(async_setup_hourly_weather(hass, entry))
    entry.async_on_unload(async_setup_nordpool(hass, entry))
    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_USER_ADDED, lambda _e: entry.async_create_background_task(
                hass, async_apply_default_sidebar(hass), "mijnslimhuis_sidebar")
        )
    )
    return True


async def _listen_energy(hass: HomeAssistant) -> None:
    """Eén luisteraar per HA-start (HA kent geen afmelden): Energiedashboard opgeslagen, dan meteen
    kijken of er een batterij of zonnepaneel veranderde en zo nodig opnieuw laden."""
    key = f"{DOMAIN}_energy_listener"
    if hass.data.get(key):
        return

    async def _saved() -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            if await entry.runtime_data.hub.async_load_energy():
                hass.config_entries.async_schedule_reload(entry.entry_id)

    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        (await async_get_manager(hass)).async_listen_updates(_saved)
        hass.data[key] = True
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Energiedashboard: geen meldingen bij opslaan", exc_info=True)


async def async_unload_entry(hass: HomeAssistant, entry: MshConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: MshConfigEntry) -> None:
    """Integratie verwijderd: dashboards weg, en zorg dat het beheer-account niet geblokkeerd blijft."""
    async_remove_dashboards(hass)
    access = AccessManager(hass, entry)
    await access.async_unlock_on_remove()
