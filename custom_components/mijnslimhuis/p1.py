"""Herkent de P1-meter (HomeWizard, DSMR of SlimmeLezer) via het entiteitenregister.

De sleutels zijn nagekeken in de broncode van homewizard en dsmr in Home Assistant:
- HomeWizard: unique_id = "<producttype>_<serienummer>_<key>"; de P1-meter heeft
  producttype HWE-P1. Het vermogen (active_power_w) heeft GEEN translation_key,
  daarom matchen we op unique_id.
- DSMR: translation_key per sensor.
- SlimmeLezer (zuidwijk.com) via ESPHome: de naam van de sensor zit in de unique_id, in Home Assistant altijd zoals
  hij in de lezer heet. Sinds 2026 "<mac>/<apparaat>/sensor/<Naam>", daarvoor "<mac>-sensor-<naam_met_streepjes>".
  De namen komen uit github.com/zuidwijk/dsmr (alle modellen gelijk) en staan ook in het voorbeeld van ESPHome zelf.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@dataclass(frozen=True)
class P1Sources:
    """Welke entiteiten samen het net beschrijven."""

    kind: str
    energy_import: tuple[str, ...]
    energy_export: tuple[str, ...]
    power_plus: tuple[str, ...]   # afname (W of kW)
    power_minus: tuple[str, ...]  # teruglevering (DSMR en SlimmeLezer hebben die apart)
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
_ESP_KEYS = {
    "used1": "energy_consumed_tariff_1",
    "used2": "energy_consumed_tariff_2",
    "deliv1": "energy_produced_tariff_1",
    "deliv2": "energy_produced_tariff_2",
    "usage": "power_consumed",
    "delivery": "power_produced",
}
_ESP_UNIQUE_ID = re.compile(r"(?:/sensor/|-sensor-)([^/@]+)(?:@\d+)?$")
# Wat rechtstreeks uit de meter komt; de wifi en de looptijd van de lezer zelf zeggen niets over de meter
_ESP_METER = re.compile(r"(energy|power)_(consumed|produced)|(voltage|current)_phase_\d")


def _esp_key(ent: er.RegistryEntry) -> str:
    """De naam van een ESPHome-sensor als sleutel, bijvoorbeeld "power_consumed"."""
    found = _ESP_UNIQUE_ID.search(ent.unique_id or "")
    return re.sub(r"[^a-z0-9]+", "_", found[1].lower()) if found else ""


# Terugvaloptie: de entiteitnamen uit de oude golden machine (HA in het Nederlands).
_LEGACY_HOMEWIZARD = ("sensor.p1_meter_energie_import", "sensor.p1_meter_energie_export", "sensor.p1_meter_vermogen")
_LEGACY_DSMR = {
    "used": ("sensor.electricity_meter_energieverbruik_tarief_1", "sensor.electricity_meter_energieverbruik_tarief_2"),
    "deliv": ("sensor.electricity_meter_energieproductie_tarief_1", "sensor.electricity_meter_energieproductie_tarief_2"),
    "usage": "sensor.electricity_meter_energieverbruik",
    "delivery": "sensor.electricity_meter_energieproductie",
}


def _two_tariffs(kind: str, keys: dict[str, str]) -> P1Sources | None:
    """Een meter met een teller per tarief, en inkoop en verkoop van nu apart."""
    if not (keys.get("used1") and keys.get("used2") and keys.get("usage")):
        return None
    return P1Sources(
        kind,
        (keys["used1"], keys["used2"]),
        tuple(x for x in (keys.get("deliv1"), keys.get("deliv2")) if x),
        (keys["usage"],),
        (keys["delivery"],) if keys.get("delivery") else (),
        (keys["used1"],),
        (keys["deliv1"],) if keys.get("deliv1") else (),
    )


def last_reported(hass: HomeAssistant, p1: P1Sources) -> datetime | None:
    """Wanneer de meter voor het laatst iets meldde, bij inkoop en verkoop apart de oudste van de twee.

    Via ESPHome geeft Home Assistant een waarde die gelijk blijft niet door: bij verkoop staat de inkoop urenlang
    op 0 zonder nieuwe melding. Daar telt daarom de nieuwste melding van alle metingen van de lezer. De spanning
    verandert vrijwel elke keer, dus een meter die stilvalt merken we nog steeds.
    """
    ids, nieuwste = (*p1.power_plus, *p1.power_minus), False
    if p1.kind == "esphome":
        reg = er.async_get(hass)
        if (main := reg.async_get(p1.power_plus[0])) and main.device_id:
            ids = tuple(e.entity_id for e in er.async_entries_for_device(reg, main.device_id)
                        if e.domain == "sensor" and _ESP_METER.match(_esp_key(e)))
            nieuwste = True
    tijden = [st.last_reported for i in ids
              if (st := hass.states.get(i)) and st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)]
    return (max if nieuwste else min)(tijden, default=None)


def discover_p1(hass: HomeAssistant) -> P1Sources | None:
    reg = er.async_get(hass)
    hw: dict[str, str] = {}
    ds: dict[str, str] = {}
    esp: dict[str, dict[str, str]] = {}      # per apparaat: alle sensoren moeten van dezelfde lezer komen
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
        elif ent.platform == "esphome" and ent.device_id:
            naam = _esp_key(ent)
            for name, key in _ESP_KEYS.items():
                if naam == key:
                    esp.setdefault(ent.device_id, {}).setdefault(name, ent.entity_id)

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
    if found := _two_tariffs("dsmr", ds):
        return found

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
    # Als laatste: wie al een andere meter had, houdt die
    return next((found for keys in esp.values() if (found := _two_tariffs("esphome", keys))), None)


@dataclass(frozen=True)
class Phases:
    """Vermogen en voltage per fase van de P1-meter, voor het grafiekje Fases op Start."""

    items: tuple[dict[str, str | None], ...] = ()   # {name, plus, minus, volt}; minus niet bij HomeWizard
    disabled: bool = False                            # de meter heeft ze wel, maar ze staan uit (standaard bij DSMR)
    volt_disabled: bool = False                       # hetzelfde voor het voltage (standaard uit bij HomeWizard en DSMR)


# HomeWizard: één sensor per fase (negatief = verkoop). DSMR: inkoop en verkoop apart, standaard uitgeschakeld.
# SlimmeLezer: ook apart, standaard aan.
_HW_PHASE = "_active_power_l{}_w"
_DSMR_PHASE = "instantaneous_active_power_l{}_{}"
_ESP_PHASE = "power_{}_phase_{}"
_HW_VOLT = "_active_voltage_l{}_v"
_DSMR_VOLT = "instantaneous_voltage_l{}"
_ESP_VOLT = "voltage_phase_{}"


def discover_phases(hass: HomeAssistant, p1: P1Sources | None) -> Phases:
    """De fasesensoren van hetzelfde apparaat als de gevonden P1-meter. Een fase die de meter niet heeft
    (aansluiting met één fase) komt er niet in."""
    reg = er.async_get(hass)
    main = reg.async_get(p1.power_plus[0]) if p1 else None
    if main is None or main.device_id is None:
        return Phases()
    entries = er.async_entries_for_device(reg, main.device_id, include_disabled_entities=True)

    def meldt(eid: str) -> bool:
        return (st := hass.states.get(eid)) is not None and st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)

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
            elif ent.platform == "esphome":
                naam = _esp_key(ent)
                is_plus = naam == _ESP_PHASE.format("consumed", n)
                is_minus = naam == _ESP_PHASE.format("produced", n)
                is_volt = naam == _ESP_VOLT.format(n)
                # de lezer heeft altijd drie fases; een fase die de meter niet kent blijft "onbekend"
                if not ent.disabled_by and meldt(main.entity_id) and not meldt(ent.entity_id):
                    continue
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
