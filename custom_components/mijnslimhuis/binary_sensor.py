"""Binaire sensoren: P1 online, herstart nodig, Cloudflare-tunnel."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MshConfigEntry
from .const import P1_ONLINE_WINDOW
from .coordinator import SystemCoordinator
from .hub import MshHub

SCAN_INTERVAL = timedelta(seconds=60)


class P1Online(BinarySensorEntity):
    """Online = de P1-meter heeft de afgelopen 5 minuten iets gemeld."""

    _attr_has_entity_name = True
    _attr_translation_key = "p1_online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:meter-electric"
    _attr_should_poll = True

    def __init__(self, hub: MshHub) -> None:
        self._hub = hub
        self._attr_unique_id = "msh_p1_online"
        self._attr_device_info = hub.device_info

    async def async_update(self) -> None:
        self._attr_is_on = False
        if not self._hub.p1:
            return
        now = dt_util.utcnow()
        for eid in self._hub.p1.power_plus:
            st = self._hub.hass.states.get(eid)
            if st is not None and st.state not in ("unavailable", "unknown"):
                if now - st.last_reported < P1_ONLINE_WINDOW:
                    self._attr_is_on = True


class RestartRequired(CoordinatorEntity[SystemCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "restart_required"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:restart-alert"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SystemCoordinator, hub: MshHub) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = "msh_restart_required"
        self._attr_device_info = hub.device_info

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.get("restart_required") is not None

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.get("restart_required")


class TunnelConnected(CoordinatorEntity[SystemCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "cloudflare_tunnel"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:cloud-lock"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: SystemCoordinator, hub: MshHub) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = "msh_cloudflare_tunnel"
        self._attr_device_info = hub.device_info

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.get("cloudflared") not in (
            None, "onbekend", "niet geïnstalleerd",
        )

    @property
    def is_on(self) -> bool:
        d = self.coordinator.data
        return d.get("tunnel") == "verbonden" or (
            d.get("tunnel") == "onbekend" and d.get("cloudflared") == "started"
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.coordinator.data
        return {"add_on": d.get("cloudflared"), "tunnel": d.get("tunnel"), "checked_via": d.get("tunnel_host") or "add-on-log", "detail": d.get("tunnel_detail")}


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    async_add_entities(
        [P1Online(data.hub), RestartRequired(data.coordinator, data.hub), TunnelConnected(data.coordinator, data.hub)],
        update_before_add=True,
    )
