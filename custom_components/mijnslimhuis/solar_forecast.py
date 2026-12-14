"""Zonverwachting (Forecast.Solar) per uur, opgeteld over alle vlakken, en de periodes boven een drempel."""
from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

FORECAST_DOMAIN = "forecast_solar"


def has_forecast(hass: HomeAssistant) -> bool:
    return bool(hass.config_entries.async_entries(FORECAST_DOMAIN))


def forecast_watts(hass: HomeAssistant) -> dict[datetime, tuple[datetime, float]]:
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


def periods_above(watts: dict[datetime, tuple[datetime, float]], threshold: float) -> list[tuple[datetime, datetime]]:
    """Aaneengesloten periodes met verwacht vermogen boven de drempel."""
    out: list[tuple[datetime, datetime]] = []
    for start in sorted(watts):
        end, w = watts[start]
        if w <= threshold:
            continue
        if out and out[-1][1] == start:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out
