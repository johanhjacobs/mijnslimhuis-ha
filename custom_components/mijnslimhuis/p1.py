"""Herkent de P1-meter (HomeWizard of DSMR) via het entiteitenregister.

De sleutels zijn nagekeken in de broncode van homewizard en dsmr in Home Assistant:
- HomeWizard: unique_id = "<producttype>_<serienummer>_<key>"; de P1-meter heeft
  producttype HWE-P1. Het vermogen (active_power_w) heeft GEEN translation_key,
  daarom matchen we op unique_id.
- DSMR: translation_key per sensor.
"""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@dataclass(frozen=True)
class P1Sources:
    """Welke entiteiten samen het net beschrijven."""

    kind: str
    energy_import: tuple[str, ...]
    energy_export: tuple[str, ...]
    power_plus: tuple[str, ...]   # afname (W of kW)
    power_minus: tuple[str, ...]  # teruglevering (alleen DSMR heeft die apart)

    @property
    def watched(self) -> tuple[str, ...]:
        return (*self.energy_import, *self.energy_export, *self.power_plus, *self.power_minus)


_HW_PREFIX = "HWE-P1_"
_HW_KEYS = {
    "import": "total_power_import_kwh",
    "export": "total_power_export_kwh",
    "power": "active_power_w",
}
_DSMR_KEYS = {
    "used1": "electricity_used_tariff_1",
    "used2": "electricity_used_tariff_2",
    "deliv1": "electricity_delivered_tariff_1",
    "deliv2": "electricity_delivered_tariff_2",
    "usage": "current_electricity_usage",
    "delivery": "current_electricity_delivery",
}

# Terugvaloptie: de entiteitnamen uit de oude golden machine (HA in het Nederlands).
_LEGACY_HOMEWIZARD = ("sensor.p1_meter_energie_import", "sensor.p1_meter_energie_export", "sensor.p1_meter_vermogen")
_LEGACY_DSMR = {
    "used": ("sensor.electricity_meter_energieverbruik_tarief_1", "sensor.electricity_meter_energieverbruik_tarief_2"),
    "deliv": ("sensor.electricity_meter_energieproductie_tarief_1", "sensor.electricity_meter_energieproductie_tarief_2"),
    "usage": "sensor.electricity_meter_energieverbruik",
    "delivery": "sensor.electricity_meter_energieproductie",
}


def discover_p1(hass: HomeAssistant) -> P1Sources | None:
    reg = er.async_get(hass)
    hw: dict[str, str] = {}
    ds: dict[str, str] = {}
    for ent in sorted(reg.entities.values(), key=lambda e: e.entity_id):
        if ent.disabled_by or ent.domain != "sensor":
            continue
        if ent.platform == "homewizard" and (ent.unique_id or "").startswith(_HW_PREFIX):
            for name, key in _HW_KEYS.items():
                if ent.unique_id.endswith(f"_{key}"):
                    hw.setdefault(name, ent.entity_id)
        elif ent.platform == "dsmr" and ent.translation_key:
            for name, key in _DSMR_KEYS.items():
                if ent.translation_key == key:
                    ds.setdefault(name, ent.entity_id)

    if hw.get("import") and hw.get("power"):
        return P1Sources(
            "homewizard",
            (hw["import"],),
            (hw["export"],) if hw.get("export") else (),
            (hw["power"],),
            (),
        )
    if ds.get("used1") and ds.get("used2") and ds.get("usage"):
        return P1Sources(
            "dsmr",
            (ds["used1"], ds["used2"]),
            tuple(x for x in (ds.get("deliv1"), ds.get("deliv2")) if x),
            (ds["usage"],),
            (ds["delivery"],) if ds.get("delivery") else (),
        )

    # Terugval op bekende namen
    def has(eid: str) -> bool:
        return hass.states.get(eid) is not None

    if has(_LEGACY_HOMEWIZARD[0]) and has(_LEGACY_HOMEWIZARD[2]):
        return P1Sources(
            "homewizard",
            (_LEGACY_HOMEWIZARD[0],),
            (_LEGACY_HOMEWIZARD[1],) if has(_LEGACY_HOMEWIZARD[1]) else (),
            (_LEGACY_HOMEWIZARD[2],),
            (),
        )
    if all(has(e) for e in _LEGACY_DSMR["used"]) and has(_LEGACY_DSMR["usage"]):
        return P1Sources(
            "dsmr",
            _LEGACY_DSMR["used"],
            tuple(e for e in _LEGACY_DSMR["deliv"] if has(e)),
            (_LEGACY_DSMR["usage"],),
            (_LEGACY_DSMR["delivery"],) if has(_LEGACY_DSMR["delivery"]) else (),
        )
    return None
