"""De hele integratie laden in een echte Home Assistant."""
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity_component import async_update_entity
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import setup


def _entity_id(hass, domain, unique_id):
    return er.async_get(hass).async_get_entity_id(domain, "mijnslimhuis", unique_id)


async def test_loads_and_creates_all_entities(hass, entry, admin):
    await setup(hass, entry)
    expected = {
        "sensor": ["net_import", "net_export", "net_power", "solar_energy", "solar_power", "solar_self_use", "house_power",
                   "forecast_today_remaining", "forecast_tomorrow", "cpu_temp", "disk_free", "booted", "last_backup",
                   "solar_today", "updates_available", "temp_access_until"],
        "binary_sensor": ["p1_online", "restart_required", "cloudflare_tunnel", "solar_above"],  # zon ook zonder dynamische prijs
        "button": ["button_backup", "button_updates_now", "button_reboot", "button_shutdown", "button_temp_access_start", "button_temp_access_stop"],
        "switch": ["switch_remote_access", "switch_auto_updates", "switch_show_admin_fields"],
    }
    missing = []
    for domain, keys in expected.items():
        for key in keys:
            uid = key if key.startswith(("button_", "switch_")) else f"msh_{key}"
            uid = f"msh_{key}" if key.startswith(("button_", "switch_")) else uid
            if _entity_id(hass, domain, uid) is None:
                missing.append((domain, uid))
    assert not missing


async def test_homewizard_values_flow_through(hass, entry, admin):
    reg = er.async_get(hass)
    imp = reg.async_get_or_create("sensor", "homewizard", "HWE-P1_x_total_power_import_kwh", suggested_object_id="p1_import")
    exp = reg.async_get_or_create("sensor", "homewizard", "HWE-P1_x_total_power_export_kwh", suggested_object_id="p1_export")
    pwr = reg.async_get_or_create("sensor", "homewizard", "HWE-P1_x_active_power_w", suggested_object_id="p1_power")
    hass.states.async_set(imp.entity_id, "1234.5", {"unit_of_measurement": "kWh"})
    hass.states.async_set(exp.entity_id, "567.25", {"unit_of_measurement": "kWh"})
    hass.states.async_set(pwr.entity_id, "-1200", {"unit_of_measurement": "W"})
    # twee omvormers, een in Wh, een in kWh; een slaapt (unavailable)
    reg.async_get_or_create("sensor", "test", "inv1_e", suggested_object_id="inv1_energy")
    reg.async_get_or_create("sensor", "test", "inv2_e", suggested_object_id="inv2_energy")
    reg.async_get_or_create("sensor", "test", "inv1_p", suggested_object_id="inv1_power")
    reg.async_get_or_create("sensor", "test", "inv2_p", suggested_object_id="inv2_power")
    hass.states.async_set("sensor.inv1_energy", "2000", {"unit_of_measurement": "Wh"})
    hass.states.async_set("sensor.inv2_energy", "3.5", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.inv1_power", "3000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.inv2_power", "unavailable")
    entry_options = {"solar_energy": ["sensor.inv1_energy", "sensor.inv2_energy"],
                     "solar_power": ["sensor.inv1_power", "sensor.inv2_power"]}
    hass.config_entries.async_update_entry(entry, options=entry_options)
    await setup(hass, entry)

    def state(uid):
        return hass.states.get(_entity_id(hass, "sensor", uid)).state

    assert state("msh_net_import") == "1234.5"
    assert state("msh_net_export") == "567.25"
    assert state("msh_net_power") == "-1200.0"
    assert state("msh_solar_energy") == "5.5"
    assert state("msh_solar_power") == "3000.0"      # slapende omvormer telt als 0
    assert state("msh_solar_self_use") == "1800.0"   # 3000 W opwek - 1200 W export

    hass.states.async_set(pwr.entity_id, "400", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert state("msh_net_power") == "400.0"
    assert state("msh_solar_self_use") == "3000.0"


async def test_options_flow_saves_admin_user_and_has_no_solar_fields(hass, entry, admin):
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    assert not {"solar_energy", "solar_power"} & {str(k) for k in result["data_schema"].schema}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"admin_user": "beheer"}
    )
    assert result["type"] == "create_entry"
    assert entry.options["admin_user"] == "beheer"
    await hass.async_block_till_done()                       # de integratie herlaadt nog


async def test_config_flow_creates_entry_and_allows_only_one(hass):
    result = await hass.config_entries.flow.async_init("mijnslimhuis", context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input={})
    assert result["type"] == "create_entry"
    again = await hass.config_entries.flow.async_init("mijnslimhuis", context={"source": "user"})
    assert again["type"] == "abort"


async def test_solar_power_negative_meter(hass, entry):
    """Opwek als negatief vermogen (kWh-meter) telt positief mee in Zonvermogen en Huisverbruik."""
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "test", "m_p", suggested_object_id="meter_power")
    hass.states.async_set("sensor.meter_power", "-450", {"unit_of_measurement": "W"})
    hass.config_entries.async_update_entry(entry, options={"solar_power": ["sensor.meter_power"]})
    await setup(hass, entry)
    sid = _entity_id(hass, "sensor", "msh_solar_power")
    assert hass.states.get(sid).state == "450.0"
    hass.states.async_set("sensor.meter_power", "12", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert hass.states.get(sid).state == "0.0"


async def test_slimmelezer_values_flow_through(hass, entry, admin, freezer):
    """SlimmeLezer via ESPHome: tarieven opgeteld, kW wordt W, en online zolang er nog iets verandert."""
    reg = er.async_get(hass)
    lezer = MockConfigEntry(domain="esphome")
    lezer.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=lezer.entry_id, identifiers={("esphome", "lezer")})
    eid = {}
    for naam, waarde, eenheid in (
        ("Energy Consumed Tariff 1", "1000.5", "kWh"), ("Energy Consumed Tariff 2", "2000.25", "kWh"),
        ("Energy Produced Tariff 1", "100", "kWh"), ("Energy Produced Tariff 2", "300", "kWh"),
        ("Power Consumed", "0.0", "kW"), ("Power Produced", "1.234", "kW"), ("Voltage Phase 1", "230.1", "V"),
    ):
        eid[naam] = reg.async_get_or_create("sensor", "esphome", f"AA:BB:CC:DD:EE:FF/0/sensor/{naam}", config_entry=lezer, device_id=dev.id).entity_id
        hass.states.async_set(eid[naam], waarde, {"unit_of_measurement": eenheid})
    await setup(hass, entry)
    stand = lambda uid: float(hass.states.get(_entity_id(hass, "sensor", uid)).state)  # noqa: E731
    assert (stand("msh_net_import"), stand("msh_net_export"), stand("msh_net_power")) == (3000.75, 400, -1234)
    online = _entity_id(hass, "binary_sensor", "msh_p1_online")
    freezer.tick(3600)
    hass.states.async_set(eid["Voltage Phase 1"], "229.8", {"unit_of_measurement": "V"})      # inkoop blijft een uur op 0
    await async_update_entity(hass, online)
    assert hass.states.get(online).state == "on"
    freezer.tick(3600)
    await async_update_entity(hass, online)
    assert hass.states.get(online).state == "off"
