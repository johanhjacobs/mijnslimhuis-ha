"""Per omvormer maar één opwekteller en één vermogen (Huawei bij een klant, 20-12)."""
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.mijnslimhuis.hub import one_per_device


async def test_huawei_counts_once(hass, entry):
    devreg, reg = dr.async_get(hass), er.async_get(hass)
    dev = devreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "omvormer")})
    mk = lambda uid, obj: reg.async_get_or_create("sensor", "huawei", uid, suggested_object_id=obj, device_id=dev.id).entity_id
    total, daily = mk("t", "omvormer_totale_opbrengst"), mk("d", "omvormer_dagelijkse_opbrengst")
    active, dc = mk("a", "omvormer_werkelijk_vermogen"), mk("i", "omvormer_ingangsvermogen")
    loose = "sensor.zonder_apparaat"
    assert one_per_device(reg, [daily, total, loose], "solar_energy") == [total, loose]
    assert one_per_device(reg, [total, daily], "solar_energy") == [total]
    assert one_per_device(reg, [dc, active], "solar_power") == [active]
    assert one_per_device(reg, [daily], "solar_energy") == [daily]      # alleen een dagteller: die dan wel
