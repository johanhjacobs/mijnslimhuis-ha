"""Binaire sensoren: P1 online, herstart nodig, Cloudflare-tunnel, nu in goedkoopste/duurste blok."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MshConfigEntry
from .const import CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD, SIGNAL_SOLAR_THRESHOLD, DOMAIN, P1_ONLINE_WINDOW
from .coordinator import SystemCoordinator
from .hub import MshHub
from .kiosk_wekken import SCHERM_ID, SIGNAAL_SCHERM, WEKKER
from .prices import BLOCK_HOURS, CHEAP, EXPENSIVE, PriceCoordinator, local_today
from .solar_forecast import forecast_watts, hourly, periods_above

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


class PriceBlockActive(CoordinatorEntity[PriceCoordinator], BinarySensorEntity):
    """Aan zolang het goedkoopste of duurste blok van N uur loopt. Een gekozen blok
    ligt vast, dus een automatisering wisselt niet halverwege."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PriceCoordinator, hub: MshHub, kind: str, hours: int) -> None:
        super().__init__(coordinator)
        self._kind, self._hours = kind, hours
        self._attr_name = f"Nu in {'goedkoopste' if kind == CHEAP else 'duurste'} {hours} uur"
        self._attr_unique_id = f"msh_block_{kind}_{hours}h_active"
        self._attr_icon = "mdi:arrow-down-bold-circle-outline" if kind == CHEAP else "mdi:arrow-up-bold-circle-outline"
        self._attr_device_info = hub.device_info

    @property
    def is_on(self) -> bool:
        now = dt_util.utcnow()
        b = self.coordinator.block(self._kind, self._hours, now)
        return b is not None and b.start <= now < b.end

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=1)
        )

    @callback
    def _tick(self, _now: Any) -> None:
        self.async_write_ha_state()


class TomorrowKnown(CoordinatorEntity[PriceCoordinator], BinarySensorEntity):
    """Aan zodra de prijzen van morgen binnen zijn (rond 13:00); de grafiek Morgen toont zich dan."""

    _attr_has_entity_name = True
    _attr_name = "Prijzen morgen bekend"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: PriceCoordinator, hub: MshHub) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = "msh_prices_tomorrow_known"
        self._attr_device_info = hub.device_info

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.day(local_today() + timedelta(days=1)))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # om middernacht wordt morgen vandaag: dan uit tot de nieuwe prijzen er zijn (anders bleef hij aan
        # tot de volgende update en toonde Morgen een lege grafiek)
        self.async_on_remove(async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=1))

    @callback
    def _midnight(self, _now: Any) -> None:
        self.async_write_ha_state()


class SolarAbove(BinarySensorEntity):
    """Aan als de verwachte zonnestroom (Forecast.Solar of Solcast) nu boven de zon-drempel ligt.
    Attribuut periodes: alle verwachte periodes boven de drempel, voor de gele balk op de blokkenkaart;
    per_uur: de verwachting per uur, ook voor de zonbalken op Start. Bestaat altijd, ook zonder
    dynamische prijs en als de zonverwachting pas later wordt toegevoegd (dan eerst leeg)."""

    _attr_has_entity_name = True
    _attr_name = "Zon verwacht boven drempel"
    _attr_icon = "mdi:white-balance-sunny"

    _attr_should_poll = False

    def __init__(self, entry: MshConfigEntry, hub: MshHub) -> None:
        self._entry = entry
        self._attr_unique_id = "msh_solar_above"
        self._attr_device_info = hub.device_info

    # lijsten horen niet in de geschiedenis (recorder): alleen voor de grafieken
    _unrecorded_attributes = frozenset({"periodes", "per_uur"})

    def _periods(self) -> list[tuple[Any, Any]]:
        threshold = float(self._entry.options.get(CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD))
        return periods_above(forecast_watts(self.hass), threshold)

    @property
    def is_on(self) -> bool:
        now = dt_util.utcnow()
        return any(s <= now < e for s, e in self._periods())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # per_uur: verwachte opwek (Wh) per uur van vandaag en morgen, voor de zonbalken in de prijsgrafieken
        today = dt_util.start_of_local_day()
        until = today + timedelta(days=2)
        per_uur = [[t.isoformat(), round(wh)] for t, wh in hourly(forecast_watts(self.hass)) if today <= t < until]
        return {"periodes": [[s.isoformat(), e.isoformat()] for s, e in self._periods()],
                "per_uur": per_uur,
                "drempel": self._entry.options.get(CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD)}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._tick, minute=(0, 15, 30, 45), second=1)
        )
        # na een herstart laadt de zonverwachting vaak later dan wij: kort daarna nog eens bijwerken
        self.async_on_remove(async_call_later(self.hass, 60, self._tick))
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_SOLAR_THRESHOLD, self._threshold_changed))

    @callback
    def _threshold_changed(self) -> None:
        self.async_write_ha_state()

    @callback
    def _tick(self, _now: Any) -> None:
        self.async_write_ha_state()


BLOCK_ACTIVE_IDS = tuple(f"msh_block_{k}_{h}h_active" for k in (CHEAP, EXPENSIVE) for h in BLOCK_HOURS) + (
    "msh_prices_tomorrow_known",)


class KioskScherm(BinarySensorEntity):
    """Staat het scherm van de kiosk aan? Home Assistant bewaart zo wanneer, en waardoor het aanging (kiosk_wekken.py)."""

    _attr_has_entity_name = True
    _attr_translation_key = "kiosk_screen"
    _attr_icon = "mdi:tablet"
    _attr_should_poll = False

    def __init__(self, hub: MshHub) -> None:
        self._attr_unique_id = SCHERM_ID
        self._attr_device_info = hub.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAAL_SCHERM, self.async_write_ha_state))

    @property
    def is_on(self) -> bool | None:
        return w.scherm if (w := self.hass.data.get(WEKKER)) is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        return dict(w.waardoor) if (w := self.hass.data.get(WEKKER)) is not None else {}


@callback
def _kiosk_scherm(hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    """De sensor komt er pas als er een tablet gekozen is; de meeste huizen hebben geen kiosk."""
    er_al = False

    @callback
    def kijk() -> None:
        nonlocal er_al
        if not er_al and (w := hass.data.get(WEKKER)) is not None and w.aan_het_werk:
            er_al = True
            async_add_entities([KioskScherm(entry.runtime_data.hub)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAAL_SCHERM, kijk))
    kijk()


async def async_setup_entry(
    hass: HomeAssistant, entry: MshConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    data = entry.runtime_data
    async_add_entities(
        [P1Online(data.hub), RestartRequired(data.coordinator, data.hub), TunnelConnected(data.coordinator, data.hub),
         SolarAbove(entry, data.hub)],
        update_before_add=True,
    )
    _kiosk_scherm(hass, entry, async_add_entities)
    # dynamische prijs uit: alles uit het register halen
    reg = er.async_get(hass)
    for uid in () if data.prices else BLOCK_ACTIVE_IDS:
        if (eid := reg.async_get_entity_id("binary_sensor", DOMAIN, uid)) is not None:
            reg.async_remove(eid)
    if data.prices is not None:
        async_add_entities([PriceBlockActive(data.prices, data.hub, k, h)
                            for k in (CHEAP, EXPENSIVE) for h in BLOCK_HOURS] + [TomorrowKnown(data.prices, data.hub)])
