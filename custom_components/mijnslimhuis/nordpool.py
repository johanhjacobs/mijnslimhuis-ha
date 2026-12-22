"""Nord Pool hoort er altijd bij (besluit Johan, december 2026), ook zonder dynamische prijzen.

De integratie zet HA's eigen Nord Pool-integratie erbij met gebied NL en valuta EUR: bij het starten, en
daarna elke tien minuten zolang hij ontbreekt (geen internet, of verwijderd). Staat Nord Pool er al, met
welke instellingen dan ook of uitgeschakeld, dan blijft hij zoals hij is. Lukt het niet, dan komt er een
reparatiemelding en werkt de rest gewoon door.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started

from .const import DOMAIN
from .prices import AREA, ISSUE_NO_NORDPOOL, NORDPOOL

_LOGGER = logging.getLogger(__name__)
RETRY = timedelta(minutes=10)


async def _async_add(hass: HomeAssistant) -> None:
    """Dezelfde stap als een beheerder die Nord Pool toevoegt; HA controleert daarbij de verbinding."""
    try:
        result = await hass.config_entries.flow.async_init(
            NORDPOOL, context={"source": SOURCE_USER}, data={"areas": [AREA], "currency": "EUR"})
        if result["type"] is FlowResultType.FORM:            # geen verbinding of nog geen prijzen
            _LOGGER.debug("Nord Pool nog niet toegevoegd: %s", result.get("errors"))
            hass.config_entries.flow.async_abort(result["flow_id"])
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Nord Pool kon niet worden toegevoegd", exc_info=True)


async def async_ensure_nordpool(hass: HomeAssistant, entry: ConfigEntry) -> None:
    added = False
    if not hass.config_entries.async_entries(NORDPOOL):      # ook uitgeschakeld telt: niet aankomen
        await _async_add(hass)
        added = bool(hass.config_entries.async_entries(NORDPOOL))
    if hass.config_entries.async_entries(NORDPOOL, include_disabled=False):
        ir.async_delete_issue(hass, DOMAIN, ISSUE_NO_NORDPOOL)
    else:
        ir.async_create_issue(
            hass, DOMAIN, ISSUE_NO_NORDPOOL, is_fixable=False,
            severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_NO_NORDPOOL,
        )
    if added:
        _LOGGER.info("Nord Pool toegevoegd (gebied %s, EUR)", AREA)
        data = getattr(entry, "runtime_data", None)
        if data is not None and data.prices is not None:
            await data.prices.async_refresh()                # prijzen meteen, niet pas bij de volgende ronde


def async_setup_nordpool(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Na het opstarten van HA en daarna elke tien minuten kijken of Nord Pool er is."""
    async def _check(_arg: HomeAssistant | datetime) -> None:
        await async_ensure_nordpool(hass, entry)

    stop_started = async_at_started(hass, _check)
    stop_interval = async_track_time_interval(hass, _check, RETRY)

    @callback
    def _stop() -> None:
        stop_started()
        stop_interval()
    return _stop
