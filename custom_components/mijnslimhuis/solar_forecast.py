"""Zonverwachting per periode en de periodes boven een drempel.

Bron: Solcast (HACS-integratie solcast_solar, attribuut detailedForecast van de dagsensoren, kW per half uur)
als die er is, anders Forecast.Solar (alle vlakken opgeteld). Nooit allebei: dan zou de zon dubbel tellen.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

FORECAST_DOMAIN = "forecast_solar"
SOLCAST_DOMAIN = "solcast_solar"


def has_forecast(hass: HomeAssistant) -> bool:
    return bool(hass.config_entries.async_entries(FORECAST_DOMAIN) or hass.config_entries.async_entries(SOLCAST_DOMAIN))


def solcast_watts(hass: HomeAssistant) -> dict[datetime, tuple[datetime, float]]:
    """Solcast: detailedForecast (pv_estimate in kW per half uur) van alle dagsensoren."""
    out: dict[datetime, tuple[datetime, float]] = {}
    for entry in er.async_get(hass).entities.values():
        if entry.platform != SOLCAST_DOMAIN or entry.domain != "sensor" or entry.disabled_by:
            continue
        st = hass.states.get(entry.entity_id)
        for row in (st.attributes.get("detailedForecast") if st else None) or []:
            try:
                start = row["period_start"]
                start = start if isinstance(start, datetime) else dt_util.parse_datetime(str(start))
                kw = float(row["pv_estimate"])
            except (KeyError, TypeError, ValueError):
                continue
            if start is not None and start not in out:
                out[start] = (start + timedelta(minutes=30), kw * 1000)
    return out


def forecast_watts(hass: HomeAssistant) -> dict[datetime, tuple[datetime, float]]:
    if hass.config_entries.async_entries(SOLCAST_DOMAIN) and (solcast := solcast_watts(hass)):
        return solcast
    return forecast_solar_watts(hass)


def forecast_solar_watts(hass: HomeAssistant) -> dict[datetime, tuple[datetime, float]]:
    """Begin -> (eind, gemiddeld vermogen in W) per periode, alle Forecast.Solar-vlakken opgeteld.

    Forecast.Solar geeft Wh per periode (meestal een uur); gedeeld door de lengte is dat het gemiddelde vermogen.
    """
    totals: dict[datetime, float] = {}
    for entry in hass.config_entries.async_entries(FORECAST_DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        data = getattr(getattr(entry, "runtime_data", None), "data", None)
        periods = getattr(data, "wh_period", None) or {}
        for start, wh in periods.items():
            try:
                totals[start] = totals.get(start, 0.0) + float(wh)
            except (TypeError, ValueError):
                continue
    starts = sorted(totals)
    out: dict[datetime, tuple[datetime, float]] = {}
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) and (starts[i + 1] - start).total_seconds() <= 3600 else None
        if end is None:
            end = start + timedelta(hours=1)
        hours = (end - start).total_seconds() / 3600
        out[start] = (end, totals[start] / hours if hours else 0.0)
    return out


def hourly(watts: dict[datetime, tuple[datetime, float]]) -> list[tuple[datetime, float]]:
    """Verwachte opwek per heel uur (Wh), uit de periodes van Solcast of Forecast.Solar."""
    out: dict[datetime, float] = {}
    for start in sorted(watts):
        end, w = watts[start]
        t = start
        while t < end:
            hour = t.replace(minute=0, second=0, microsecond=0)
            nxt = min(end, hour + timedelta(hours=1))
            out[hour] = out.get(hour, 0.0) + w * (nxt - t).total_seconds() / 3600
            t = nxt
    return sorted(out.items())


def periods_above(watts: dict[datetime, tuple[datetime, float]], threshold: float) -> list[tuple[datetime, datetime]]:
    """Aaneengesloten hele uren waarin de verwachte opwek boven de drempel ligt (drempel W x 1 uur):
    precies de uren waarvan de balk in de prijsgrafieken geel wordt."""
    out: list[tuple[datetime, datetime]] = []
    for hour, wh in hourly(watts):
        if wh <= threshold:
            continue
        end = hour + timedelta(hours=1)
        if out and out[-1][1] == hour:
            out[-1] = (out[-1][0], end)
        else:
            out.append((hour, end))
    return out
