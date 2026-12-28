"""Schijfgezondheid: leest wat de app Mijn Slim Huis Schijfcheck in /share klaarzet.

De app (repo mijnslimhuis-apps) meet elke dag en schrijft een JSON-bestand. Zonder app is er geen
bestand en maakt de integratie ook geen sensoren. De integratie installeert de app niet."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfInformation
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SystemCoordinator
from .hub import MshHub
from .system import SCHIJF_ATTRIBUTEN, SCHIJF_STATUSSEN


class _Schijf(CoordinatorEntity[SystemCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _veld: str

    def __init__(self, coordinator: SystemCoordinator, hub: MshHub) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"msh_{self._attr_translation_key}"
        self._attr_device_info = hub.device_info

    @property
    def _meting(self) -> dict[str, Any]:
        return self.coordinator.data.get("schijf") or {}

    @property
    def native_value(self) -> Any:
        return self._meting.get(self._veld)

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None


class SchijfGezondheid(_Schijf):
    _attr_translation_key = "disk_health"
    _attr_icon = "mdi:harddisk"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = SCHIJF_STATUSSEN
    _veld = "status"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {k: self._meting.get(k) for k in SCHIJF_ATTRIBUTEN}


class SchijfLevensduur(_Schijf):
    _attr_translation_key = "disk_life_left"
    _attr_icon = "mdi:heart-pulse"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _veld = "resterend_procent"


class SchijfGeschreven(_Schijf):
    _attr_translation_key = "disk_written"
    _attr_icon = "mdi:database-arrow-down"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.TERABYTES
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 2
    _veld = "geschreven_tb"


@callback
def voeg_schijf_toe(coordinator: SystemCoordinator, hub: MshHub, add: AddConfigEntryEntitiesCallback) -> None:
    """Sensoren maken zodra er een meting is; ook als de app pas later wordt geïnstalleerd."""
    klaar = False

    @callback
    def _kijk() -> None:
        nonlocal klaar
        if not klaar and (coordinator.data or {}).get("schijf") is not None:
            klaar = True
            add([soort(coordinator, hub) for soort in (SchijfGezondheid, SchijfLevensduur, SchijfGeschreven)])

    _kijk()
    if coordinator.config_entry is not None:
        coordinator.config_entry.async_on_unload(coordinator.async_add_listener(_kijk))
