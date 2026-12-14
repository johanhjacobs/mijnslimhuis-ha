"""Energiedashboard-koppeling, batterijmeter en de optie voor huisverbruik."""
import json
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers import entity_registry as er

from custom_components.mijnslimhuis.dashboards import build_start
from custom_components.mijnslimhuis.energy_link import async_link_energy_dashboard, build_sources

from .conftest import setup

IDS = {"msh_net_import": "sensor.i", "msh_net_export": "sensor.e", "msh_net_power": "sensor.p",
       "msh_solar_energy": "sensor.z", "msh_solar_power": "sensor.zp"}


def test_only_the_grid_is_linked_automatically():
    src = build_sources(lambda d, u: IDS.get(u))
    assert [s["type"] for s in src] == ["grid"]                  # zon en batterij stel je zelf in
    grid = src[0]
    assert grid["flow_from"][0]["stat_energy_from"] == "sensor.i"
    assert grid["flow_to"][0]["stat_energy_to"] == "sensor.e"
    assert grid["power"] == [{"stat_rate": "sensor.p"}]
    assert build_sources(lambda d, u: None) == []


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


def test_start_has_the_energy_solar_graph():
    cards = build_start(lambda d, u: IDS.get(u))["views"][0]["sections"][0]["cards"]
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



async def test_house_power_switch_on_systeem_dashboard(hass, entry, admin):
    await setup(hass, entry)
    reg = er.async_get(hass)
    switch = reg.async_get_entity_id("switch", "mijnslimhuis", "msh_switch_show_house_power")
    assert hass.states.get(switch).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["show_house_power"] is False and hass.states.get(switch).state == "off"
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_house_power") is None
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_house_power")


def test_start_house_on_own_row_then_net_and_solar_then_battery():
    ids = {**IDS, "msh_house_power": "sensor.h", "msh_battery_power": "sensor.b", "msh_battery_soc": "sensor.s"}
    cards = build_start(lambda d, u: ids.get(u))["views"][0]["sections"][0]["cards"]
    gauges = [c for c in cards if c["type"] == "gauge"]
    names = [g["name"] for g in gauges]
    assert names == ["🏠 Huisverbruik", "⚡ Naar / van het net", "☀️ Zonopwek", "🔋 Batterij", "🔋 Laadniveau"]
    assert gauges[0]["grid_options"]["columns"] == "full"
    assert all(g["grid_options"]["columns"] == 6 for g in gauges[1:])


def test_net_gauge_shows_current_power_with_energy_colours_and_opens_more_info():
    cards = build_start(lambda d, u: IDS.get(u))["views"][0]["sections"][0]["cards"]
    assert not any(c["type"] == "energy-grid-neutrality-gauge" for c in cards)
    net = next(c for c in cards if c.get("entity") == "sensor.p")
    assert net["type"] == "gauge" and net["needle"] is True and net["min"] == -5000
    assert net["segments"][0]["from"] == -5000 and net["segments"][1]["from"] == 0   # paars export, blauw import
    assert "tap_action" not in net                      # aanklikbaar zoals de buren
    sol = next(c for c in cards if c.get("entity") == "sensor.zp")
    assert sol["type"] == "gauge" and sol["needle"] is True


INFO = {
    "sensor.soc1": ("%", "measurement"), "sensor.soc2": ("%", "measurement"),
    "sensor.cap2": ("kWh", None), "sensor.e1": ("kWh", "total_increasing"), "sensor.flow": ("kWh", "total"),
}
SOURCES = [
    {"type": "grid"},
    {"type": "battery", "stat_energy_from": "sensor.e1", "stat_energy_to": "sensor.e2", "stat_rate": "sensor.rate1",
     "power_config": {"stat_rate": "sensor.rate1"}, "soc": "sensor.soc1", "cap": {"mode": "manual", "value": 5.0}},
    {"type": "battery", "stat_energy_from": "sensor.e3", "stat_energy_to": "sensor.e4", "stat_rate": "sensor.rate2",
     "extra": {"nested": ["sensor.soc2"]}, "sensor_cap": "sensor.cap2", "flow_from_grid": "sensor.flow"},
]


def test_batteries_are_found_by_kind_not_field_name():
    from custom_components.mijnslimhuis.battery import Battery, extract

    assert extract(SOURCES, INFO.get) == (
        Battery("sensor.rate1", "sensor.soc1", 5.0, None),
        Battery("sensor.rate2", "sensor.soc2", None, "sensor.cap2"),   # cumulatieve teller telt niet als capaciteit
    )
    assert extract([{"type": "grid"}], INFO.get) == ()
    # onduidelijk (twee getallen): capaciteit telt niet mee
    amb = [{"type": "battery", "stat_rate": "r", "a": 5, "b": 7, "s": "sensor.soc1"}]
    assert extract(amb, INFO.get) == (Battery("r", "sensor.soc1", None, None),)


async def test_batteries_are_summed_and_soc_is_weighted_by_capacity(hass, entry, admin):
    hass.states.async_set("sensor.rate1", "-800", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.rate2", "0.3", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.soc1", "40", {"unit_of_measurement": "%", "state_class": "measurement"})
    hass.states.async_set("sensor.soc2", "80", {"unit_of_measurement": "%", "state_class": "measurement"})
    hass.states.async_set("sensor.cap2", "10000", {"unit_of_measurement": "Wh"})
    hass.config.components.add("energy")
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": SOURCES}))):
        await setup(hass, entry)
    hub = entry.runtime_data.hub
    assert hub.battery_power() == -500            # -800 W laden + 300 W ontladen
    assert hub.battery_soc() == 67                # (40 % x 5 kWh + 80 % x 10 kWh) / 15 kWh
    hass.states.async_set("sensor.cap2", "unavailable")
    assert hub.battery_soc() == 60                # capaciteit onbekend: gewoon gemiddelde
    hass.states.async_set("sensor.soc1", "unavailable")
    assert hub.battery_soc() is None
    reg = er.async_get(hass)
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_battery_power")
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_battery_soc")


async def test_no_battery_sensors_without_batteries_in_the_energy_dashboard(hass, entry, admin):
    await setup(hass, entry)
    reg = er.async_get(hass)
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_battery_power") is None
    assert reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_battery_soc") is None


def test_start_has_summed_battery_gauges_in_energy_colours():
    ids = {"msh_battery_power": "sensor.bp", "msh_battery_soc": "sensor.bs"}
    cards = build_start(lambda d, u: ids.get(u))["views"][0]["sections"][0]["cards"]
    power = next(c for c in cards if c.get("entity") == "sensor.bp")
    assert power["needle"] and power["segments"] == [
        {"from": -5000, "color": "#f06292"}, {"from": 0, "color": "#4db6ac"}]      # laden roze, ontladen blauwgroen
    assert "tap_action" not in power
    soc = next(c for c in cards if c.get("entity") == "sensor.bs")
    assert soc["type"] == "gauge" and soc["max"] == 100


def test_solar_is_read_from_the_energy_dashboard():
    from custom_components.mijnslimhuis.battery import extract_solar

    sources = [
        {"type": "solar", "stat_energy_from": "sensor.pv1_energy", "stat_rate": "sensor.pv1_power"},
        {"type": "solar", "stat_energy_from": "sensor.pv2_energy"},
        {"type": "solar", "stat_energy_from": "external:stat"},          # geen entiteit: negeren
        {"type": "grid"},
    ]
    assert extract_solar(sources) == (("sensor.pv1_energy", "sensor.pv2_energy"), ("sensor.pv1_power",))


async def test_hub_uses_solar_from_the_energy_dashboard_and_ignores_own_sensors(hass, entry, admin):
    hass.config.components.add("energy")
    own = {"type": "solar", "stat_energy_from": "sensor.mijn_slim_huis_solar_energy"}
    real = [
        {"type": "solar", "stat_energy_from": "sensor.pv1_energy", "stat_rate": "sensor.pv1_power"},
        {"type": "solar", "stat_energy_from": "sensor.pv2_energy", "stat_rate": "sensor.pv2_power"},
    ]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": real}))):
        await setup(hass, entry)
    hub = entry.runtime_data.hub
    assert hub.solar_energy_ids == ("sensor.pv1_energy", "sensor.pv2_energy")
    assert hub.solar_power_ids == ("sensor.pv1_power", "sensor.pv2_power")

    # zelf aangemaakte som in het Energiedashboard (zoals eerdere versies instelden): niet meetellen
    reg = er.async_get(hass)
    own_id = reg.async_get_entity_id("sensor", "mijnslimhuis", "msh_solar_energy")
    own["stat_energy_from"] = own_id
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": [own]}))):
        assert await hub.async_load_energy() is True
    assert own_id not in hub.solar_energy_ids


async def test_legacy_solar_options_still_work_until_the_energy_dashboard_has_solar(hass, entry, admin):
    hass.config_entries.async_update_entry(entry, options={"solar_energy": ["sensor.old_energy"]})
    await setup(hass, entry)
    assert entry.runtime_data.hub.solar_energy_ids == ("sensor.old_energy",)


async def test_solar_power_from_the_same_device_when_the_energy_dashboard_has_no_watt(hass, entry, admin):
    """Alleen kWh-sensoren bij Zonnepanelen: vermogen komt van hetzelfde apparaat, fasen niet."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    hass.config.components.add("energy")
    devreg, reg = dr.async_get(hass), er.async_get(hass)
    for name in ("beneden", "boven"):
        dev = devreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", name)})
        reg.async_get_or_create("sensor", "test", f"{name}_e", suggested_object_id=f"{name}_export",
                                device_id=dev.id, original_device_class="energy")
        reg.async_get_or_create("sensor", "test", f"{name}_p", suggested_object_id=f"{name}_power",
                                device_id=dev.id, original_device_class="power")
        reg.async_get_or_create("sensor", "test", f"{name}_p_l1", suggested_object_id=f"{name}_power_l1",
                                device_id=dev.id, original_device_class="power")
    sources = [{"type": "solar", "stat_energy_from": "sensor.beneden_export"},
               {"type": "solar", "stat_energy_from": "sensor.boven_export"}]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": sources}))):
        await setup(hass, entry)
    assert entry.runtime_data.hub.solar_power_ids == ("sensor.beneden_power", "sensor.boven_power")
