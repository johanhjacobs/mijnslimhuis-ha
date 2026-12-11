"""Batterijen uit het Energiedashboard van Home Assistant.

Er wordt niets bijgehouden of ingesteld in deze integratie: alle batterijen die in het
Energiedashboard staan, worden opgeteld. Per batterij nemen we het vermogen (stat_rate,
positief = ontladen, negatief = laden), het laadniveau en de capaciteit.

De veldnamen voor laadniveau en capaciteit staan niet in de documentatie, dus herkennen we ze
aan hun soort: een entiteit met eenheid % is het laadniveau, een getal is de handmatig
ingevulde capaciteit (kWh), en een niet-cumulatieve sensor in Wh/kWh/MWh is de capaciteitssensor.
Is dat niet eenduidig, dan telt de capaciteit van die batterij niet mee.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# velden die we al kennen; alles daarbuiten wordt op soort herkend
_KNOWN = {"type", "stat_energy_from", "stat_energy_to", "stat_rate", "power_config"}
_ENERGY_UNITS = {"Wh", "kWh", "MWh"}
_CUMULATIVE = {"total", "total_increasing"}


class Battery(NamedTuple):
    rate: str | None
    soc: str | None
    capacity_kwh: float | None
    capacity_sensor: str | None


def _walk(value: Any) -> Iterable[Any]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    else:
        yield value


def extract(
    sources: Iterable[dict[str, Any]], info_of: Callable[[str], tuple[str | None, str | None] | None]
) -> tuple[Battery, ...]:
    """Alle batterijen uit de energiebronnen. info_of(entity_id) -> (eenheid, state_class) of None."""
    found: list[Battery] = []
    for src in sources:
        if src.get("type") != "battery":
            continue
        rate = src.get("stat_rate") or None
        socs: list[str] = []
        sensors: list[str] = []
        numbers: list[float] = []
        for item in _walk({k: v for k, v in src.items() if k not in _KNOWN}):
            if isinstance(item, bool):
                continue
            if isinstance(item, (int, float)) and item > 0:
                numbers.append(float(item))
            elif isinstance(item, str) and item.startswith("sensor.") and item != rate:
                unit, state_class = info_of(item) or (None, None)
                if unit == "%":
                    socs.append(item)
                elif unit in _ENERGY_UNITS and state_class not in _CUMULATIVE:
                    sensors.append(item)
        found.append(Battery(
            rate,
            socs[0] if len(socs) == 1 else None,
            numbers[0] if len(numbers) == 1 and not sensors else None,
            sensors[0] if len(sensors) == 1 and not numbers else None,
        ))
    return tuple(found)


def extract_solar(sources: Iterable[dict[str, Any]]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(opwek-sensoren, vermogenssensoren) van alle zonnepanelen in het Energiedashboard."""
    energy: list[str] = []
    power: list[str] = []
    for src in sources:
        if src.get("type") != "solar":
            continue
        for key, bucket in (("stat_energy_from", energy), ("stat_rate", power)):
            value = src.get(key)
            if isinstance(value, str) and value.startswith("sensor.") and value not in bucket:
                bucket.append(value)
    return tuple(energy), tuple(power)


async def async_energy_sources(hass: HomeAssistant) -> list[dict[str, Any]] | None:
    """De bronnen uit het Energiedashboard; None als ze niet te lezen zijn."""
    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        manager = await async_get_manager(hass)
        return list((manager.data or {}).get("energy_sources", []))
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Energiedashboard niet te lezen", exc_info=True)
        return None


def batteries_from(hass: HomeAssistant, sources: list[dict[str, Any]]) -> tuple[Battery, ...]:
    def info_of(entity_id: str) -> tuple[str | None, str | None] | None:
        st = hass.states.get(entity_id)
        if st is None:
            return None
        return st.attributes.get("unit_of_measurement"), st.attributes.get("state_class")

    return extract(sources, info_of)
