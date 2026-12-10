"""Herkent de P1-meter (HomeWizard of DSMR) via het entiteitenregister."""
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


# TE VERIFIEREN op de golden machine (zie README): translation_keys per platform.
_HOMEWIZARD = {
    "import": "total_energy_import_kwh",
    "export": "total_energy_export_kwh",
    "power": "active_power_w",
}
_DSMR = {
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
    found: dict[str, dict[str, str]] = {"homewizard": {}, "dsmr": {}}
    for ent in reg.entities.values():
        if ent.disabled_by or not ent.translation_key or ent.platform not in found:
            continue
        found[ent.platform][ent.translation_key] = ent.entity_id

    hw = {k: found["homewizard"].get(v) for k, v in _HOMEWIZARD.items()}
    if hw["import"] and hw["power"]:
        return P1Sources(
            "homewizard", (hw["import"],), (hw["export"],) if hw["export"] else (), (hw["power"],), ()
        )

    d = {k: found["dsmr"].get(v) for k, v in _DSMR.items()}
    if d["used1"] and d["used2"] and d["usage"]:
        return P1Sources(
            "dsmr",
            (d["used1"], d["used2"]),
            tuple(x for x in (d["deliv1"], d["deliv2"]) if x),
            (d["usage"],),
            (d["delivery"],) if d["delivery"] else (),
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
