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
    # De teller voor daltarief (in Nederland altijd tarief 1). De meter schakelt zelf om, dus dit klopt ook in
    # Brabant en Limburg (dal vanaf 21:00) en op feestdagen. Leeg als de meter geen aparte tellers doorgeeft.
    dal_import: tuple[str, ...] = ()
    dal_export: tuple[str, ...] = ()

    @property
    def watched(self) -> tuple[str, ...]:
        return (*self.energy_import, *self.energy_export, *self.power_plus, *self.power_minus)


_HW_PREFIX = "HWE-P1_"
_HW_KEYS = {
    "import": "total_power_import_kwh",
    "export": "total_power_export_kwh",
    "power": "active_power_w",
    "import_dal": "total_power_import_t1_kwh",
    "export_dal": "total_power_export_t1_kwh",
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
            (hw["import_dal"],) if hw.get("import_dal") else (),
            (hw["export_dal"],) if hw.get("export_dal") else (),
        )
    if ds.get("used1") and ds.get("used2") and ds.get("usage"):
        return P1Sources(
            "dsmr",
            (ds["used1"], ds["used2"]),
            tuple(x for x in (ds.get("deliv1"), ds.get("deliv2")) if x),
            (ds["usage"],),
            (ds["delivery"],) if ds.get("delivery") else (),
            (ds["used1"],),
            (ds["deliv1"],) if ds.get("deliv1") else (),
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
            _LEGACY_DSMR["used"][:1],
            tuple(e for e in _LEGACY_DSMR["deliv"][:1] if has(e)),
        )
    return None


@dataclass(frozen=True)
class Phases:
    """Vermogen en voltage per fase van de P1-meter, voor het grafiekje Fases op Start."""

    items: tuple[dict[str, str | None], ...] = ()   # {name, plus, minus, volt}; minus alleen bij DSMR
    disabled: bool = False                            # de meter heeft ze wel, maar ze staan uit (standaard bij DSMR)
    volt_disabled: bool = False                       # hetzelfde voor het voltage (standaard uit bij HomeWizard en DSMR)


# HomeWizard: één sensor per fase (negatief = verkoop). DSMR: inkoop en verkoop apart, standaard uitgeschakeld.
_HW_PHASE = "_active_power_l{}_w"
_DSMR_PHASE = "instantaneous_active_power_l{}_{}"
_HW_VOLT = "_active_voltage_l{}_v"
_DSMR_VOLT = "instantaneous_voltage_l{}"


def discover_phases(hass: HomeAssistant, p1: P1Sources | None) -> Phases:
    """De fasesensoren van hetzelfde apparaat als de gevonden P1-meter. Een fase die de meter niet heeft
    (aansluiting met één fase) komt er niet in."""
    reg = er.async_get(hass)
    main = reg.async_get(p1.power_plus[0]) if p1 else None
    if main is None or main.device_id is None:
        return Phases()
    entries = er.async_entries_for_device(reg, main.device_id, include_disabled_entities=True)
    items: list[dict[str, str | None]] = []
    disabled = volt_disabled = False
    for n in (1, 2, 3):
        plus = minus = volt = None
        for ent in entries:
            if ent.domain != "sensor" or ent.platform != main.platform:
                continue
            if ent.platform == "homewizard":
                is_plus, is_minus = (ent.unique_id or "").endswith(_HW_PHASE.format(n)), False
                is_volt = (ent.unique_id or "").endswith(_HW_VOLT.format(n))
            else:
                is_plus = ent.translation_key == _DSMR_PHASE.format(n, "positive")
                is_minus = ent.translation_key == _DSMR_PHASE.format(n, "negative")
                is_volt = ent.translation_key == _DSMR_VOLT.format(n)
            if is_volt:
                if ent.disabled_by:
                    volt_disabled = True
                else:
                    volt = ent.entity_id
                continue
            if not (is_plus or is_minus):
                continue
            if ent.disabled_by:
                disabled = True
            elif is_plus:
                plus = ent.entity_id
            else:
                minus = ent.entity_id
        if plus:
            items.append({"name": f"L{n}", "plus": plus, "minus": minus, "volt": volt})
    return Phases(tuple(items), disabled, volt_disabled)
