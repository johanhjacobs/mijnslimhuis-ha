"""Koppelt het Energiedashboard van Home Assistant aan de sensoren van deze integratie.

Alleen als er nog niets is ingesteld, en maar één keer: wat iemand zelf instelt of later
aanpast, laten we met rust. Zo komen de ingebouwde energiekaarten (zoals de zonne-opwekgrafiek)
zonder handwerk aan de gang. Zelfde keuzes als in de golden machine: afname en teruglevering van
de P1, met het netvermogen, en de zonne-opwek met het zonnevermogen.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


def build_sources(r, forecast_entries: list[str]) -> list[dict[str, Any]]:
    """De energiebronnen; leeg als er niets te koppelen valt."""
    sources: list[dict[str, Any]] = []
    imp, exp, power = r("sensor", "msh_net_import"), r("sensor", "msh_net_export"), r("sensor", "msh_net_power")
    if imp and exp:
        grid: dict[str, Any] = {
            "type": "grid",
            "flow_from": [{"stat_energy_from": imp, "stat_cost": None,
                           "entity_energy_price": None, "number_energy_price": None}],
            "flow_to": [{"stat_energy_to": exp, "stat_compensation": None,
                         "entity_energy_price": None, "number_energy_price": None}],
            "cost_adjustment_day": 0.0,
        }
        if power:
            grid["power"] = [{"stat_rate": power}]
        sources.append(grid)
    solar, solar_power = r("sensor", "msh_solar_energy"), r("sensor", "msh_solar_power")
    if solar:
        src: dict[str, Any] = {"type": "solar", "stat_energy_from": solar,
                               "config_entry_solar_forecast": forecast_entries or None}
        if solar_power:
            src["stat_rate"] = solar_power
        sources.append(src)
    return sources


async def async_link_energy_dashboard(hass: HomeAssistant) -> None:
    if "energy" not in hass.config.components:
        return
    store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.energy")
    if (await store.async_load() or {}).get("done"):
        return
    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        manager = await async_get_manager(hass)
        if manager.data and manager.data.get("energy_sources"):
            await store.async_save({"done": True})          # al ingesteld: niet aankomen
            return
        reg = er.async_get(hass)
        sources = build_sources(
            lambda domain, uid: reg.async_get_entity_id(domain, DOMAIN, uid),
            [e.entry_id for e in hass.config_entries.async_entries("forecast_solar")],
        )
        if not sources:
            return                                           # nog niets te koppelen: later opnieuw proberen
        await manager.async_update({"energy_sources": sources})
        await store.async_save({"done": True})
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Energiedashboard kon niet worden gekoppeld", exc_info=True)
