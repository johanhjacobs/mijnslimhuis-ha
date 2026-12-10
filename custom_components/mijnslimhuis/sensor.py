"""Energie- en systeemsensoren."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfInformation, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MshConfigEntry
from .coordinator import SystemCoordinator
from .hub import MshHub


@dataclass(frozen=True, kw_only=True)
class CalcDescription(SensorEntityDescription):
    value_fn: Callable[[MshHub], float | None]
    sources_fn: Callable[[MshHub], tuple[str, ...]]


def _p1(attr: str) -> Callable[[MshHub], tuple[str, ...]]:
    return lambda hub: getattr(hub.p1, attr) if hub.p1 else ()


def _watch_all(hub: MshHub) -> tuple[str, ...]:
    return (*(hub.p1.watched if hub.p1 else ()), *hub.solar_power_ids)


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
        key="solar_energy", translation_key="solar_energy", icon="mdi:solar-power",
        device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1,
        value_fn=MshHub.solar_energy, sources_fn=lambda h: h.solar_energy_ids,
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


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    async_add_entities(
        [CalcSensor(data.hub, d) for d in CALC_SENSORS]
        + [SystemSensor(data.coordinator, data.hub, d) for d in SYSTEM_SENSORS]
    )
