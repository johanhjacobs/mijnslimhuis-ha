"""Energiedashboard-koppeling, batterijmeter en de optie voor huisverbruik."""
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.helpers import entity_registry as er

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


async def test_solar_power_only_from_the_energy_dashboard(hass, entry, admin):
    """Voorspelbaar (Johan 20-12): alleen wat in Energie staat, niets erbij zoeken; omvormers opgeteld."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    hass.config.components.add("energy")
    devreg, reg = dr.async_get(hass), er.async_get(hass)
    for name in ("beneden", "boven"):
        dev = devreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", name)})
        reg.async_get_or_create("sensor", "test", f"{name}_e", suggested_object_id=f"{name}_export",
                                device_id=dev.id, original_device_class="energy")
        reg.async_get_or_create("sensor", "test", f"{name}_p", suggested_object_id=f"{name}_power",
                                device_id=dev.id, original_device_class="power")
    only_kwh = [{"type": "solar", "stat_energy_from": "sensor.beneden_export"},
                {"type": "solar", "stat_energy_from": "sensor.boven_export"}]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": only_kwh}))):
        await setup(hass, entry)
    hub = entry.runtime_data.hub
    assert hub.solar_energy_ids == ("sensor.beneden_export", "sensor.boven_export")
    assert hub.solar_power_ids == ()          # geen vermogen in Energie: geen vermogen

    with_w = [{**src, "stat_rate": src["stat_energy_from"].replace("export", "power")} for src in only_kwh]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": with_w}))):
        await hub.async_load_energy()
    assert hub.solar_power_ids == ("sensor.beneden_power", "sensor.boven_power")


async def test_soc_from_the_battery_device_when_the_energy_dashboard_has_none(hass, entry, admin):
    """Geen laadniveau in het Energiedashboard: de batterijsensor (%) van hetzelfde apparaat."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    hass.config.components.add("energy")
    devreg, reg = dr.async_get(hass), er.async_get(hass)
    dev = devreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "accu")})
    reg.async_get_or_create("sensor", "test", "accu_p", suggested_object_id="accu_power", device_id=dev.id)
    reg.async_get_or_create("sensor", "test", "accu_soc", suggested_object_id="accu_soc", device_id=dev.id)
    hass.states.async_set("sensor.accu_power", "-300", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.accu_soc", "62", {"unit_of_measurement": "%", "device_class": "battery"})
    sources = [{"type": "battery", "stat_energy_from": "sensor.x", "stat_energy_to": "sensor.y",
                "stat_rate": "sensor.accu_power"}]
    with patch("homeassistant.components.energy.data.async_get_manager",
               AsyncMock(return_value=_manager({"energy_sources": sources}))):
        await setup(hass, entry)
    assert entry.runtime_data.hub.battery_socs == ("sensor.accu_soc",)
    assert entry.runtime_data.hub.battery_soc() == 62
