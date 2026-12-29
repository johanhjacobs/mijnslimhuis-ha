"""Koppelt het Energiedashboard van Home Assistant aan de sensoren van deze integratie.

Alleen als er nog niets is ingesteld, en maar één keer: wat iemand zelf instelt of later
aanpast, laten we met rust. Zo komen de ingebouwde energiekaarten (zoals de zonne-opwekgrafiek)
zonder handwerk aan de gang. Alleen het net: afname en teruglevering van de P1, met het netvermogen. Zonnepanelen en
batterijen zet je zelf in het Energiedashboard; de integratie leest ze daar.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


def build_sources(r) -> list[dict[str, Any]]:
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
        )
        if not sources:
            return                                           # nog niets te koppelen: later opnieuw proberen
        await manager.async_update({"energy_sources": sources})
        await store.async_save({"done": True})
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Energiedashboard kon niet worden gekoppeld", exc_info=True)


ISSUE_SOLAR_DEAD = "energy_solar_missing"


def _rate_ids(power: dict[str, Any]) -> list[str]:
    """De vermogenssensoren van één vermogenskoppeling (stat_rate, of los stat_rate_from en stat_rate_to)."""
    return [v for k, v in power.items() if k.startswith("stat_rate") and isinstance(v, str)]


def _grid_ids(sources: list[dict[str, Any]], stat: str) -> set[str]:
    """Alle sensoren die in de netkoppelingen op deze plek staan, in de oude en de nieuwe vorm."""
    ids: set[str] = set()
    for src in sources:
        if src.get("type") != "grid":
            continue
        if isinstance(src.get(stat), str):
            ids.add(src[stat])
        for flow in (src.get("flow_from") or []) + (src.get("flow_to") or []):
            if isinstance(flow.get(stat), str):
                ids.add(flow[stat])
        if stat == "stat_rate":
            for pw in src.get("power") or []:
                ids.update(_rate_ids(pw))
    return ids


def repair_sources(
    sources: list[dict[str, Any]], dead, grid: tuple[str | None, str | None, str | None]
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    """Herstelt verwijzingen in het Energiedashboard naar sensoren die niet meer bestaan.

    Na het weghalen van het oude package wijst het net vaak nog naar verdwenen template-sensoren
    (sensor.net_import_totaal en dergelijke). Die vervangen we door onze eigen sensoren voor inkoop,
    verkoop en netvermogen; de statistiek loopt dan gewoon verder op de echte P1-meter. Zonnepanelen
    kunnen we niet raden: die geven we terug zodat er een melding komt. Werkt er nog een netkoppeling,
    dan blijft een verdwenen koppeling ernaast staan zoals hij is.
    Geeft (nieuwe bronnen, gewijzigd, dode zonnesensoren).
    """
    imp, exp, power = grid
    changed = False
    dead_solar: list[str] = []
    out: list[dict[str, Any]] = []

    # Per soort hooguit één keer onze eigen sensor, en alleen als er geen werkende koppeling is. Staat het
    # net er al via een andere sensor in (bijv. tarief 1 en 2), dan zou onze sensor alles dubbel tellen.
    used = {"imp": _grid_ids(sources, "stat_energy_from"), "exp": _grid_ids(sources, "stat_energy_to"),
            "power": _grid_ids(sources, "stat_rate")}
    free = {kind: new for kind, new in (("imp", imp), ("exp", exp), ("power", power))
            if new and new not in used[kind] and all(dead(i) for i in used[kind])}

    for src in sources:
        src = dict(src)
        if src.get("type") == "grid":
            # nieuwe vorm (HA 2026.12): één netaansluiting met de sensoren direct in de bron
            for stat, kind in (("stat_energy_from", "imp"), ("stat_energy_to", "exp"), ("stat_rate", "power")):
                if kind in free and dead(src.get(stat)):
                    src[stat] = free.pop(kind)
                    if stat == "stat_rate" and isinstance(src.get("power_config"), dict):
                        src["power_config"] = {"stat_rate": src[stat]}
                    changed = True
            # oude vorm: lijsten flow_from, flow_to en power
            for key, stat, kind in (("flow_from", "stat_energy_from", "imp"), ("flow_to", "stat_energy_to", "exp")):
                flows = []
                for flow in src.get(key) or []:
                    if kind in free and dead(flow.get(stat)):
                        flow = {**flow, stat: free.pop(kind)}
                        changed = True
                    flows.append(flow)
                if key in src:
                    src[key] = flows
            if "power" in src:
                powers = []
                for pw in src.get("power") or []:
                    ids = _rate_ids(pw)
                    if "power" in free and ids and all(dead(i) for i in ids):
                        pw = {"stat_rate": free.pop("power")}
                        changed = True
                    powers.append(pw)
                src["power"] = powers
        elif src.get("type") == "solar" and dead(src.get("stat_energy_from")):
            dead_solar.append(src["stat_energy_from"])
        out.append(src)
    return out, changed, dead_solar


def _wacht_op_apparaat(hass: HomeAssistant, entity: er.RegistryEntry) -> bool:
    """De integratie van deze sensor is nog ingesteld, maar kon (nog) niet starten: de omvormer is bijvoorbeeld
    in het donker uit. Home Assistant toont de sensor dan net als een echt verdwenen sensor alleen als bewaard."""
    if entity.config_entry_id:
        ce = hass.config_entries.async_get_entry(entity.config_entry_id)
        return ce is not None and ce.disabled_by is None and ce.state is not ConfigEntryState.LOADED
    # Uit YAML (zoals rest): een platform dat nog wacht staat er wel, maar is niet klaar. Na het weghalen van een
    # package is er geen platform meer, of alleen platforms van andere sensoren die wel klaar zijn. Kent Home
    # Assistant dit veld ooit niet meer, dan geldt een bewaarde sensor weer gewoon als verdwenen.
    return any(
        p.config_entry is None and p.domain == entity.domain and not getattr(p, "_setup_complete", True)
        for p in async_get_platforms(hass, entity.platform)
    )


def _is_dead(hass: HomeAssistant, reg: er.EntityRegistry, entity_id: Any) -> bool:
    """Een sensor die niet meer bestaat: geen toestand, of alleen nog een bewaarde (restored) toestand
    van een integratie of package die weg is. Gewoon even niet beschikbaar (P1 offline, omvormer uit) telt niet."""
    if not isinstance(entity_id, str) or not entity_id.startswith("sensor."):
        return False
    entity = reg.async_get(entity_id)
    if entity is not None and entity.disabled_by is None and _wacht_op_apparaat(hass, entity):
        return False
    st = hass.states.get(entity_id)
    if st is None:
        return True
    if st.attributes.get("restored"):
        return True
    return st.state == STATE_UNAVAILABLE and entity is None


async def async_repair_energy_dashboard(hass: HomeAssistant) -> None:
    """Pas als HA helemaal draait (anders lijken sensoren van nog ladende integraties dood)."""
    if "energy" not in hass.config.components or hass.state is not CoreState.running:
        return
    try:
        from homeassistant.components.energy.data import async_get_manager  # noqa: PLC0415

        manager = await async_get_manager(hass)
        sources = list((manager.data or {}).get("energy_sources", []))
        if not sources:
            return
        reg = er.async_get(hass)
        grid = tuple(reg.async_get_entity_id("sensor", DOMAIN, u) for u in ("msh_net_import", "msh_net_export", "msh_net_power"))
        new, changed, dead_solar = repair_sources(sources, lambda i: _is_dead(hass, reg, i), grid)
        if changed:
            _LOGGER.warning("Energiedashboard wees naar sensoren die niet meer bestaan; net gekoppeld aan Mijn Slim Huis")
            await manager.async_update({"energy_sources": new})
        if dead_solar:
            ir.async_create_issue(
                hass, DOMAIN, ISSUE_SOLAR_DEAD, is_fixable=False, severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_SOLAR_DEAD, translation_placeholders={"sensors": ", ".join(dead_solar)},
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, ISSUE_SOLAR_DEAD)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Energiedashboard kon niet worden nagekeken", exc_info=True)
