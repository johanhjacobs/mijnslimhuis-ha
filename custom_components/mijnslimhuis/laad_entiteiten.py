"""Entiteiten van het laadadvies voor de thuisbatterij: een sensor met het advies en de instellingen. Alleen meekijken."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity, EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .accusturing import STANDEN as STANDEN_REGELT, AccuSturing
from .const import DOMAIN
from .laadadvies import INSTELLINGEN, STANDEN, Instelling, LaadAdviseur

UNIQUE_ADVIES = "msh_battery_advice"
UNIQUE_REGELT = "msh_battery_control"


def uid(i: Instelling) -> str:
    return f"msh_number_{i.sleutel}"


UNIEK = {"sensor": (UNIQUE_ADVIES,), "number": tuple(uid(i) for i in INSTELLINGEN)}


class _Basis(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, adviseur: LaadAdviseur) -> None:
        self._adviseur = adviseur
        self._attr_device_info = adviseur.hub.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._adviseur.luister(self.async_write_ha_state))


class LaadAdvies(_Basis, SensorEntity):
    """Wat de batterij nu het beste kan doen. Er wordt niets aangestuurd."""

    _attr_translation_key = "battery_advice"
    _attr_unique_id = UNIQUE_ADVIES
    _attr_icon = "mdi:home-battery-outline"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STANDEN
    # uit_net, voordeel en laadniveau gaan wel mee: daarmee is later te vergelijken met wat de batterij echt deed
    _unrecorded_attributes = frozenset({"tekst", "verloop", "tot", "zonuren"})

    @property
    def native_value(self) -> str:
        return self._adviseur.stand

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._adviseur.gegevens


class LaadInstelling(_Basis, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, adviseur: LaadAdviseur, i: Instelling) -> None:
        super().__init__(adviseur)
        self._i = i
        self._attr_translation_key = i.sleutel
        self._attr_unique_id = uid(i)
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = i.laagst, i.hoogst, i.stap
        self._attr_native_unit_of_measurement = i.eenheid

    @property
    def native_value(self) -> float:
        return self._adviseur.instelling(self._i)

    async def async_set_native_value(self, value: float) -> None:
        self._adviseur.zet_instelling(self._i, value)


class AccuRegelt(SensorEntity):
    """Regelt Mijn Slim Huis de batterijen, en wat doet elke batterij?"""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "battery_control"
    _attr_unique_id = UNIQUE_REGELT
    _attr_icon = "mdi:home-battery"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STANDEN_REGELT
    _unrecorded_attributes = frozenset({"batterijen", "uitgezet"})

    def __init__(self, sturing: AccuSturing) -> None:
        self._sturing = sturing
        self._attr_device_info = sturing.hub.device_info

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._sturing.luister(self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        return self._sturing.stand

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._sturing.toestand()


def voeg_sturing_toe(hass: HomeAssistant, sturing: AccuSturing | None, add: AddConfigEntryEntitiesCallback) -> None:
    if sturing is not None:
        add([AccuRegelt(sturing)])
        return
    reg = er.async_get(hass)
    if eid := reg.async_get_entity_id("sensor", DOMAIN, UNIQUE_REGELT):
        reg.async_remove(eid)


def voeg_advies_toe(hass: HomeAssistant, platform: str, adviseur: LaadAdviseur | None, add: AddConfigEntryEntitiesCallback) -> None:
    if adviseur is None:                               # optie uit of geen batterij: ook uit het register
        reg = er.async_get(hass)
        for u in UNIEK[platform]:
            if eid := reg.async_get_entity_id(platform, DOMAIN, u):
                reg.async_remove(eid)
        return
    add([LaadAdvies(adviseur)] if platform == "sensor" else [LaadInstelling(adviseur, i) for i in INSTELLINGEN])
