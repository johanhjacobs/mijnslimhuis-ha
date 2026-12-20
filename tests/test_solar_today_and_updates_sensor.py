"""Dagteller zon en de sensor Updates beschikbaar."""
from datetime import timedelta

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import setup


def eid(hass, uid):
    return er.async_get(hass).async_get_entity_id("sensor", "mijnslimhuis", uid)


async def test_daily_solar_resets_at_midnight_and_survives_meter_reset(hass, entry, admin, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-10 12:00:00+01:00")
    hass.states.async_set("sensor.inv", "100", {"unit_of_measurement": "kWh"})
    hass.config_entries.async_update_entry(entry, options={"solar_energy": ["sensor.inv"]})
    await setup(hass, entry)
    sid = eid(hass, "msh_solar_today")
    assert hass.states.get(sid).state == "0.0"

    hass.states.async_set("sensor.inv", "103.5", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.5"

    freezer.move_to("2026-12-11 00:00:10+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "0.0"       # nieuwe dag: weer vanaf 0

    hass.states.async_set("sensor.inv", "105", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "1.5"

    hass.states.async_set("sensor.inv", "2", {"unit_of_measurement": "kWh"})   # omvormer teruggezet
    await hass.async_block_till_done()
    assert float(hass.states.get(sid).state) >= 0


async def test_daily_solar_with_a_today_sensor_that_resets_at_night(hass, entry, admin, freezer):
    """Zoals bij de eigen HA: sensor.solar_boven_energy_today gaat 's nachts naar 0."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-10 12:00:00+01:00")
    hass.states.async_set("sensor.solar_boven_energy_today", "2.0", {"unit_of_measurement": "kWh"})
    hass.config_entries.async_update_entry(entry, options={"solar_energy": ["sensor.solar_boven_energy_today"]})
    await setup(hass, entry)
    sid = eid(hass, "msh_solar_today")
    assert hass.states.get(sid).state == "2.0"        # opbrengst van vandaag telt meteen mee

    hass.states.async_set("sensor.solar_boven_energy_today", "3.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.0"

    freezer.move_to("2026-12-11 00:00:10+01:00")
    hass.states.async_set("sensor.solar_boven_energy_today", "0", {"unit_of_measurement": "kWh"})
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "0.0"

    hass.states.async_set("sensor.solar_boven_energy_today", "1.2", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "1.2"

    hass.states.async_set("sensor.solar_boven_energy_today", "unavailable")      # omvormer uit
    await hass.async_block_till_done()
    hass.states.async_set("sensor.solar_boven_energy_today", "1.7", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "1.7"


async def test_daily_solar_keeps_value_when_inverter_goes_offline(hass, entry, admin, freezer):
    """GoodWe/ESPHome: na zonsondergang wordt de bron unavailable; de dagteller blijft staan."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-10 12:00:00+01:00")
    hass.states.async_set("sensor.goodwe_opbrengst_vandaag", "1.0", {"unit_of_measurement": "kWh"})
    hass.config_entries.async_update_entry(entry, options={"solar_energy": ["sensor.goodwe_opbrengst_vandaag"]})
    await setup(hass, entry)
    sid = eid(hass, "msh_solar_today")
    hass.states.async_set("sensor.goodwe_opbrengst_vandaag", "3.4", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.4"

    freezer.move_to("2026-12-10 16:45:00+01:00")
    hass.states.async_set("sensor.goodwe_opbrengst_vandaag", "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.4"        # niet 'unavailable'

    freezer.move_to("2026-12-11 00:00:10+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "0.0"        # nieuwe dag, omvormer nog uit

    hass.states.async_set("sensor.goodwe_opbrengst_vandaag", "0.2", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "0.2"


async def test_daily_solar_unavailable_without_sources(hass, entry, admin):
    await setup(hass, entry)
    assert hass.states.get(eid(hass, "msh_solar_today")).state == "unavailable"


async def test_forecast_sensors_sum_all_planes(hass, entry, admin):
    reg = er.async_get(hass)
    for i, (kwh_today, wh_tom) in enumerate([("4.2", "6100"), ("1.3", "2000")]):
        t = reg.async_get_or_create("sensor", "forecast_solar", f"fc{i}_today", suggested_object_id=f"today_{i}",
                                    translation_key="energy_production_today_remaining")
        m = reg.async_get_or_create("sensor", "forecast_solar", f"fc{i}_tom", suggested_object_id=f"tom_{i}",
                                    translation_key="energy_production_tomorrow")
        hass.states.async_set(t.entity_id, kwh_today, {"unit_of_measurement": "kWh"})
        hass.states.async_set(m.entity_id, wh_tom, {"unit_of_measurement": "Wh"})
    await setup(hass, entry)
    assert hass.states.get(eid(hass, "msh_forecast_today_remaining")).state == "5.5"
    assert hass.states.get(eid(hass, "msh_forecast_tomorrow")).state == "8.1"


async def test_forecast_sensors_prefer_solcast(hass, entry, admin):
    reg = er.async_get(hass)
    for platform, key_today, key_tom, today, tom in (
            ("forecast_solar", "energy_production_today_remaining", "energy_production_tomorrow", "4.2", "6.1"),
            ("solcast_solar", "forecast_remaining_today", "total_kwh_forecast_tomorrow", "3.4", "5.0")):
        t = reg.async_get_or_create("sensor", platform, f"{platform}_today", suggested_object_id=f"{platform}_today",
                                    translation_key=key_today)
        m = reg.async_get_or_create("sensor", platform, f"{platform}_tom", suggested_object_id=f"{platform}_tom",
                                    translation_key=key_tom)
        hass.states.async_set(t.entity_id, today, {"unit_of_measurement": "kWh"})
        hass.states.async_set(m.entity_id, tom, {"unit_of_measurement": "kWh"})
    await setup(hass, entry)
    assert hass.states.get(eid(hass, "msh_forecast_today_remaining")).state == "3.4"     # alleen Solcast
    assert hass.states.get(eid(hass, "msh_forecast_tomorrow")).state == "5.0"


async def test_updates_sensor_counts_and_advises(hass, entry, admin):
    await setup(hass, entry)
    sid = eid(hass, "msh_updates_available")
    assert hass.states.get(sid).state == "0"
    hass.states.async_set("update.home_assistant_core_update", "on",
                          {"installed_version": "2026.11.3", "latest_version": "2026.12.0", "friendly_name": "Core"})
    hass.states.async_set("update.cloudflared", "on",
                          {"installed_version": "1.0", "latest_version": "1.1", "friendly_name": "Cloudflared"})
    await hass.async_block_till_done()
    st = hass.states.get(sid)
    assert st.state == "1"                                   # verse x.0 wacht, alleen de add-on kan
    assert st.attributes["te_installeren"] == ["update.cloudflared"]
    assert "even wachten" in st.attributes["lijst"]
    assert "wacht op 2026.12.1" in st.attributes["advies"]


async def test_solar_total_counts_increase_but_not_a_daily_counter_jumping_back_at_night(hass, entry, admin, freezer):
    """Klant 20-12: dagteller van de omvormer ging rond middernacht terug en weer op de oude stand;
    dat telde als opwek in het uur na 00:00. De totaalsensor telt toenames, maar niet in het donker."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-10 12:00:00+01:00")
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 12.0})
    hass.states.async_set("sensor.omvormer_dagelijkse_opbrengst", "2.0", {"unit_of_measurement": "kWh"})
    hass.config_entries.async_update_entry(entry, options={"solar_energy": ["sensor.omvormer_dagelijkse_opbrengst"]})
    await setup(hass, entry)
    sid = eid(hass, "msh_solar_energy")
    assert hass.states.get(sid).state == "2.0"          # begint bij de som van de standen (geen sprong)

    hass.states.async_set("sensor.omvormer_dagelijkse_opbrengst", "3.5", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.5"

    hass.states.async_set("sun.sun", "below_horizon", {"elevation": -40.0})
    for v in ("0", "3.5", "0"):                         # terug, weer de oude stand, weer terug
        hass.states.async_set("sensor.omvormer_dagelijkse_opbrengst", v, {"unit_of_measurement": "kWh"})
        await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.5"

    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 5.0})
    hass.states.async_set("sensor.omvormer_dagelijkse_opbrengst", "0.4", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "3.9"
