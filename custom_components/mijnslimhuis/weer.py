"""Weer per uur voor de energiestroom op Start.

Buienradar (en sommige andere weerdiensten) voorspellen in HA alleen per dag. Heeft het huis geen
weerdienst met een verwachting per uur, dan zet de integratie eenmalig Met.no erbij voor de thuislocatie
(gratis, zonder sleutel, standaard in HA). Wordt hij daarna verwijderd, dan komt hij niet terug.
"""
from __future__ import annotations

import logging

from homeassistant.components.weather import WeatherEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.start import async_at_started

_LOGGER = logging.getLogger(__name__)
OPT_WEATHER_ADDED = "weather_added"
MET = "met"


def has_hourly_weather(hass: HomeAssistant) -> bool:
    return any(
        int(st.attributes.get("supported_features") or 0) & WeatherEntityFeature.FORECAST_HOURLY
        for st in hass.states.async_all("weather")
    )


async def async_ensure_hourly_weather(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if entry.options.get(OPT_WEATHER_ADDED) or has_hourly_weather(hass):
        return
    if hass.config_entries.async_entries(MET, include_ignore=True, include_disabled=True):
        return                                    # Met.no staat er al (misschien uitgezet): niet aankomen
    try:
        result = await hass.config_entries.flow.async_init(MET, context={"source": "onboarding"})
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Met.no kon niet worden toegevoegd voor het weer per uur", exc_info=True)
        return
    if result.get("type") is FlowResultType.CREATE_ENTRY:
        _LOGGER.info("Met.no toegevoegd: weer per uur voor de energiestroom op Start")
        hass.config_entries.async_update_entry(entry, options={**entry.options, OPT_WEATHER_ADDED: True})


def async_setup_hourly_weather(hass: HomeAssistant, entry: ConfigEntry):
    """Na het opstarten van HA kijken (dan zijn alle weerdiensten geladen)."""
    async def _started(_hass: HomeAssistant) -> None:
        await async_ensure_hourly_weather(hass, entry)
    return async_at_started(hass, _started)
