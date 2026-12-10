"""Centrale bron van waarheid: welke bronentiteiten horen bij dit huis."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from . import calc
from .const import (
    CONF_SOLAR_ENERGY,
    CONF_SOLAR_POWER,
    DOMAIN,
    LABEL_SOLAR_ENERGY,
    LABEL_SOLAR_POWER,
)
from .p1 import P1Sources, discover_p1


class MshHub:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, version: str) -> None:
        self.hass = hass
        self.entry = entry
        self.p1: P1Sources | None = None
        self.solar_energy_ids: tuple[str, ...] = ()
        self.solar_power_ids: tuple[str, ...] = ()
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, "huis")},
            name="Mijn Slim Huis",
            manufacturer="Mijn Slim Huis de Kempen",
            model="Slim Huis hub",
            sw_version=version,
        )
        self.refresh()

    # ---- bronnen ----
    def _solar_ids(self, conf_key: str, label_id: str) -> tuple[str, ...]:
        ids = list(self.entry.options.get(conf_key, []))
        reg = er.async_get(self.hass)
        ids += [e.entity_id for e in er.async_entries_for_label(reg, label_id)]
        return tuple(dict.fromkeys(i for i in ids if not i.startswith(f"sensor.{DOMAIN}")))

    def resolve(self) -> tuple[P1Sources | None, tuple[str, ...], tuple[str, ...]]:
        return (
            discover_p1(self.hass),
            self._solar_ids(CONF_SOLAR_ENERGY, LABEL_SOLAR_ENERGY),
            self._solar_ids(CONF_SOLAR_POWER, LABEL_SOLAR_POWER),
        )

    @callback
    def refresh(self) -> None:
        self.p1, self.solar_energy_ids, self.solar_power_ids = self.resolve()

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

    def solar_power(self) -> float | None:
        return calc.solar_power(self.solar_power_ids, self.get)

    def solar_self_use(self) -> float | None:
        return calc.solar_self_use(self.solar_power(), self.net_power())
