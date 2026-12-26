"""Slimme regels: de entiteiten. Elk gekoppeld apparaat is een eigen apparaat onder "Mijn Slim Huis"; daarnaast een
hoofdschakelaar, "doe alsof" en een sensor met het logboek."""
from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import MATCH_ALL, UnitOfTemperature
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import koppelen, regels
from .const import DOMAIN
from .hub import MshHub
from .prices import BLOCK_HOURS
from .regelaar import ALSOF, ALSOF_NIET, Regel, Regelaar

KLAAR_OM = [regels.KLAAR_NIET, "06:00", "06:30", "07:00", "07:30", "08:00", "08:30", "09:00"]
SIGNALEN = ["groen", "rood", "gewoon", "verkoop_onder_nul", "inkoop_onder_nul", "geen_prijs"]
UIT_STAND = "staat_uit"

UNIQUE_MASTER = "msh_switch_rules"
UNIQUE_ALSOF = "msh_select_rules_pretend"
UNIQUE_LOG = "msh_rules"


def uid(r: Regel | str, wat: str) -> str:
    return f"msh_regel_{r if isinstance(r, str) else r.id}_{wat}"


class _Basis(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, regelaar: Regelaar) -> None:
        self._regelaar = regelaar

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._regelaar.luister(self.async_write_ha_state))


class _VanRegel(_Basis):
    _wat: str

    def __init__(self, regelaar: Regelaar, r: Regel) -> None:
        super().__init__(regelaar)
        self._r = r
        self._attr_unique_id = uid(r, self._wat)
        self._attr_translation_key = f"regel_{self._wat}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"regel_{r.id}")}, name=r.titel, manufacturer="Mijn Slim Huis", model="Slimme regel",
            via_device=(DOMAIN, "huis"))


# ---- per apparaat ----
class RegelAan(_VanRegel, SwitchEntity):
    """Slim regelen aan of uit. Uit = wij blijven eraf en alles staat gewoon."""

    _wat = "aan"
    _attr_icon = "mdi:auto-mode"

    @property
    def is_on(self) -> bool:
        return self._r.aan

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._regelaar.zet_optie(self._r, "aan", True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._regelaar.zet_optie(self._r, "aan", False)


class RegelMeekijken(_VanRegel, SwitchEntity):
    """Meekijken: alleen in het logboek, er wordt niets geschakeld. Zo begint elk nieuw apparaat."""

    _wat = "meekijken"
    _attr_icon = "mdi:eye-outline"

    @property
    def is_on(self) -> bool:
        return self._r.meekijken

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._regelaar.zet_optie(self._r, "meekijken", True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._regelaar.zet_optie(self._r, "meekijken", False)


class RegelNuAan(_VanRegel, SwitchEntity):
    """Nu toch aan, ook bij rood. Gaat vanzelf weer over op slim regelen."""

    _wat = "nu_aan"
    _attr_icon = "mdi:hand-back-right-outline"

    @property
    def is_on(self) -> bool:
        return bool(self._r.hand and not self._r.hand.get("test") and self._r.hand["stand"] == regels.AAN)

    @property
    def available(self) -> bool:
        return self._r.aan and self._regelaar.aan and not self._r.meekijken

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._regelaar.nu_aan(self._r, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._regelaar.nu_aan(self._r, False)


class RegelUren(_VanRegel, SelectEntity):
    """Hoe lang het groene en rode blok voor dit apparaat duurt."""

    _wat = "uren"
    _attr_icon = "mdi:timer-outline"
    _attr_options = [str(u) for u in BLOCK_HOURS]

    @property
    def current_option(self) -> str:
        return str(self._r.uren)

    async def async_select_option(self, option: str) -> None:
        self._regelaar.zet_optie(self._r, "uren", int(option))


class RegelKlaarOm(_VanRegel, SelectEntity):
    """Auto: voor hoe laat hij 's ochtends geladen moet zijn."""

    _wat = "klaar_om"
    _attr_icon = "mdi:clock-check-outline"
    _attr_options = KLAAR_OM

    @property
    def current_option(self) -> str:
        return self._r.klaar_om

    async def async_select_option(self, option: str) -> None:
        self._regelaar.zet_optie(self._r, "klaar_om", option)


class _RegelGraden(_VanRegel, NumberEntity):
    """Warm water: de temperatuur bij groen, gewoon of rood. De bewoner mag dit zelf wijzigen."""

    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.BOX

    @property
    def native_min_value(self) -> float:
        return koppelen.grenzen(self._regelaar.hass, self._r.k)[0]

    @property
    def native_max_value(self) -> float:
        return koppelen.grenzen(self._regelaar.hass, self._r.k)[1]

    @property
    def native_value(self) -> float | None:
        return (self._r.graden or {}).get(self._wat)

    async def async_set_native_value(self, value: float) -> None:
        self._regelaar.zet_graden(self._r, self._wat, value)


class RegelGradenGroen(_RegelGraden):
    _wat = koppelen.DOEL_GROEN
    _attr_icon = "mdi:thermometer-chevron-up"


class RegelGradenGewoon(_RegelGraden):
    _wat = koppelen.DOEL_GEWOON
    _attr_icon = "mdi:thermometer"


class RegelGradenRood(_RegelGraden):
    _wat = koppelen.DOEL_ROOD
    _attr_icon = "mdi:thermometer-chevron-down"


class RegelStatus(_VanRegel, SensorEntity):
    """Wat het apparaat nu doet; het waarom staat in de attributen. Alleen de reden gaat mee in de geschiedenis."""

    _wat = "status"
    _attr_icon = "mdi:auto-mode"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [*regels.STANDEN, UIT_STAND]
    _unrecorded_attributes = frozenset({"soort", "tekst", "tot", "fout", "anders_gezet", "koppeling", "verloop", "doel", "keuzes", "hand"})

    @property
    def native_value(self) -> str | None:
        d = self._r.besluit
        return None if d is None else UIT_STAND if d.reden == "uit" else d.stand

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._regelaar.toestand(self._r)


class RegelTesten(_VanRegel, ButtonEntity):
    """Koppeling proberen: een minuut in de andere stand en dan terug, ook bij meekijken."""

    _wat = "testen"
    _attr_icon = "mdi:play-circle-outline"

    async def async_press(self) -> None:
        await self._regelaar.test(self._r)


class RegelNuStarten(_VanRegel, ButtonEntity):
    """Vaatwasser: niet wachten op groen."""

    _wat = "nu_starten"
    _attr_icon = "mdi:play"

    async def async_press(self) -> None:
        await self._regelaar.nu_starten(self._r)


class RegelKlaargezet(_VanRegel, SwitchEntity):
    """Vaatwasser met de knop: er zit een nieuwe vaat in en hij mag aan. Gaat vanzelf uit zodra hij begint."""

    _wat = "klaargezet"
    _attr_icon = "mdi:dishwasher"

    @property
    def is_on(self) -> bool:
        return self._r.nieuwe_vaat

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._regelaar.zet_klaar(self._r, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._regelaar.zet_klaar(self._r, False)


# ---- voor alles samen ----
class HoofdSchakelaar(_Basis, SwitchEntity):
    _attr_translation_key = "rules"
    _attr_icon = "mdi:auto-mode"
    _attr_unique_id = UNIQUE_MASTER

    def __init__(self, regelaar: Regelaar, hub: MshHub) -> None:
        super().__init__(regelaar)
        self._attr_device_info = hub.device_info

    @property
    def is_on(self) -> bool:
        return self._regelaar.aan

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._regelaar.zet_aan(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._regelaar.zet_aan(False)


class AlsofKeuze(_Basis, SelectEntity):
    """Beheer: een kwartier doen alsof stroom goedkoop, duur of onder nul is, om alles te kunnen testen."""

    _attr_translation_key = "rules_pretend"
    _attr_icon = "mdi:drama-masks"
    _attr_unique_id = UNIQUE_ALSOF
    _attr_options = list(ALSOF)

    def __init__(self, regelaar: Regelaar, hub: MshHub) -> None:
        super().__init__(regelaar)
        self._attr_device_info = hub.device_info

    @property
    def current_option(self) -> str:
        return self._regelaar.alsof["wat"] if self._regelaar.alsof else ALSOF_NIET

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"tot": self._regelaar.alsof["tot"] if self._regelaar.alsof else None}

    async def async_select_option(self, option: str) -> None:
        self._regelaar.zet_alsof(option)


class Logboek(_Basis, SensorEntity):
    """Wat voor moment het is (groen, rood, onder nul) en wat er de laatste tijd gebeurd is."""

    _attr_translation_key = "rules"
    _attr_icon = "mdi:clipboard-text-clock-outline"
    _attr_unique_id = UNIQUE_LOG
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = SIGNALEN
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(self, regelaar: Regelaar, hub: MshHub) -> None:
        super().__init__(regelaar)
        self._attr_device_info = hub.device_info

    @property
    def native_value(self) -> str:
        return self._regelaar.nu_signaal()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"log": list(reversed(self._regelaar.log))}


PER_REGEL: dict[str, tuple[type[_VanRegel], ...]] = {
    "switch": (RegelAan, RegelMeekijken, RegelNuAan, RegelKlaargezet),
    "select": (RegelUren, RegelKlaarOm),
    "number": (RegelGradenGroen, RegelGradenGewoon, RegelGradenRood),
    "sensor": (RegelStatus,),
    "button": (RegelTesten, RegelNuStarten),
}
SAMEN: dict[str, type[_Basis]] = {"switch": HoofdSchakelaar, "select": AlsofKeuze, "sensor": Logboek}
UNIQUE_SAMEN = {"switch": UNIQUE_MASTER, "select": UNIQUE_ALSOF, "sensor": UNIQUE_LOG}


def past(klasse: type[_VanRegel], r: Regel) -> bool:
    """Niet elk apparaat heeft elke knop."""
    soort = r.soort
    if issubclass(klasse, _RegelGraden):
        return r.eigen_graden
    if klasse is RegelNuAan:
        return soort in regels.VERBRUIKERS
    if klasse is RegelNuStarten:
        return soort == regels.VAATWASSER
    if klasse is RegelKlaargezet:
        return r.met_knop
    if klasse is RegelUren:
        return soort in regels.MET_BLOKKEN
    if klasse is RegelKlaarOm:
        return soort == regels.AUTO
    return True


def voeg_toe(platform: str, regelaar: Regelaar | None, hub: MshHub, add: AddConfigEntryEntitiesCallback) -> None:
    """De entiteiten van dit platform, elk bij het eigen gekoppelde apparaat."""
    if regelaar is None:
        return
    if not regelaar.regels:                            # laatste apparaat losgekoppeld: hoofdschakelaar en logboek ook weg
        reg = er.async_get(regelaar.hass)
        if (u := UNIQUE_SAMEN.get(platform)) and (eid := reg.async_get_entity_id(platform, DOMAIN, u)):
            reg.async_remove(eid)
        return
    if (samen := SAMEN.get(platform)) is not None:
        add([samen(regelaar, hub)])
    for r in regelaar.regels.values():
        if platform == "switch" and not r.met_knop:    # weer klaarzetten met Remote Start: de knop opruimen
            reg = er.async_get(regelaar.hass)
            if eid := reg.async_get_entity_id(platform, DOMAIN, uid(r, RegelKlaargezet._wat)):
                reg.async_remove(eid)
        add([k(regelaar, r) for k in PER_REGEL[platform] if past(k, r)], config_subentry_id=r.id)
