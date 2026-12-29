"""Mijn Slim Huis: standaardinrichting voor klant-installaties."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.auth import EVENT_USER_ADDED
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntry, ConfigEntryChange
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CONF_DYNAMIC_PRICE, CONF_KIOSK, CONF_SMART_RULES, DOMAIN
from .access import AccessManager
from .accusturing import AccuSturing, accus, async_setup_accu_ws
from .coordinator import SystemCoordinator
from .energy_link import async_link_energy_dashboard, async_repair_energy_dashboard
from .dashboards import async_remove_dashboards, async_setup_dashboards
from .hub import MshHub
from .laadadvies import LaadAdviseur, geschikt
from .kiosk import async_complete_options, async_had_kiosk, async_setup_kiosk_acties, async_setup_kiosk_ws, async_start_wekker
from .contracten import Contracten, async_setup_contracten_ws
from .kosten import Kosten, async_setup_kosten_ws
from .kwartieren import Kwartieren, async_setup_kwartieren_actie
from .nordpool import async_setup_nordpool
from .prices import PriceCoordinator
from .tarieven import CatalogManager
from .ingrijpen import async_setup_ingrijpen
from .regelaar import Regelaar, async_alles_terug, store
from .sidebar import async_apply_default_sidebar, async_setup_sidebar_ws
from .updater import UpdateManager
from .verbruikers import SUBENTRY as VERBRUIKER
from .weer import async_setup_hourly_weather

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]


@dataclass
class MshData:
    hub: MshHub
    coordinator: SystemCoordinator
    access: AccessManager
    updater: UpdateManager
    contracten: Contracten                             # stroomcontracten en netbeheer van de klant
    prices: PriceCoordinator | None = None
    regelaar: Regelaar | None = None                   # slimme regels, None als de optie uit staat
    nazorg: Regelaar | None = None                     # optie net uitgezet: alles terug naar gewoon
    laadadvies: LaadAdviseur | None = None             # thuisbatterij, het laadplan
    accusturing: AccuSturing | None = None             # gekoppelde batterijen; regelt pas na overnemen
    kwartieren: Kwartieren | None = None               # kWh en prijs per kwartier bewaren
    kosten: Kosten | None = None                       # wat de stroom kost


type MshConfigEntry = ConfigEntry[MshData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_kiosk_acties(hass)
    async_setup_ingrijpen(hass)
    async_setup_accu_ws(hass)
    async_setup_kwartieren_actie(hass)
    async_setup_kosten_ws(hass)
    async_setup_contracten_ws(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MshConfigEntry) -> bool:
    if CONF_SMART_RULES not in entry.options and any(s.subentry_type != VERBRUIKER for s in entry.subentries.values()):
        # al apparaten gekoppeld met een proefversie van voor deze optie: dan staat hij aan
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_SMART_RULES: True})
    if CONF_KIOSK not in entry.options and await async_had_kiosk(hass):
        # al een kiosk gemaakt met een beta van voor deze optie: dan staat hij aan
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_KIOSK: True})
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
    contracten = Contracten(hass, entry, CatalogManager(hass))
    await contracten.async_load()
    contracten.async_start()
    prices: PriceCoordinator | None = None
    if entry.options.get(CONF_DYNAMIC_PRICE):
        prices = PriceCoordinator(hass, entry, contracten)
        await prices.async_setup()
        # Geen first_refresh: ontbreekt Nord Pool even, dan moet de rest gewoon starten.
        await prices.async_refresh()
    regelaar, slim = None, bool(entry.options.get(CONF_SMART_RULES))
    if slim or (await store(hass).async_load() or {}).get("regels"):
        regelaar = Regelaar(hass, entry, hub, prices, mag=slim)
        await regelaar.async_start()
    entry.runtime_data = MshData(hub, coordinator, access, updater, contracten, prices, regelaar if slim else None, None if slim else regelaar)
    if "recorder" in hass.config.components:
        entry.runtime_data.kwartieren = Kwartieren(hass, entry, hub, prices)
        entry.runtime_data.kwartieren.async_start()
        entry.runtime_data.kosten = Kosten(hass, entry, entry.runtime_data.kwartieren, contracten)
    if slim and accus(entry):
        entry.runtime_data.accusturing = AccuSturing(hass, entry, hub)
        await entry.runtime_data.accusturing.async_start()
    if geschikt(hub, prices, slim):
        entry.runtime_data.laadadvies = LaadAdviseur(hass, entry, hub, prices, entry.runtime_data.accusturing)
        entry.runtime_data.laadadvies.async_start()
        entry.async_on_unload(entry.runtime_data.laadadvies.async_stop)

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
    _herlaad_bij_koppelen(hass, entry)
    await _listen_energy(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(await async_setup_dashboards(hass, entry, access.async_admin_user_id))
    async_setup_sidebar_ws(hass)
    async_setup_kiosk_ws(hass)
    if entry.options.get(CONF_KIOSK):
        await async_complete_options(hass)
        entry.async_on_unload(await async_start_wekker(hass))
    await async_apply_default_sidebar(hass)
    await async_link_energy_dashboard(hass)
    entry.async_on_unload(async_setup_hourly_weather(hass, entry))
    entry.async_on_unload(async_setup_nordpool(hass, entry))

    @callback   # zonder dit draait HA de luisteraar in een andere thread en mislukt de taak
    def _user_added(_event: Event) -> None:
        entry.async_create_background_task(hass, async_apply_default_sidebar(hass), "mijnslimhuis_sidebar")

    entry.async_on_unload(hass.bus.async_listen(EVENT_USER_ADDED, _user_added))
    return True


@callback
def _herlaad_bij_koppelen(hass: HomeAssistant, entry: MshConfigEntry) -> None:
    """Slim apparaat toegevoegd, gewijzigd of weg: opnieuw laden, zodat de entiteiten en het dashboard kloppen.
    (Een gewone update-luisteraar kan niet: die zou bij elke andere optie ook herladen.)"""
    def stand() -> dict[str, tuple[str, dict]]:
        return {i: (s.title, dict(s.data)) for i, s in entry.subentries.items()}

    was = stand()

    @callback
    def veranderd(wat: ConfigEntryChange, welke: ConfigEntry) -> None:
        nonlocal was
        if welke.entry_id == entry.entry_id and wat is ConfigEntryChange.UPDATED and (nu := stand()) != was:
            was = nu
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, veranderd))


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
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    if (regelaar := entry.runtime_data.regelaar or entry.runtime_data.nazorg) is not None:
        await regelaar.async_stop()
    if (sturing := entry.runtime_data.accusturing) is not None:
        await sturing.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: MshConfigEntry) -> None:
    """Integratie verwijderd: dashboards weg, en zorg dat het beheer-account niet geblokkeerd blijft."""
    async_remove_dashboards(hass)
    await async_alles_terug(hass)
    access = AccessManager(hass, entry)
    await access.async_unlock_on_remove()
