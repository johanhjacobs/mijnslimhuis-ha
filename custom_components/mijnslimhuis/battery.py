"""Batterijen uit het Energiedashboard van Home Assistant.

Er wordt niets bijgehouden of ingesteld in deze integratie: alle batterijen die in het
Energiedashboard staan, worden opgeteld. Per batterij nemen we het vermogen (stat_rate,
positief = ontladen, negatief = laden) en het laadniveau. Het laadniveau staat bij de
batterijbron als entiteit met eenheid %; we zoeken die op eenheid, niet op veldnaam.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def extract(sources: Iterable[dict[str, Any]], unit_of: Callable[[str], str | None]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(vermogenssensoren, laadniveausensoren) van alle batterijbronnen."""
    rates: list[str] = []
    socs: list[str] = []
    for src in sources:
        if src.get("type") != "battery":
            continue
        rate = src.get("stat_rate")
        if rate and rate not in rates:
            rates.append(rate)
        for text in _strings({k: v for k, v in src.items() if k != "type"}):
            if text.startswith("sensor.") and text != rate and text not in socs and unit_of(text) == "%":
                socs.append(text)
    return tuple(rates), tuple(socs)


async def async_battery_sources(hass: HomeAssistant) -> tuple[tuple[str, ...], tuple[str, ...]]:
    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        manager = await async_get_manager(hass)
        sources = (manager.data or {}).get("energy_sources", [])
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Energiedashboard niet te lezen", exc_info=True)
        return (), ()

    def unit_of(entity_id: str) -> str | None:
        st = hass.states.get(entity_id)
        return st.attributes.get("unit_of_measurement") if st else None

    return extract(sources, unit_of)
