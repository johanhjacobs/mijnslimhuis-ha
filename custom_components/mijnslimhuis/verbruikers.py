"""Grootverbruikers op Start en op de kiosk: vaatwasser, oven, auto, warmtepomp, ... De beheerder kiest een sjabloon en
wijst zijn eigen sensoren aan (verbruiker_flow.py). Alleen kijken, er wordt niets geschakeld.

Per apparaat maken we één sensor: uit, bezig of klaar. Watt, graden en laadniveau leest de kaart rechtstreeks uit de
gekozen sensoren, zodat die niet dubbel in de database komen.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN

SUBENTRY = "verbruiker"
SOORT, NAAM, ICOON = "soort", "naam", "icoon"
VERMOGEN, VANAF, STATUS, KLAAR_OM, TEMPERATUUR, DOEL, LAADNIVEAU, WATER, WATERDOEL, TELLER = (
    "vermogen", "vanaf", "status", "klaar_om", "temperatuur", "doel", "laadniveau", "watertemperatuur", "waterdoel", "teller")
ANDERS = "anders"
UIT, BEZIG, KLAAR = "uit", "bezig", "klaar"


@dataclass(frozen=True)
class Sjabloon:
    vanaf: int                          # W: daaronder geldt hij als uit
    velden: tuple[str, ...] = ()        # wat er naast vermogen en status te kiezen is
    naloop: int = 0                     # seconden onder de grens voor hij echt uit is (een oven tikt aan en uit)
    meldt_klaar: bool = False           # na afloop "Klaar", tot hij weer begint of KLAAR_BLIJFT voorbij is


SJABLONEN: dict[str, Sjabloon] = {
    "vaatwasser": Sjabloon(10, (TELLER, KLAAR_OM), 600, True),       # droogt een tijd zonder verbruik
    "wasmachine": Sjabloon(10, (TELLER, KLAAR_OM), 300, True),
    "droger": Sjabloon(10, (TELLER, KLAAR_OM), 300, True),
    "oven": Sjabloon(50, (TEMPERATUUR, DOEL), 300),
    "magnetron": Sjabloon(50),
    "kookplaat": Sjabloon(30, (), 60),
    "auto": Sjabloon(100, (LAADNIVEAU, KLAAR_OM), 60),
    "boiler": Sjabloon(50, (TEMPERATUUR, DOEL), 60),
    "warmtepomp": Sjabloon(100, (TEMPERATUUR, WATER, WATERDOEL)),        # maakt meestal ook het warme water: samen één apparaat
    "verwarming": Sjabloon(50, (TEMPERATUUR, DOEL)),
    ANDERS: Sjabloon(10, (TEMPERATUUR, KLAAR_OM)),
}
KLAAR_BLIJFT = timedelta(hours=1)        # korter als de deur opengaat (Johan 1-1)
MINSTENS = timedelta(minutes=10)        # korter gedraaid: even aangezet, geen "Klaar"

WEG = (STATE_UNAVAILABLE, STATE_UNKNOWN, "")
# wat apparaten zelf zeggen: klaar, in rust of bezig. Kennen we de stand niet, dan beslist het vermogen
AF = {"finished", "complete", "completed", "done", "end", "ended", "program_ended"}
RUST = AF | {"off", "idle", "standby", "stand_by", "inactive", "ready", "no_request", "none", "not_running", "stop", "stopped", "disconnected",
             "connected", "not_connected", "not_charging", "awaiting_start", "waiting_to_start", "programmed", "delayedstart", "delayed_start",
             "unplugged", "power_off", "evu", "uit", "false", "0"}
DOET = {"run", "running", "active", "in_use", "in_progress", "program_running", "pause", "paused", "washing", "wash", "rinsing", "rinse",
        "spinning", "spin", "drying", "dry", "cooking", "baking", "preheating", "preheat", "heating", "hot_water", "cooling", "defrost",
        "defrosting", "charging", "bezig", "true"}
MAAL = {"s": 1, "min": 60, "h": 3600, "d": 86400}


def uid(sid: str) -> str:
    return f"msh_verbruiker_{sid}"


def verbruikers(entry: ConfigEntry) -> list[ConfigSubentry]:
    return [s for s in entry.subentries.values() if s.subentry_type == SUBENTRY]


def getal(hass: HomeAssistant, entiteit: str | None) -> float | None:
    st = hass.states.get(entiteit or "")
    try:
        return float(st.state) if st else None
    except ValueError:
        return None


def watt(hass: HomeAssistant, entiteit: str | None) -> float | None:
    w = getal(hass, entiteit)
    return w * 1000 if w is not None and hass.states.get(entiteit).attributes.get("unit_of_measurement") == "kW" else w


def stand(hass: HomeAssistant, entiteit: str | None) -> str | None:
    """Wat het apparaat zelf zegt; bij een thermostaat wat hij nu doet, niet waar hij op staat."""
    st = hass.states.get(entiteit or "")
    if st is None or st.state in WEG:
        return None
    if entiteit.split(".")[0] == "climate":
        return str(st.attributes.get("hvac_action") or ("off" if st.state == "off" else "idle"))
    return st.state


def zegt(hass: HomeAssistant, entiteit: str | None) -> bool | None:
    """Is het apparaat volgens zijn eigen status bezig? None = dat valt er niet uit op te maken."""
    if (s := stand(hass, entiteit)) is None:
        return None
    soort, s = entiteit.split(".")[0], s.lower()
    if soort == "climate" and s != "off" and not hass.states.get(entiteit).attributes.get("hvac_action"):
        return None                                    # hij staat aan, maar zegt niet of hij verwarmt
    if s in RUST:
        return False
    return True if s in DOET or (s == "on" and soort == "binary_sensor") else None    # "on" van een stekker zegt alleen dat er stroom op staat


def draait(hass: HomeAssistant, k: dict[str, Any]) -> bool | None:
    """Is het apparaat nu bezig? De status heeft voorrang (Johan 28-12), anders beslist het vermogen. None = weten we niet."""
    if (z := zegt(hass, k.get(STATUS))) is not None:
        return z
    if k.get(VERMOGEN) and (w := watt(hass, k[VERMOGEN])) is not None:
        return w >= k[VANAF]
    if (s := stand(hass, k.get(STATUS))) is not None:  # geen vermogen en een stand die we niet kennen
        return s.lower() not in RUST
    return None


def deur(hass: HomeAssistant, k: dict[str, Any]) -> str | None:
    """De deursensor van hetzelfde apparaat als de status of de eindtijd, bijvoorbeeld van Home Connect. Hoeft niemand te kiezen."""
    reg = er.async_get(hass)
    for bron in (k.get(STATUS), k.get(KLAAR_OM)):
        if bron is None or (zelf := reg.async_get(bron)) is None or zelf.device_id is None:
            continue
        for e in er.async_entries_for_device(reg, zelf.device_id):
            if (e.domain == "binary_sensor" and "door" in (e.device_class, e.original_device_class)) or (
                    e.domain == "sensor" and e.translation_key == "door"):
                return e.entity_id
    return None


NIET = re.compile("return|export|terug|yesterday|gisteren|last_|vorige|previous")
PERIODE = re.compile("today|vandaag|day|dag|week|month|maand|year|jaar")


def teller(hass: HomeAssistant, k: dict[str, Any]) -> str | None:
    """De kWh-teller voor het verbruik per beurt (Johan 1-1): gekozen, of gevonden op hetzelfde apparaat als het vermogen.
    Blijven er meer over die even goed passen, dan raden we niet: de kaart telt dan het vermogen op."""
    if k.get(TELLER):
        return k[TELLER]
    reg = er.async_get(hass)
    if SJABLONEN[k[SOORT]].meldt_klaar and (w := reg.async_get(k.get(VERMOGEN) or "")) is not None and w.device_id is not None:
        def past(e: er.RegistryEntry) -> tuple[int, bool, bool]:
            gelijk = 0                                 # een meter met meer kanalen: stekker_2_power hoort bij stekker_2_energy
            for a, b in zip(w.entity_id.split("_"), e.entity_id.split("_")):
                if a != b:
                    break
                gelijk += 1
            return gelijk, not PERIODE.search(e.entity_id), "tota" in e.entity_id

        alle = sorted(((past(e), e.entity_id) for e in er.async_entries_for_device(reg, w.device_id)
                       if e.domain == "sensor" and "energy" in (e.device_class, e.original_device_class)
                       and (e.capabilities or {}).get("state_class") in ("total", "total_increasing") and not NIET.search(e.entity_id)),
                      reverse=True)
        if alle and (len(alle) == 1 or alle[0][0] != alle[1][0]):
            return alle[0][1]
    return None


def klaar_om(hass: HomeAssistant, entiteit: str | None) -> datetime | None:
    """Eindtijd uit een tijdstip, of uit een resterende tijd (getal met eenheid, of 1:23 / 1:23:00)."""
    st = hass.states.get(entiteit or "")
    if st is None or st.state in WEG:
        return None
    if (t := dt_util.parse_datetime(st.state)) is not None:
        return dt_util.as_utc(t)
    try:
        if ":" in st.state:
            u, m, *_ = st.state.split(":")
            rest = int(u) * 3600 + int(m) * 60
        else:
            rest = float(st.state) * MAAL.get(st.attributes.get("unit_of_measurement"), 60)
        return dt_util.as_utc(st.last_updated + timedelta(seconds=rest)) if rest > 0 else None
    except (ValueError, OverflowError):
        return None


def kaart(sub: ConfigSubentry, status: str | None, kwh: str | None = None) -> dict[str, Any]:
    """Wat de kaarten nodig hebben (frontend/msh-verbruikers.js)."""
    k = sub.data
    def thermostaat(e: str) -> bool:
        return e.split(".")[0] in ("climate", "water_heater")

    def warm(e: str, naam: str) -> dict[str, Any]:
        return {"id": e, "naam": naam, **({"attr": "current_temperature"} if thermostaat(e) else {})}

    def graden(e: str, doel: str | None, vak: str, namen: tuple[str, str]) -> list[dict[str, Any]]:
        """Huidig en ingesteld samen in een eigen grafiek (Johan 1-1); een thermostaat weet zijn doel zelf."""
        if not (doel := doel or (e if thermostaat(e) else None)):
            return [{**warm(e, namen[0]), "vak": vak}]
        return [{**warm(e, namen[0]), "vak": vak},
                {"id": doel, "naam": namen[1], "doel": True, "trap": True, "vak": vak,
                 **({"attr": "temperature"} if thermostaat(doel) else {})}]

    metingen = [{"id": k[VERMOGEN]}] if k.get(VERMOGEN) else []
    if k.get(TEMPERATUUR):
        metingen += graden(k[TEMPERATUUR], k.get(DOEL), "Temperatuur", ("Huidig", "Ingesteld"))
    if k.get(WATER):
        metingen += graden(k[WATER], k.get(WATERDOEL), "Temperatuur warm water", ("Warm water", "Doel warm water"))
    if k.get(LAADNIVEAU):
        metingen.append({"id": k[LAADNIVEAU], "naam": "Laadniveau"})
    return {"id": sub.subentry_id, "naam": sub.title, "soort": k[SOORT], "status": status, "metingen": metingen,
            **{v: k[v] for v in (ICOON, VERMOGEN, TEMPERATUUR, DOEL, LAADNIVEAU, WATER) if k.get(v)},
            **({"teller": kwh} if kwh else {}), **({"bron": k[STATUS]} if k.get(STATUS) else {})}


class VerbruikerSensor(RestoreEntity, SensorEntity):
    """Uit, bezig of klaar, met sinds wanneer en (als het apparaat dat zegt) hoe laat hij klaar is."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "verbruiker"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [UIT, BEZIG, KLAAR]

    def __init__(self, sub: ConfigSubentry) -> None:
        self._k = dict(sub.data)
        self._sjabloon = SJABLONEN[self._k[SOORT]]
        self._attr_unique_id = uid(sub.subentry_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"verbruiker_{sub.subentry_id}")}, name=sub.title, manufacturer="Mijn Slim Huis", model="Grootverbruiker")
        self._sinds: datetime | None = None
        self._klaar_om: datetime | None = None
        self._stil: datetime | None = None             # onder de grens sinds
        self._na = False                               # zegt zelf dat hij uit of klaar is, terwijl hij nog iets verbruikte
        self._deur: str | None = None
        self._wekker: CALLBACK_TYPE | None = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"sinds": self._sinds, "klaar_om": self._klaar_om}

    async def async_added_to_hass(self) -> None:
        if (oud := await self.async_get_last_state()) is not None and oud.state in self._attr_options:
            self._attr_native_value = oud.state
            self._sinds = dt_util.parse_datetime(str(oud.attributes.get("sinds") or ""))
        bronnen = [self._k[v] for v in (VERMOGEN, STATUS, KLAAR_OM) if self._k.get(v)]
        if self._sjabloon.meldt_klaar and (d := deur(self.hass, self._k)) is not None:
            self._deur = d
            bronnen.append(d)
        self.async_on_remove(async_track_state_change_event(self.hass, bronnen, self._veranderd))
        self.async_on_remove(self._stop_wekker)
        self._reken()

    @callback
    def _stop_wekker(self) -> None:
        if self._wekker:
            self._wekker()
        self._wekker = None

    @callback
    def _veranderd(self, _event: Event[EventStateChangedData]) -> None:
        was = (self.available, self.native_value, self._sinds, self._klaar_om)
        self._reken()
        if was != (self.available, self.native_value, self._sinds, self._klaar_om):    # het vermogen verandert elke seconde
            self.async_write_ha_state()

    @callback
    def _later(self, seconden: float) -> None:
        @callback
        def nu(_nu: datetime) -> None:
            self._wekker = None
            self._reken()
            self.async_write_ha_state()

        self._wekker = async_call_later(self.hass, max(1, seconden), nu)

    @callback
    def _zet(self, waarde: str, sinds: datetime) -> None:
        if waarde != self._attr_native_value or self._sinds is None:
            self._attr_native_value, self._sinds = waarde, sinds

    def _leeg(self) -> bool:
        """Ging de deur open nadat hij klaar was? Stond hij al open (sommige vaatwassers drogen zo), dan telt dat niet."""
        st = self.hass.states.get(self._deur or "")
        return st is not None and st.state in ("open", "on") and self._sinds is not None and st.last_changed > self._sinds

    @callback
    def _reken(self) -> None:
        self._stop_wekker()
        nu, aan = dt_util.utcnow(), draait(self.hass, self._k)
        self._attr_available = aan is not None
        if aan is None:
            return
        zelf = zegt(self.hass, self._k.get(STATUS))
        w = watt(self.hass, self._k.get(VERMOGEN))
        self._na = (self._na or zelf is False) and w is not None and w >= self._k[VANAF]
        if aan and zelf is None and self._na:          # status net weg en de pomp loopt nog na: dat is geen nieuwe beurt
            aan = False
        if aan:
            self._stil = None
            self._zet(BEZIG, nu)
        elif self._attr_native_value == BEZIG:
            self._stil = self._stil or nu
            wacht = 0 if zelf is False else self._sjabloon.naloop - (nu - self._stil).total_seconds()
            if wacht > 0:
                self._later(wacht)
            else:                                      # hij was al klaar toen hij onder de grens zakte
                lang = self._sinds is not None and self._stil - self._sinds >= MINSTENS
                self._zet(KLAAR if self._sjabloon.meldt_klaar and lang else UIT, self._stil)
        elif self._attr_native_value != KLAAR:
            self._zet(UIT, nu)
        if self._attr_native_value == KLAAR and self._sinds is not None:
            if (rest := (self._sinds + KLAAR_BLIJFT - nu).total_seconds()) > 0 and not self._leeg():
                self._later(rest)
            else:
                self._zet(UIT, nu)
        straks = klaar_om(self.hass, self._k.get(KLAAR_OM)) if self._attr_native_value == BEZIG else None
        if straks is None or straks <= nu:
            self._klaar_om = None
        elif self._klaar_om is None or abs(straks - self._klaar_om) >= timedelta(minutes=2):   # een aftelling schommelt wat
            self._klaar_om = straks.replace(second=0, microsecond=0)


@callback
def voeg_verbruikers_toe(entry: ConfigEntry, add: AddConfigEntryEntitiesCallback) -> None:
    for sub in verbruikers(entry):
        add([VerbruikerSensor(sub)], config_subentry_id=sub.subentry_id)
