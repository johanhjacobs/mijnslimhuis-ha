"""P1-herkenning tegen het echte entiteitenregister."""
from homeassistant.helpers import entity_registry as er

from custom_components.mijnslimhuis.p1 import discover_p1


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
