"""P1-herkenning tegen het echte entiteitenregister."""
import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mijnslimhuis.p1 import Phases, discover_p1, discover_phases, last_reported


def _add(hass, platform, unique_id, object_id, **kw):
    return er.async_get(hass).async_get_or_create("sensor", platform, unique_id, suggested_object_id=object_id, **kw)


async def test_homewizard_p1_found_by_unique_id(hass):
    # unique_id = "<producttype>_<serienummer>_<key>": het vermogen heeft geen translation_key
    imp = _add(hass, "homewizard", "HWE-P1_abc123_total_power_import_kwh", "p1_import", translation_key="total_energy_import_kwh")
    exp = _add(hass, "homewizard", "HWE-P1_abc123_total_power_export_kwh", "p1_export", translation_key="total_energy_export_kwh")
    pwr = _add(hass, "homewizard", "HWE-P1_abc123_active_power_w", "p1_power")
    _add(hass, "homewizard", "HWE-P1_abc123_active_power_l1_w", "p1_l1", translation_key="active_power_phase_w")
    p1 = discover_p1(hass)
    assert p1 is not None and p1.kind == "homewizard"
    assert p1.energy_import == (imp.entity_id,)
    assert p1.energy_export == (exp.entity_id,)
    assert p1.power_plus == (pwr.entity_id,)


async def test_low_tariff_counter_of_homewizard(hass):
    for key in ("import", "export", "import_t1", "import_t2", "export_t1", "export_t2"):
        _add(hass, "homewizard", f"HWE-P1_abc_total_power_{key}_kwh", key)
    _add(hass, "homewizard", "HWE-P1_abc_active_power_w", "power")
    p1 = discover_p1(hass)
    assert (p1.energy_import, p1.energy_export) == (("sensor.import",), ("sensor.export",))
    assert (p1.dal_import, p1.dal_export) == (("sensor.import_t1",), ("sensor.export_t1",))


async def test_homewizard_kwh_meter_is_not_a_p1(hass):
    """Een HomeWizard kWh-meter op de omvormer mag niet als hoofdmeter gelden."""
    _add(hass, "homewizard", "HWE-KWH1_abc123_total_power_import_kwh", "kwh_import")
    _add(hass, "homewizard", "HWE-KWH1_abc123_active_power_w", "kwh_power")
    assert discover_p1(hass) is None


async def test_dsmr_found_by_translation_key(hass):
    ids = {}
    for key in (
        "electricity_used_tariff_1", "electricity_used_tariff_2",
        "electricity_delivered_tariff_1", "electricity_delivered_tariff_2",
        "current_electricity_usage", "current_electricity_delivery",
    ):
        ids[key] = _add(hass, "dsmr", f"dsmr_{key}", key, translation_key=key).entity_id
    p1 = discover_p1(hass)
    assert p1 is not None and p1.kind == "dsmr"
    assert p1.energy_import == (ids["electricity_used_tariff_1"], ids["electricity_used_tariff_2"])
    assert p1.energy_export == (ids["electricity_delivered_tariff_1"], ids["electricity_delivered_tariff_2"])
    assert p1.power_plus == (ids["current_electricity_usage"],)
    assert p1.power_minus == (ids["current_electricity_delivery"],)


async def test_disabled_entities_are_ignored(hass):
    reg = er.async_get(hass)
    e = _add(hass, "homewizard", "HWE-P1_abc123_active_power_w", "p1_power")
    _add(hass, "homewizard", "HWE-P1_abc123_total_power_import_kwh", "p1_import")
    reg.async_update_entity(e.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    assert discover_p1(hass) is None


async def test_legacy_names_as_fallback(hass):
    hass.states.async_set("sensor.p1_meter_energie_import", "10", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.p1_meter_vermogen", "100", {"unit_of_measurement": "W"})
    p1 = discover_p1(hass)
    assert p1 is not None and p1.kind == "homewizard"
    assert p1.power_plus == ("sensor.p1_meter_vermogen",)


async def test_nothing_found(hass):
    assert discover_p1(hass) is None


def _device(hass, platform):
    entry = MockConfigEntry(domain=platform)
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(platform, "p1")})
    return {"config_entry": entry, "device_id": dev.id}


async def test_phases_of_homewizard_p1(hass):
    kw = _device(hass, "homewizard")
    _add(hass, "homewizard", "HWE-P1_abc_total_power_import_kwh", "imp", **kw)
    _add(hass, "homewizard", "HWE-P1_abc_active_power_w", "power", **kw)
    ids = [_add(hass, "homewizard", f"HWE-P1_abc_active_power_l{n}_w", f"l{n}", **kw).entity_id for n in (1, 2, 3)]
    # een andere meter (omvormer) heeft ook fases, die tellen niet
    _add(hass, "homewizard", "HWE-KWH3_x_active_power_l1_w", "a_kwh_l1", **_device(hass, "homewizard_x"))
    phases = discover_phases(hass, discover_p1(hass))
    assert phases == Phases(tuple({"name": f"L{n}", "plus": i, "minus": None, "volt": None} for n, i in enumerate(ids, 1)), False)
    # het voltage staat bij HomeWizard standaard uit
    volts = [_add(hass, "homewizard", f"HWE-P1_abc_active_voltage_l{n}_v", f"v{n}", disabled_by=er.RegistryEntryDisabler.INTEGRATION, **kw).entity_id
             for n in (1, 2, 3)]
    phases = discover_phases(hass, discover_p1(hass))
    assert (phases.disabled, phases.volt_disabled, phases.items[0]["volt"]) == (False, True, None)
    for v in volts:
        er.async_get(hass).async_update_entity(v, disabled_by=None)
    phases = discover_phases(hass, discover_p1(hass))
    assert [p["volt"] for p in phases.items] == volts and not phases.volt_disabled


async def test_phases_of_dsmr_disabled_and_single_phase(hass):
    kw = _device(hass, "dsmr")
    for key in ("electricity_used_tariff_1", "electricity_used_tariff_2", "current_electricity_usage"):
        _add(hass, "dsmr", f"d_{key}", key, translation_key=key, **kw)
    keys = [f"instantaneous_active_power_l1_{x}" for x in ("positive", "negative")]
    ents = [_add(hass, "dsmr", f"d_{k}", k, translation_key=k, disabled_by=er.RegistryEntryDisabler.INTEGRATION, **kw) for k in keys]
    assert discover_phases(hass, discover_p1(hass)) == Phases((), True)
    for e in ents:
        er.async_get(hass).async_update_entity(e.entity_id, disabled_by=None)
    assert discover_phases(hass, discover_p1(hass)) == Phases(
        ({"name": "L1", "plus": ents[0].entity_id, "minus": ents[1].entity_id, "volt": None},), False)
    volt = _add(hass, "dsmr", "d_volt", "volt", translation_key="instantaneous_voltage_l1", **kw)
    assert discover_phases(hass, discover_p1(hass)).items[0]["volt"] == volt.entity_id


async def test_no_phases_without_p1(hass):
    assert discover_phases(hass, None) == Phases()


# ---- SlimmeLezer van Zuidwijk (ESPHome) ----
NAMEN = ("Energy Consumed Tariff 1", "Energy Consumed Tariff 2", "Energy Produced Tariff 1", "Energy Produced Tariff 2",
         "Power Consumed", "Power Produced", "Energy Consumed Luxembourg", "Voltage Phase 1", "SlimmeLezer Uptime",
         *(f"Power {x} Phase {n}" for n in (1, 2, 3) for x in ("Consumed", "Produced")))


def _nieuw(naam):
    return f"AA:BB:CC:DD:EE:FF/0/sensor/{naam}"


def _oud(naam):
    return f"AA:BB:CC:DD:EE:FF-sensor-{naam.lower().replace(' ', '_')}"


def _slimmelezer(hass, uid=_nieuw, namen=NAMEN):
    kw = _device(hass, "esphome")
    return {n: _add(hass, "esphome", uid(n), f"lezer_{i}", **kw).entity_id for i, n in enumerate(namen)}


@pytest.mark.parametrize("uid", [_nieuw, _oud])
async def test_slimmelezer_found(hass, uid):
    """Op de naam in de lezer, in de oude en de nieuwe schrijfwijze van ESPHome; de entiteit-id doet er niet toe."""
    e = _slimmelezer(hass, uid)
    p1 = discover_p1(hass)
    assert p1.kind == "esphome"
    assert p1.energy_import == (e["Energy Consumed Tariff 1"], e["Energy Consumed Tariff 2"])
    assert p1.energy_export == (e["Energy Produced Tariff 1"], e["Energy Produced Tariff 2"])
    assert (p1.power_plus, p1.power_minus) == ((e["Power Consumed"],), (e["Power Produced"],))
    assert (p1.dal_import, p1.dal_export) == ((e["Energy Consumed Tariff 1"],), (e["Energy Produced Tariff 1"],))


async def test_other_esphome_device_is_not_a_p1(hass):
    """Een ander ESPHome-apparaat met een vermogen telt niet, ook niet samen met een tweede apparaat."""
    _slimmelezer(hass, namen=("Power Consumed", "Energy Consumed Tariff 1"))
    entry = MockConfigEntry(domain="esphome")
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("esphome", "ander")})
    _add(hass, "esphome", "11:22/0/sensor/Energy Consumed Tariff 2", "ander", config_entry=entry, device_id=dev.id)
    assert discover_p1(hass) is None


async def test_existing_meter_goes_before_slimmelezer(hass):
    _slimmelezer(hass)
    _add(hass, "homewizard", "HWE-P1_abc_total_power_import_kwh", "imp")
    _add(hass, "homewizard", "HWE-P1_abc_active_power_w", "power")
    assert discover_p1(hass).kind == "homewizard"


async def test_phases_of_slimmelezer(hass):
    """De lezer heeft altijd drie fases; bij een aansluiting met een fase blijven L2 en L3 onbekend."""
    e = _slimmelezer(hass)
    fase = lambda n: {"name": f"L{n}", "plus": e[f"Power Consumed Phase {n}"], "minus": e[f"Power Produced Phase {n}"], "volt": e.get(f"Voltage Phase {n}")}  # noqa: E731
    assert discover_phases(hass, discover_p1(hass)) == Phases((fase(1), fase(2), fase(3)), False)     # nog niets gemeld
    for naam, eid in e.items():
        hass.states.async_set(eid, "unknown" if naam.endswith(("Phase 2", "Phase 3")) else "0.1")
    assert discover_phases(hass, discover_p1(hass)) == Phases((fase(1),), False)


async def test_slimmelezer_reports_only_changes(hass, freezer):
    """Bij verkoop staat de inkoop urenlang op 0 zonder nieuwe melding: de meter leeft dan gewoon."""
    e = _slimmelezer(hass)
    p1 = discover_p1(hass)
    assert last_reported(hass, p1) is None
    begin = dt_util.utcnow()
    for naam in ("Power Consumed", "Power Produced", "Voltage Phase 1", "SlimmeLezer Uptime"):
        hass.states.async_set(e[naam], "0")
    freezer.tick(3600)
    hass.states.async_set(e["SlimmeLezer Uptime"], "3600")           # de lezer leeft, maar de meter zegt niets
    assert last_reported(hass, p1) == begin
    hass.states.async_set(e["Voltage Phase 1"], "231.2")
    assert last_reported(hass, p1) == dt_util.utcnow()
    hass.states.async_set(e["Voltage Phase 1"], "unavailable")
    assert last_reported(hass, p1) == begin
