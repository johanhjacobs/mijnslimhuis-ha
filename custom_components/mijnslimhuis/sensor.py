"""Energie- en systeemsensoren."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfInformation, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import (
    TrackStates,
    async_track_state_change_event,
    async_track_state_change_filtered,
    async_track_time_change,
)
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MshConfigEntry, MshData, calc
from . import updates as upd
from .const import DOMAIN, RES_HOUR
from .coordinator import SystemCoordinator
from .hub import MshHub
from .kwartieren import KWARTIER, SIGNAL_KWARTIEREN, Kwartieren
from .prices import BLOCK_HOURS, CHEAP, EXPENSIVE, PriceCoordinator, Slot, hourly, local_today
from .laad_entiteiten import voeg_advies_toe, voeg_sturing_toe
from .regel_entiteiten import voeg_toe
from .schijf import voeg_schijf_toe
from .verbruikers import voeg_verbruikers_toe


@dataclass(frozen=True, kw_only=True)
class CalcDescription(SensorEntityDescription):
    value_fn: Callable[[MshHub], float | None]
    sources_fn: Callable[[MshHub], tuple[str, ...]]


def _p1(attr: str) -> Callable[[MshHub], tuple[str, ...]]:
    return lambda hub: getattr(hub.p1, attr) if hub.p1 else ()


def _watch_all(hub: MshHub) -> tuple[str, ...]:
    return (*(hub.p1.watched if hub.p1 else ()), *hub.solar_power_ids)


def _watch_house(hub: MshHub) -> tuple[str, ...]:
    return (*_watch_all(hub), *hub.battery_rates)


CALC_SENSORS: tuple[CalcDescription, ...] = (
    CalcDescription(
        key="net_import", translation_key="net_import", icon="mdi:transmission-tower-import",
        device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1,
        value_fn=MshHub.net_import, sources_fn=_p1("energy_import"),
    ),
    CalcDescription(
        key="net_export", translation_key="net_export", icon="mdi:transmission-tower-export",
        device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1,
        value_fn=MshHub.net_export, sources_fn=_p1("energy_export"),
    ),
    CalcDescription(
        key="net_power", translation_key="net_power",
        device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value_fn=MshHub.net_power, sources_fn=lambda h: (*_p1("power_plus")(h), *_p1("power_minus")(h)),
    ),
    CalcDescription(
        key="solar_power", translation_key="solar_power", icon="mdi:solar-power-variant",
        device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value_fn=MshHub.solar_power, sources_fn=lambda h: h.solar_power_ids,
    ),
    CalcDescription(
        key="solar_self_use", translation_key="solar_self_use", icon="mdi:home-lightning-bolt",
        device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value_fn=MshHub.solar_self_use, sources_fn=_watch_all,
    ),
    CalcDescription(
        key="house_power", translation_key="house_power", icon="mdi:home-lightning-bolt-outline",
        device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value_fn=MshHub.house_power, sources_fn=_watch_house,
    ),
    CalcDescription(
        key="battery_power", translation_key="battery_power", icon="mdi:home-battery",
        device_class=SensorDeviceClass.POWER, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT, suggested_display_precision=0,
        value_fn=MshHub.battery_power, sources_fn=lambda h: h.battery_rates,
    ),
    CalcDescription(
        key="battery_soc", translation_key="battery_soc",
        device_class=SensorDeviceClass.BATTERY, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0,
        value_fn=MshHub.battery_soc, sources_fn=lambda h: h.battery_watch,
    ),
    CalcDescription(
        key="forecast_today_remaining", translation_key="forecast_today_remaining", icon="mdi:solar-power",
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=MshHub.forecast_today, sources_fn=lambda h: h.sources.forecast_today,
    ),
    CalcDescription(
        key="forecast_tomorrow", translation_key="forecast_tomorrow", icon="mdi:weather-sunny",
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=MshHub.forecast_tomorrow, sources_fn=lambda h: h.sources.forecast_tomorrow,
    ),
)


class CalcSensor(SensorEntity):
    """Sensor die zichzelf herberekent zodra een bronentiteit verandert."""

    entity_description: CalcDescription
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hub: MshHub, description: CalcDescription) -> None:
        self.entity_description = description
        self._hub = hub
        self._attr_unique_id = f"msh_{description.key}"
        self._attr_device_info = hub.device_info
        self._recalc()

    def _recalc(self) -> None:
        value = self.entity_description.value_fn(self._hub)
        self._attr_native_value = value
        self._attr_available = value is not None

    async def async_added_to_hass(self) -> None:
        ids = list(self.entity_description.sources_fn(self._hub))
        if ids:
            self.async_on_remove(async_track_state_change_event(self.hass, ids, self._changed))

    @callback
    def _changed(self, _event: Any) -> None:
        self._recalc()
        self.async_write_ha_state()


@dataclass(frozen=True, kw_only=True)
class SystemDescription(SensorEntityDescription):
    data_key: str
    attrs: dict[str, str] | None = None  # attribuutnaam -> sleutel in coordinator.data


SYSTEM_SENSORS: tuple[SystemDescription, ...] = (
    SystemDescription(
        key="cpu_temp", translation_key="cpu_temp", data_key="cpu_temp",
        device_class=SensorDeviceClass.TEMPERATURE, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS, entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SystemDescription(
        key="disk_free", translation_key="disk_free", data_key="disk_free_gb", icon="mdi:harddisk",
        device_class=SensorDeviceClass.DATA_SIZE, state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES, suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC, attrs={"used_percent": "disk_used_pct"},
    ),
    SystemDescription(
        key="booted", translation_key="booted", data_key="booted", icon="mdi:timer-outline",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SystemDescription(
        key="last_backup", translation_key="last_backup", data_key="last_backup", icon="mdi:backup-restore",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        attrs={"name": "last_backup_name", "count": "backup_count"},
    ),
)


class SystemSensor(CoordinatorEntity[SystemCoordinator], SensorEntity):
    entity_description: SystemDescription
    _attr_has_entity_name = True

    def __init__(self, coordinator: SystemCoordinator, hub: MshHub, description: SystemDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"msh_{description.key}"
        self._attr_device_info = hub.device_info

    @property
    def native_value(self) -> Any:
        return self.coordinator.data.get(self.entity_description.data_key)

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attrs = self.entity_description.attrs
        if not attrs:
            return None
        return {name: self.coordinator.data.get(key) for name, key in attrs.items()}


@dataclass
class DailyData(ExtraStoredData):
    accumulated: float
    last: dict[str, float]
    day: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"accumulated": self.accumulated, "last": self.last, "day": self.day}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DailyData":
        last = data.get("last")
        return cls(float(data.get("accumulated") or 0.0), dict(last) if isinstance(last, dict) else {}, data.get("day"))


def _dark(hass: HomeAssistant) -> bool:
    """Te donker voor zonne-opwek: de zon staat meer dan 3 graden onder de horizon. Zonder sun.sun nooit."""
    sun = hass.states.get("sun.sun")
    if sun is None:
        return False
    try:
        return float(sun.attributes.get("elevation")) < -3
    except (TypeError, ValueError):
        return False


class SolarTotalSensor(RestoreEntity, SensorEntity):
    """Zonne-opwek als doorlopende teller (statistiek voor het Energiedashboard en de kaarten).

    Telt per bron de toename op in plaats van de standen op te tellen. Zo maakt het niet uit of een
    bron een totaalteller of een dagteller is, en geeft het wisselen van bron geen sprong. In het
    donker telt een stijging niet: sommige omvormers zetten hun dagteller rond middernacht even
    terug en weer op de oude stand, en dat werd dan als opwek geteld (Johan 20-12, klant).
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "solar_energy"
    _attr_icon = "mdi:solar-power"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 1

    def __init__(self, hub: MshHub) -> None:
        self._hub = hub
        self._attr_unique_id = "msh_solar_energy"
        self._attr_device_info = hub.device_info
        self._acc: float | None = None
        self._last: dict[str, float] = {}
        self._attr_native_value = None
        self._attr_available = False

    @property
    def extra_restore_state_data(self) -> DailyData:
        return DailyData(self._acc or 0.0, self._last, None)

    def _recalc(self) -> None:
        current = {i: v for i, v in self._hub.solar_energy_by_source().items() if v is not None}
        if self._acc is None:
            if not current:
                return
            # eerste keer: verder vanaf de som van de standen, zoals de sensor vroeger was (geen sprong)
            self._acc, self._last = round(sum(current.values()), 3), dict(current)
        else:
            delta, self._last = calc.accumulate(self._last, current)
            if delta > 0 and not _dark(self.hass):
                self._acc = round(self._acc + delta, 3)
        self._attr_available = True
        self._attr_native_value = self._acc

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (extra := await self.async_get_last_extra_data()) is not None:
            restored = DailyData.from_dict(extra.as_dict())
            self._acc, self._last = restored.accumulated, restored.last
        elif (old := await self.async_get_last_state()) is not None:
            try:
                self._acc = float(old.state)   # was een gewone som: daar verder op tellen
            except ValueError:
                pass
        self._recalc()
        ids = list(self._hub.solar_energy_ids)
        if ids:
            self.async_on_remove(async_track_state_change_event(self.hass, ids, self._changed))

    @callback
    def _changed(self, _event: Any) -> None:
        self._recalc()
        self.async_write_ha_state()


class DailySolarSensor(RestoreEntity, SensorEntity):
    """Zonne-opwek sinds middernacht (vervangt de utility_meter uit de golden machine).

    Komt uit de statistiek van alle zonnebronnen opgeteld, net als "vandaag" in het Energiedashboard
    (besluit Johan 21-12: dagtotalen overal zoals Energie), elke 5 minuten bijgewerkt. Alleen
    zonder statistiek (geen recorder, bron zonder state_class) telt hij per bron de toename op;
    dat werkt voor een doorlopende teller en voor een "energie vandaag" die 's nachts naar 0 gaat.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "solar_today"
    _attr_icon = "mdi:solar-power"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 1

    def __init__(self, hub: MshHub) -> None:
        self._hub = hub
        self._attr_unique_id = "msh_solar_today"
        self._attr_device_info = hub.device_info
        self._acc = 0.0
        self._last: dict[str, float] = {}
        self._day: str | None = None
        self._attr_native_value = None
        self._attr_available = False
        self._stat: float | None = None     # som uit de statistiek sinds middernacht (None = geen statistiek)
        self._stat_day: str | None = None

    @property
    def extra_restore_state_data(self) -> DailyData:
        return DailyData(self._acc, self._last, self._day)

    def _recalc(self) -> None:
        current = self._hub.solar_energy_by_source()
        today = dt_util.now().date().isoformat()
        first_run = self._day is None
        if not current or all(v is None for v in current.values()):
            # Omvormer 's nachts uit (bron unavailable): de stand van vandaag blijft
            # staan en om middernacht gaat hij naar 0. Alleen zonder bekende stand
            # (nooit een waarde gezien) is de sensor niet beschikbaar.
            if first_run or not current:
                self._attr_available = False
                return
            if self._day != today:
                self._acc, self._day = 0.0, today
            self._attr_available = True
            self._attr_native_value = self._value()
            return
        if self._day != today:
            self._acc, self._day = 0.0, today
        fresh = {i: v for i, v in current.items() if i not in self._last and v is not None}
        # eerste keer dat we een bron zien: een daghoeveelheid telt al mee voor vandaag
        start = {i for i in fresh if first_run and calc.looks_daily(i)}
        delta, self._last = calc.accumulate(self._last, {i: v for i, v in current.items() if i not in start})
        if _dark(self.hass):
            delta = 0.0   # in het donker geen opwek (zie SolarTotalSensor)
        for i in start:
            delta += current[i] or 0.0
            self._last[i] = current[i] or 0.0
        self._acc = round(self._acc + delta, 3)
        self._attr_available = True
        self._attr_native_value = self._value()

    def _value(self) -> float:
        today = dt_util.now().date().isoformat()
        return self._stat if self._stat is not None and self._stat_day == today else self._acc

    async def _stats_today(self) -> float | None:
        """Som van de opwek sinds middernacht uit de statistiek (uur + 5-minuten), zoals Energie hem telt."""
        ids = list(self._hub.solar_energy_ids)
        if not ids or "recorder" not in self.hass.config.components:
            return None
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistic_during_period

        start, end = dt_util.start_of_local_day(), dt_util.utcnow()

        def run() -> float | None:
            total, seen = 0.0, False
            for sid in ids:
                change = statistic_during_period(self.hass, start, end, sid, {"change"}, {"energy": "kWh"}).get("change")
                if change is not None:
                    total, seen = total + max(float(change), 0.0), True
            return round(total, 3) if seen else None

        try:
            return await get_instance(self.hass).async_add_executor_job(run)
        except Exception:  # noqa: BLE001 - zonder statistiek gewoon de eigen telling
            return None

    async def _refresh_stats(self, _now: Any = None) -> None:
        self._stat, self._stat_day = await self._stats_today(), dt_util.now().date().isoformat()
        if self._attr_available or self._stat is not None:
            self._attr_available = True
            self._attr_native_value = self._value()
            self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (extra := await self.async_get_last_extra_data()) is not None:
            restored = DailyData.from_dict(extra.as_dict())
            self._acc, self._last, self._day = restored.accumulated, restored.last, restored.day
        self._recalc()
        ids = list(self._hub.solar_energy_ids)
        if ids:
            self.async_on_remove(async_track_state_change_event(self.hass, ids, self._changed))
        self.async_on_remove(async_track_time_change(self.hass, self._changed, hour=0, minute=0, second=5))
        # de 5-minutenstatistiek is rond :x0:10 klaar
        self.async_on_remove(async_track_time_change(self.hass, self._refresh_stats, minute=range(0, 60, 5), second=30))
        self.hass.async_create_task(self._refresh_stats())

    @callback
    def _changed(self, _event: Any) -> None:
        self._recalc()
        self.async_write_ha_state()


class UpdatesSensor(SensorEntity):
    """Aantal updates dat nu veilig kan, met lijst en advies voor de klant."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "updates_available"
    _attr_icon = "mdi:package-up"

    def __init__(self, hub: MshHub, updater: Any = None) -> None:
        self._hub = hub
        self._updater = updater
        self._attr_unique_id = "msh_updates_available"
        self._attr_device_info = hub.device_info
        self._infos: list[upd.UpdateInfo] = []
        self._recalc()

    def _recalc(self) -> None:
        self._infos = self._hub.collect_updates()
        self._attr_native_value = len(upd.installable(self._infos))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "te_installeren": [u.entity_id for u in upd.installable(self._infos)],
            "lijst": upd.listing(self._infos),
            "advies": upd.advice(self._infos, upd.is_busy(self._infos, bool(self._updater and self._updater.busy))),
        }

    async def async_added_to_hass(self) -> None:
        tracker = async_track_state_change_filtered(
            self.hass, TrackStates(False, set(), {"update"}), self._changed
        )
        self.async_on_remove(tracker.async_remove)
        if self._updater:
            self.async_on_remove(self._updater.async_add_listener(self._refresh))

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()

    @callback
    def _changed(self, _event: Any) -> None:
        self._recalc()
        self.async_write_ha_state()


class AccessUntilSensor(SensorEntity):
    """Tot wanneer de tijdelijke toegang van Mijn Slim Huis loopt."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "temp_access_until"
    _attr_icon = "mdi:account-clock"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, data: MshData) -> None:
        self._access = data.access
        self._attr_unique_id = "msh_temp_access_until"
        self._attr_device_info = data.hub.device_info

    @property
    def native_value(self) -> datetime | None:
        return self._access.until if self._access.temporary_active else None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._access.async_add_listener(self.async_write_ha_state))


class KwartierenSensor(SensorEntity):
    """Tot wanneer inkoop en verkoop per kwartier bewaard zijn (zie kwartieren.py)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "quarters_saved"
    _attr_icon = "mdi:database-clock"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, kwartieren: Kwartieren, hub: MshHub) -> None:
        self._kwartieren = kwartieren
        self._attr_unique_id = "msh_quarters_saved"
        self._attr_device_info = hub.device_info

    @property
    def available(self) -> bool:
        return self._kwartieren.stand is not None

    @property
    def native_value(self) -> datetime | None:
        laatste = (self._kwartieren.stand or {}).get("laatste")
        return None if laatste is None else dt_util.utc_from_timestamp(laatste + KWARTIER)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._kwartieren.stand or {}
        eerste = s.get("eerste")
        return {"vanaf": None if eerste is None else dt_util.as_local(dt_util.utc_from_timestamp(eerste)).isoformat(),
                "kwartieren": s.get("aantal"), "geschat": s.get("geschat"), "zonder_prijs": s.get("zonder_prijs")}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_KWARTIEREN, self.async_write_ha_state))


class DynamicPriceSensor(CoordinatorEntity[PriceCoordinator], SensorEntity):
    """Stroomprijs nu (EUR/kWh, inkoop of verkoop), met de prijzen van vandaag en morgen."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "EUR/kWh"
    _attr_suggested_display_precision = 3
    # De lijsten zijn groot en veranderen elke dag: niet in de database.
    _unrecorded_attributes = frozenset({"vandaag", "morgen", "all_in_prices"})

    def __init__(self, coordinator: PriceCoordinator, hub: MshHub, sell: bool) -> None:
        super().__init__(coordinator)
        self._sell = sell
        key = "dynamic_price_sell" if sell else "dynamic_price"
        self._attr_translation_key = key
        self._attr_unique_id = f"msh_{key}"
        self._attr_icon = "mdi:transmission-tower-export" if sell else "mdi:transmission-tower-import"
        self._attr_device_info = hub.device_info

    def _price(self, slot: Slot) -> float:
        return self.coordinator.sell(slot) if self._sell else self.coordinator.buy(slot)

    @property
    def native_value(self) -> float | None:
        slot = self.coordinator.current()
        return self._price(slot) if slot else None

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.current() is not None

    def _list(self, slots: list[Slot]) -> list[dict[str, Any]]:
        return [{"start": s.start.isoformat(), "eind": s.end.isoformat(), "prijs": self._price(s)} for s in slots]

    @staticmethod
    def _stats(prices: list[float], suffix: str) -> dict[str, float | None]:
        return {
            f"laagste_{suffix}": min(prices) if prices else None,
            f"hoogste_{suffix}": max(prices) if prices else None,
            f"gemiddelde_{suffix}": round(sum(prices) / len(prices), 5) if prices else None,
        }

    def _extremes(self, slots: list[Slot], prefix: str) -> dict[str, Any]:
        hours = hourly(slots, self._price)
        if not hours:
            return {f"goedkoopste_uur_{prefix}": None, f"duurste_uur_{prefix}": None}
        cheap, dear = min(hours, key=lambda h: h[1]), max(hours, key=lambda h: h[1])
        return {f"goedkoopste_uur_{prefix}": cheap[0].isoformat(), f"duurste_uur_{prefix}": dear[0].isoformat()}

    def _late_yesterday(self, today: date) -> list[Slot]:
        slots = self.coordinator.day(today - timedelta(days=1))
        return [s for s in slots if s.start >= slots[-1].end - timedelta(hours=6)] if slots else []

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        today = local_today()
        vandaag = c.day(today)
        morgen = c.day(today + timedelta(days=1))
        now = c.current()
        t = c.tariffs(today)
        prices = [self._price(s) for s in vandaag]
        attrs: dict[str, Any] = {
            "beursprijs": now.market if now else None,
            "leverancier": t.supplier or "zelf ingevuld",
            "afrekening": "per uur" if t.resolution == RES_HOUR else "per kwartier",
        }
        if self._sell:
            attrs |= {"opslag": t.markup_sell, "btw": t.vat if t.vat_sell else 0.0}
        else:
            attrs |= {"opslag": t.markup_buy, "energiebelasting": t.energy_tax, "btw": t.vat}
        return attrs | {
            **self._stats(prices, "vandaag"),
            **self._stats([self._price(s) for s in morgen], "morgen"),
            **self._extremes(vandaag, "vandaag"),
            **self._extremes(morgen, "morgen"),
            "morgen_bekend": bool(morgen),
            "vandaag": self._list(vandaag),
            "morgen": self._list(morgen),
            # zelfde vorm als EnerPrice, voor de grafieken
            # met de laatste 6 uur van gisteren: na middernacht kijken de grafieken ook terug
            "all_in_prices": [{"time": s.start.isoformat(), "price": self._price(s)}
                              for s in (*self._late_yesterday(today), *vandaag, *morgen)],
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # elk kwartier een nieuwe prijs
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=1)
        )

    @callback
    def _tick(self, _now: Any) -> None:
        self.async_write_ha_state()


def block_name(kind: str, hours: int) -> str:
    return f"{'Goedkoopste' if kind == CHEAP else 'Duurste'} {hours} uur"


class PriceBlockSensor(CoordinatorEntity[PriceCoordinator], SensorEntity):
    """Begin van het goedkoopste of duurste aaneengesloten blok van N uur (inkoopprijs), met eind
    als attribuut. Voor de kaart op Stroomprijzen en om later batterij of boiler te sturen.
    Attribuut blokken: alle lopende en komende blokken, ook wat nog verwacht wordt, voor de kaart."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _unrecorded_attributes = frozenset({"blokken"})      # alleen voor de kaart, niet in de geschiedenis

    def __init__(self, coordinator: PriceCoordinator, hub: MshHub, kind: str, hours: int) -> None:
        super().__init__(coordinator)
        self._kind, self._hours = kind, hours
        self._attr_name = block_name(kind, hours)
        self._attr_unique_id = f"msh_block_{kind}_{hours}h"
        self._attr_icon = "mdi:arrow-down-bold-box-outline" if kind == CHEAP else "mdi:arrow-up-bold-box-outline"
        self._attr_device_info = hub.device_info

    @property
    def native_value(self) -> Any:
        b = self.coordinator.block(self._kind, self._hours)
        return b.start if b else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self.coordinator.block(self._kind, self._hours)
        return {"eind": b.end.isoformat() if b else None, "uren": self._hours,
                "gemiddelde_prijs": b.average if b else None,
                "blokken": [{"begin": x.start.isoformat(), "eind": x.end.isoformat(), "gemiddelde_prijs": x.average,
                             "verwacht": x.expected}
                            for x in self.coordinator.blocks(self._kind, self._hours)]}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=1)
        )

    @callback
    def _tick(self, _now: Any) -> None:
        self.async_write_ha_state()


BLOCK_SENSOR_IDS = tuple(f"msh_block_{k}_{h}h" for k in (CHEAP, EXPENSIVE) for h in BLOCK_HOURS)


def _wanted(hub: MshHub, key: str) -> bool:
    if key == "house_power":
        return hub.show_house_power
    if key == "battery_power":
        return bool(hub.battery_rates)
    if key == "battery_soc":
        return bool(hub.battery_socs)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    if not data.hub.show_house_power:   # uitgezet in de opties: ook uit het register halen
        reg = er.async_get(hass)
        if (eid := reg.async_get_entity_id("sensor", DOMAIN, "msh_house_power")) is not None:
            reg.async_remove(eid)
    # dynamische prijs uit: alle prijssensoren weghalen
    reg = er.async_get(hass)
    for uid in () if data.prices else ("msh_dynamic_price", "msh_dynamic_price_sell", *BLOCK_SENSOR_IDS):
        if (eid := reg.async_get_entity_id("sensor", DOMAIN, uid)) is not None:
            reg.async_remove(eid)
    if data.kwartieren is not None:
        async_add_entities([KwartierenSensor(data.kwartieren, data.hub)])
    if data.prices is not None:
        async_add_entities([DynamicPriceSensor(data.prices, data.hub, sell) for sell in (False, True)])
        async_add_entities([PriceBlockSensor(data.prices, data.hub, k, h)
                            for k in (CHEAP, EXPENSIVE) for h in BLOCK_HOURS])
    async_add_entities(
        [CalcSensor(data.hub, d) for d in CALC_SENSORS if _wanted(data.hub, d.key)]
        + [SystemSensor(data.coordinator, data.hub, d) for d in SYSTEM_SENSORS]
        + [SolarTotalSensor(data.hub), DailySolarSensor(data.hub), UpdatesSensor(data.hub, data.updater), AccessUntilSensor(data)]
    )
    voeg_schijf_toe(data.coordinator, data.hub, async_add_entities)
    voeg_toe("sensor", data.regelaar, data.hub, async_add_entities)
    voeg_verbruikers_toe(entry, async_add_entities)
    voeg_advies_toe(hass, "sensor", data.laadadvies, async_add_entities)
    voeg_sturing_toe(hass, data.accusturing, async_add_entities)
