"""Centrale bron van waarheid: welke bronentiteiten horen bij dit huis."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store

from . import calc
from .const import (
    CONF_SHOW_HOUSE_POWER,
    DOMAIN,
    LABEL_SOLAR_ENERGY,
    LABEL_SOLAR_POWER,
)
from .p1 import P1Sources, discover_p1
from .updates import UpdateInfo


_PHASE_MARKS = ("_l1", "_l2", "_l3", "phase", "fase")


def _is_phase(entry: er.RegistryEntry) -> bool:
    text = f"{entry.entity_id} {entry.unique_id} {entry.translation_key or ''}".lower()
    return any(m in text for m in _PHASE_MARKS)


_DAILY_MARKS = ("today", "vandaag", "daily", "dagelijk", "dag_", "_dag")
_DC_MARKS = ("input", "ingang", "_dc", "dc_", "pv_")


def _rank(entry: er.RegistryEntry | None, entity_id: str, kind: str) -> int:
    """Lager is beter. Opwek: liefst de dagteller, want die is nauwkeuriger (meer decimalen) dan de
    totaalteller (Johan 20-12); het terugspringen 's nachts vangen de tellers zelf af. Vermogen: liefst
    het AC-vermogen van de omvormer, het DC-ingangsvermogen als laatste (vóór omzettingsverlies)."""
    text = f"{entity_id} {entry.unique_id if entry else ''} {(entry.translation_key or '') if entry else ''}".lower()
    if kind == "solar_energy":
        return 0 if any(m in text for m in _DAILY_MARKS) else 1
    return 1 if any(m in text for m in _DC_MARKS) else 0


def one_per_device(reg: er.EntityRegistry, ids: list[str], kind: str) -> list[str]:
    """Per apparaat (omvormer) maar één sensor: anders telt dezelfde opwek dubbel (Huawei bij een klant,
    20-12: Totale opbrengst + Dagelijkse opbrengst, en Werkelijk vermogen + Ingangsvermogen)."""
    best: dict[str, str] = {}
    out: list[str] = []
    for i in ids:
        entry = reg.async_get(i)
        dev = entry.device_id if entry else None
        if dev is None:
            out.append(i)
            continue
        if dev not in best:
            best[dev] = i
            out.append(i)
        elif _rank(entry, i, kind) < _rank(reg.async_get(best[dev]), best[dev], kind):
            out[out.index(best[dev])] = i
            best[dev] = i
    return out


@dataclass(frozen=True)
class Sources:
    p1: P1Sources | None
    solar_energy: tuple[str, ...]
    solar_power: tuple[str, ...]
    forecast_today: tuple[str, ...]
    forecast_tomorrow: tuple[str, ...]


class MshHub:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, version: str) -> None:
        self.hass = hass
        self.entry = entry
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, "huis")},
            name="Mijn Slim Huis",
            manufacturer="Mijn Slim Huis de Kempen",
            model="Slim Huis hub",
            sw_version=version,
        )
        self.batteries: tuple = ()
        self.energy_solar: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
        self.sources = self.resolve()
        self.solar_signs: dict[str, int] = {}
        self._signs_store: Store[dict] = Store(hass, 1, f"{DOMAIN}.solar_signs")

    async def async_load_solar_signs(self) -> None:
        """Geleerde richting per zonnesensor (opwek positief of negatief) van vorige keer."""
        stored = await self._signs_store.async_load() or {}
        self.solar_signs = {k: (1 if v > 0 else -1) for k, v in stored.get("signs", {}).items()}

    # ---- bronnen ----
    @property
    def p1(self) -> P1Sources | None:
        return self.sources.p1

    @property
    def show_house_power(self) -> bool:
        return bool(self.entry.options.get(CONF_SHOW_HOUSE_POWER, True))

    # ---- batterijen (uit het Energiedashboard) ----
    async def async_load_energy(self) -> bool:
        """Leest batterijen en zonnepanelen uit het Energiedashboard; True als ze zijn veranderd."""
        from .battery import async_energy_sources, batteries_from, extract_solar  # noqa: PLC0415

        sources = await async_energy_sources(self.hass)
        if sources is None:
            return False
        batteries = batteries_from(self.hass, sources)
        solar = extract_solar(sources)
        changed = (batteries, solar) != (self.batteries, self.energy_solar)
        self.batteries, self.energy_solar = batteries, solar
        self.sources = self.resolve()
        return changed

    @property
    def battery_rates(self) -> tuple[str, ...]:
        return tuple(b.rate for b in self.batteries if b.rate)

    @property
    def battery_socs(self) -> tuple[str, ...]:
        return tuple(b.soc for b in self.batteries if b.soc)

    @property
    def battery_watch(self) -> tuple[str, ...]:
        """Alles wat het laadniveau beïnvloedt: niveaus en capaciteitssensoren."""
        return (*self.battery_socs, *(b.capacity_sensor for b in self.batteries if b.capacity_sensor))

    def _capacity_kwh(self, battery) -> float | None:
        if battery.capacity_kwh:
            return battery.capacity_kwh
        if battery.capacity_sensor:
            reading = self.get(battery.capacity_sensor)
            if reading and reading[0] > 0:
                factor = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}.get(reading[1])
                return reading[0] * factor if factor else None
        return None

    @property
    def solar_energy_ids(self) -> tuple[str, ...]:
        return self.sources.solar_energy

    @property
    def solar_power_ids(self) -> tuple[str, ...]:
        return self.sources.solar_power

    def _solar_ids(self, from_energy: tuple[str, ...], legacy_key: str, label_id: str) -> tuple[str, ...]:
        """Zonnesensoren: wat in het Energiedashboard is gekozen, en dan alleen dat (Johan 20-12); onze eigen
        som telt daar niet mee. Staat er geen vermogen bij, dan het vermogen van dezelfde omvormer.
        Alleen als het Energiedashboard niets geeft, gelden de oude opties van vóór 0.9 en de labels,
        met per omvormer één sensor.
        """
        reg = er.async_get(self.hass)

        def own(entity_id: str) -> bool:
            entry = reg.async_get(entity_id)
            return entry is not None and entry.platform == DOMAIN

        ids = [i for i in from_energy if not own(i)]
        if not ids and legacy_key == "solar_power":
            ids = self._power_next_to_energy()
        if ids:
            return tuple(dict.fromkeys(ids))
        ids = list(self.entry.options.get(legacy_key, []))
        ids += [e.entity_id for e in er.async_entries_for_label(reg, label_id)]
        ids = list(dict.fromkeys(i for i in ids if not own(i)))
        return tuple(one_per_device(reg, ids, legacy_key))

    def _power_next_to_energy(self) -> list[str]:
        """Zonnepanelen staan in het Energiedashboard zonder vermogenssensor (W): neem per
        opwek-sensor de vermogenssensor van hetzelfde apparaat (bijv. de kWh-meter van de
        omvormergroep). Losse fasen tellen niet; bij meer dan één gaat AC voor DC-ingang, anders niets.
        """
        reg = er.async_get(self.hass)
        found: list[str] = []
        for energy_id in self.energy_solar[0]:
            entry = reg.async_get(energy_id)
            if entry is None or entry.device_id is None or entry.platform == DOMAIN:
                continue
            candidates = [
                e.entity_id
                for e in er.async_entries_for_device(reg, entry.device_id)
                if e.domain == "sensor"
                and not e.disabled_by
                and (e.device_class or e.original_device_class) == "power"
                and not _is_phase(e)
            ]
            if len(candidates) > 1:
                # bijv. Huawei: Werkelijk vermogen (AC) en Ingangsvermogen (DC): neem het AC-vermogen
                candidates = sorted(candidates, key=lambda i: _rank(reg.async_get(i), i, "solar_power"))
                if _rank(reg.async_get(candidates[0]), candidates[0], "solar_power") == _rank(reg.async_get(candidates[1]), candidates[1], "solar_power"):
                    continue   # niet te kiezen
            if candidates:
                found.append(candidates[0])
        return found

    def _forecast_ids(self, forecast_solar_key: str, solcast_key: str) -> tuple[str, ...]:
        """Zonverwachting: Solcast als die er is (één totaalsensor), anders alle Forecast.Solar-vlakken.
        Nooit allebei: dan zou de zon dubbel tellen."""
        reg = er.async_get(self.hass)
        for platform, key in (("solcast_solar", solcast_key), ("forecast_solar", forecast_solar_key)):
            ids = tuple(sorted(
                e.entity_id
                for e in reg.entities.values()
                if e.platform == platform and e.domain == "sensor" and e.translation_key == key and not e.disabled_by
            ))
            if ids:
                return ids
        return ()

    def resolve(self) -> Sources:
        return Sources(
            discover_p1(self.hass),
            self._solar_ids(self.energy_solar[0], "solar_energy", LABEL_SOLAR_ENERGY),
            self._solar_ids(self.energy_solar[1], "solar_power", LABEL_SOLAR_POWER),
            self._forecast_ids("energy_production_today_remaining", "forecast_remaining_today"),
            self._forecast_ids("energy_production_tomorrow", "total_kwh_forecast_tomorrow"),
        )

    @callback
    def refresh(self) -> None:
        self.sources = self.resolve()

    # ---- lezen ----
    def get(self, entity_id: str) -> calc.Reading:
        st = self.hass.states.get(entity_id)
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            return float(st.state), st.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        except ValueError:
            return None

    # ---- berekeningen ----
    def net_import(self) -> float | None:
        return calc.energy_sum(self.p1.energy_import, self.get) if self.p1 else None

    def net_export(self) -> float | None:
        return calc.energy_sum(self.p1.energy_export, self.get) if self.p1 else None

    def net_power(self) -> float | None:
        if not self.p1:
            return None
        return calc.net_power(self.p1.power_plus, self.p1.power_minus, self.get)

    def solar_energy(self) -> float | None:
        return calc.energy_sum(self.solar_energy_ids, self.get)

    def solar_energy_by_source(self) -> dict[str, float | None]:
        return calc.kwh_by_source(self.solar_energy_ids, self.get)

    def solar_power(self) -> float | None:
        learned = calc.learn_solar_signs(self.solar_power_ids, self.get, self.solar_signs)
        if learned is not None:
            self.solar_signs = learned
            self._signs_store.async_delay_save(lambda: {"signs": self.solar_signs}, 10)
        return calc.solar_power(self.solar_power_ids, self.get, self.solar_signs)

    def solar_self_use(self) -> float | None:
        return calc.solar_self_use(self.solar_power(), self.net_power())

    def house_power(self) -> float | None:
        return calc.house_power(self.net_power(), self.solar_power(), self.battery_power())

    def battery_power(self) -> float | None:
        """Som van alle batterijen in W: positief = ontladen, negatief = laden."""
        value = calc.power_sum(self.battery_rates, self.get)
        return None if value is None else round(value, 0)

    def battery_soc(self) -> float | None:
        """Laadniveau (%) van alle batterijen samen.

        Met de capaciteit van elke batterij (kWh) telt een grote batterij zwaarder mee; zonder
        capaciteit van alle batterijen is het het gewone gemiddelde.
        """
        levels: list[tuple[float, float | None]] = []
        for bat in self.batteries:
            if not bat.soc:
                continue
            reading = self.get(bat.soc)
            if reading is None:
                return None
            levels.append((reading[0], self._capacity_kwh(bat)))
        if not levels:
            return None
        if all(cap for _, cap in levels):
            total = sum(cap for _, cap in levels)  # type: ignore[misc]
            return round(sum(v * cap for v, cap in levels) / total, 0)  # type: ignore[operator]
        return round(sum(v for v, _ in levels) / len(levels), 0)

    def forecast_today(self) -> float | None:
        return calc.energy_sum(self.sources.forecast_today, self.get, lenient=True)

    def forecast_tomorrow(self) -> float | None:
        return calc.energy_sum(self.sources.forecast_tomorrow, self.get, lenient=True)

    # ---- updates ----
    def collect_updates(self) -> list[UpdateInfo]:
        reg = er.async_get(self.hass)
        esphome = {e.entity_id for e in reg.entities.values() if e.platform == "esphome" and e.domain == "update"}
        custom = {e.entity_id for e in reg.entities.values() if e.platform in ("marketplace", "hacs") and e.domain == "update"}
        return [
            UpdateInfo(
                entity_id=st.entity_id,
                name=st.name,
                installed=str(st.attributes.get("installed_version") or ""),
                latest=str(st.attributes.get("latest_version") or ""),
                pending=st.state == "on",
                in_progress=bool(st.attributes.get("in_progress")),
                esphome=st.entity_id in esphome,
                custom=st.entity_id in custom,
            )
            for st in self.hass.states.async_all("update")
        ]
