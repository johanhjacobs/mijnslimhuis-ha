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


def curve(watts: dict[datetime, tuple[datetime, float]]) -> list[tuple[datetime, float]]:
    """De verwachting als lijn: per periode een punt in het midden, en een 0 voor en na elke reeks.
    Dezelfde lijn tekent de zon in de prijsgrafieken en bepaalt de periodes boven de drempel."""
    out: list[tuple[datetime, float]] = []
    ends = {end for end, _ in watts.values()}
    for start in sorted(watts):
        end, w = watts[start]
        if start not in ends:                               # begin van een reeks: vanaf 0
            out.append((start, 0.0))
        out.append((start + (end - start) / 2, w))
        if end not in watts:
            out.append((end, 0.0))
    return out


def periods_above(watts: dict[datetime, tuple[datetime, float]], threshold: float) -> list[tuple[datetime, datetime]]:
    """Aaneengesloten periodes waarin de lijn (zie curve) boven de drempel ligt, met de snijpunten
    precies uitgerekend: de gele balk valt samen met het gele deel van de zon in de prijsgrafieken."""
    pts = curve(watts)
    out: list[tuple[datetime, datetime]] = []

    def add(a: datetime, b: datetime) -> None:
        if b <= a:
            return
        if out and out[-1][1] >= a:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))

    for (t0, w0), (t1, w1) in zip(pts, pts[1:]):
        if w0 <= threshold and w1 <= threshold:
            continue
        cross = (t0 + (t1 - t0) * ((threshold - w0) / (w1 - w0))) if (w0 - threshold) * (w1 - threshold) < 0 else None
        a = t0 if w0 > threshold else cross
        b = t1 if w1 > threshold else cross
        if a is not None and b is not None:
            add(a, b)
    return out
