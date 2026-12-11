"""Energiedashboard-koppeling, batterijmeter en de optie voor huisverbruik."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers import entity_registry as er

from custom_components.mijnslimhuis.dashboards import build_start
from custom_components.mijnslimhuis.energy_link import async_link_energy_dashboard, build_sources

from .conftest import setup

IDS = {"msh_net_import": "sensor.i", "msh_net_export": "sensor.e", "msh_net_power": "sensor.p",
       "msh_solar_energy": "sensor.z", "msh_solar_power": "sensor.zp"}


def test_energy_sources_follow_the_golden_machine():
    src = build_sources(lambda d, u: IDS.get(u), ["fc1"])
    grid, solar = src
    assert grid["flow_from"][0]["stat_energy_from"] == "sensor.i"
    assert grid["flow_to"][0]["stat_energy_to"] == "sensor.e"
    assert grid["power"] == [{"stat_rate": "sensor.p"}]
    assert solar["stat_energy_from"] == "sensor.z" and solar["stat_rate"] == "sensor.zp"
    assert solar["config_entry_solar_forecast"] == ["fc1"]
    assert build_sources(lambda d, u: None, []) == []


def _manager(data):
    m = MagicMock()
    m.data = data
    m.async_update = AsyncMock()
    return m


async def test_energy_is_linked_once_and_never_overwrites(hass, entry, admin):
    await setup(hass, entry)
    hass.config.components.add("energy")
    reg = er.async_get(hass)
    for uid in ("msh_net_import", "msh_net_export"):
        assert reg.async_get_entity_id("sensor", "mijnslimhuis", uid)

    empty = _manager({"energy_sources": []})
    with patch("homeassistant.components.energy.data.async_get_manager", AsyncMock(return_value=empty)):
        await async_link_energy_dashboard(hass)
    empty.async_update.assert_awaited_once()
    assert empty.async_update.await_args.args[0]["energy_sources"][0]["type"] == "grid"

    again = _manager({"energy_sources": []})
    with patch("homeassistant.components.energy.data.async_get_manager", AsyncMock(return_value=again)):
        await async_link_energy_dashboard(hass)
    again.async_update.assert_not_awaited()          # al gedaan: nooit twee keer


async def test_existing_energy_setup_is_left_alone(hass, entry, admin):
    await setup(hass, entry)
    hass.config.components.add("energy")
    own = _manager({"energy_sources": [{"type": "grid"}]})
    with patch("homeassistant.components.energy.data.async_get_manager", AsyncMock(return_value=own)):
        await async_link_energy_dashboard(hass)
    own.async_update.assert_not_awaited()


def test_start_has_battery_gauges_and_the_energy_solar_graph():
    cards = build_start(lambda d, u: IDS.get(u), batteries=[("sensor.venus_soc", "Venus E")])["views"][0]["sections"][0]["cards"]
    bat = next(c for c in cards if c.get("entity") == "sensor.venus_soc")
    assert bat["type"] == "gauge" and bat["max"] == 100 and bat["name"] == "🔋 Venus E"
    assert {"type": "energy-solar-graph"} in cards
    none = build_start(lambda d, u: None)["views"][0]["sections"][0]["cards"]
    assert {"type": "energy-solar-graph"} not in none


async def test_house_power_can_be_switched_off_in_the_options(hass, entry, admin):
    await setup(hass, entry)
    reg = er.async_get(hass)
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_house_power")

    hass.config_entries.async_update_entry(entry, options={"show_house_power": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_house_power") is None

    hass.config_entries.async_update_entry(entry, options={"show_house_power": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_house_power")


async def test_battery_option_reaches_the_start_dashboard(hass, entry, admin):
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    hass.states.async_set("sensor.venus_soc", "64", {"friendly_name": "Venus E laadniveau", "device_class": "battery"})
    hass.config_entries.async_update_entry(entry, options={"battery_soc": ["sensor.venus_soc"]})
    await setup(hass, entry)
    start = await hass.data[LOVELACE_DATA].dashboards["slimhuis-start"].async_load(False)
    cards = start["views"][0]["sections"][0]["cards"]
    assert any(c.get("entity") == "sensor.venus_soc" and c["name"] == "🔋 Venus E laadniveau" for c in cards)


def test_net_gauge_shows_current_power_with_energy_colours_and_no_info_icon():
    cards = build_start(lambda d, u: IDS.get(u))["views"][0]["sections"][0]["cards"]
    assert not any(c["type"] == "energy-grid-neutrality-gauge" for c in cards)
    net = next(c for c in cards if c.get("entity") == "sensor.p")
    assert net["type"] == "gauge" and net["needle"] is True and net["min"] == -5000
    assert net["segments"][0]["from"] == -5000 and net["segments"][1]["from"] == 0   # paars export, blauw import
    assert net["tap_action"] == {"action": "none"}
    sol = next(c for c in cards if c.get("entity") == "sensor.zp")
    assert sol["type"] == "gauge" and sol["needle"] is True


def test_battery_power_gauge_uses_energy_colours():
    cards = build_start(lambda d, u: None, battery_power=[("sensor.v_p", "Venus E", 5000)])["views"][0]["sections"][0]["cards"]
    c = cards[0]
    assert c["entity"] == "sensor.v_p" and c["needle"] and (c["min"], c["max"]) == (-5000, 5000)
    assert c["segments"] == [{"from": -5000, "color": "#f06292"}, {"from": 0, "color": "#4db6ac"}]   # laden roze
    assert c["tap_action"] == {"action": "none"}
    two = build_start(lambda d, u: None, battery_power=[("sensor.a", "A", 5000), ("sensor.b", "B", 5)])
    assert [c["entity"] for c in two["views"][0]["sections"][0]["cards"]] == ["sensor.a", "sensor.b"]


async def test_batteries_are_read_from_the_energy_dashboard(hass):
    from custom_components.mijnslimhuis.dashboards import _energy_battery_power

    hass.states.async_set("sensor.venus_power", "-800", {"friendly_name": "Venus E", "unit_of_measurement": "W"})
    hass.states.async_set("sensor.kw_power", "1.2", {"friendly_name": "Tweede", "unit_of_measurement": "kW"})
    sources = [
        {"type": "grid"},
        {"type": "battery", "stat_energy_from": "a", "stat_energy_to": "b", "stat_rate": "sensor.venus_power"},
        {"type": "battery", "stat_energy_from": "c", "stat_energy_to": "d", "stat_rate": "sensor.kw_power"},
        {"type": "battery", "stat_energy_from": "e", "stat_energy_to": "f"},          # zonder vermogen: overslaan
    ]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": sources}))):
        assert await _energy_battery_power(hass) == [
            ("sensor.venus_power", "Venus E", 5000), ("sensor.kw_power", "Tweede", 5)]
    with patch("homeassistant.components.energy.data.async_get_manager", AsyncMock(side_effect=RuntimeError)):
        assert await _energy_battery_power(hass) == []
