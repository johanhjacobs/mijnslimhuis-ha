"""Het scherm van de kiosk (een iPad) echt uit laten gaan en weer wekken als er iets gebeurt.

Een webpagina of app kan het scherm van een iPad niet uit- of aanzetten. Wel gaat hij zelf in slaap (automatisch
slot), en een melding maakt hem weer wakker. Begeleide toegang verbergt de melding; je ziet dan meteen het dashboard.

De pagina op de tablet laat elke paar seconden weten dat hij in beeld is (async_teken). Slaapt de tablet, dan stopt dat
vanzelf. Een melding naar een tablet die al aan is, stelt het automatisch slot niet uit, dus die sturen we niet. We
wekken pas als er iets aanstaat en we niets meer horen. Zo blijft het ver onder de 500 meldingen per dag die mogen.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_BERICHT

_LOGGER = logging.getLogger(__name__)

KIJKEN = timedelta(seconds=15)
IN_BEELD = timedelta(seconds=25)                       # zo lang na het laatste teken is het scherm nog aan (teken elke 10 s)
OPNIEUW = [timedelta(minutes=m) for m in (1, 2, 5, 15)]  # wordt hij niet wakker, dan steeds minder vaak proberen
GELUID_NA = 8                                          # seconden na het wekken, als er dan nog geen teken is
BERICHT_GELDIG = timedelta(minutes=10)
UIT = {"off", "standby", "idle", "closed", "not_home", "unavailable", "unknown", "", "0"}
ALARM_UIT = {"disarmed", "off", "uit", "uitgeschakeld", "unavailable", "unknown", "", "0"}   # elke andere stand is aan
TAG = f"{DOMAIN}_kiosk"


@dataclass
class Bericht:
    id: str
    soort: str
    titel: str
    tekst: str
    sinds: datetime


def staat_aan(hass: HomeAssistant, entiteit: str, boven: float | None) -> bool:
    """Staat dit apparaat aan? Met `boven` telt het getal van de sensor, bv. meer dan 50 W."""
    if (st := hass.states.get(entiteit)) is None:
        return False
    if boven is None:
        return st.state.lower() not in UIT
    try:
        return float(st.state) > boven
    except ValueError:
        return False


class Wekker:
    """Houdt bij of het scherm aan is en wekt het als dat nodig is."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self.hass = hass
        self.o = options
        self.teken: datetime | None = None             # laatst iets gehoord van de tablet
        self.gewekt: datetime | None = None
        self.pogingen = 0
        self.bericht: Bericht | None = None
        self._was_aan = False
        self._geluid: CALLBACK_TYPE | None = None      # het geluid van een bericht moet nog
        self._volg: CALLBACK_TYPE | None = None
        self._los: list[Callable[[], None]] = []

    @callback
    def async_start(self) -> None:
        self._los = [async_track_time_interval(self.hass, self._kijk, KIJKEN),
                     async_dispatcher_connect(self.hass, SIGNAL_BERICHT, self.async_bericht)]
        self.async_options(self.o)

    @callback
    def async_stop(self) -> None:
        for los in self._los:
            los()
        self._los = []
        for wat in ("_volg", "_geluid"):
            if (los := getattr(self, wat)) is not None:
                los()
                setattr(self, wat, None)

    @callback
    def async_options(self, options: dict[str, Any]) -> None:
        """Nieuwe keuzes van de beheerpagina."""
        self.o = options
        if self._volg is not None:
            self._volg()
            self._volg = None
        if wie := [w["entity"] for w in options["wake_by"]]:
            self._volg = async_track_state_change_event(self.hass, wie, self._veranderd)
        self._was_aan = self.iets_aan

    @property
    def aan_het_werk(self) -> bool:
        return bool(self.o["enabled"] and self.o["wake_tablet"])

    @property
    def stil(self) -> bool:
        """Het alarm staat aan: er is niemand, dus helemaal niets doen (Johan 25-12)."""
        st = self.hass.states.get(self.o["alarm"]) if self.o["alarm"] else None
        return st is not None and st.state.lower() not in ALARM_UIT

    @property
    def iets_aan(self) -> bool:
        return any(staat_aan(self.hass, w["entity"], w["above"]) for w in self.o["wake_by"])

    @property
    def in_beeld(self) -> bool:
        return self.teken is not None and dt_util.utcnow() - self.teken < IN_BEELD

    @callback
    def _veranderd(self, _event: Event) -> None:
        """Gaat er net iets aan, dan meteen kijken en niet wachten op een eerdere poging."""
        aan, was = self.iets_aan, self._was_aan
        self._was_aan = aan
        if aan and not was:
            self.pogingen = 0
            self._kijk()

    @callback
    def _kijk(self, _nu: datetime | None = None) -> None:
        if not self.aan_het_werk or self.stil or self.in_beeld or not self.iets_aan:
            return
        wacht = OPNIEUW[min(self.pogingen, len(OPNIEUW)) - 1] if self.pogingen else timedelta(0)
        if self.gewekt is None or dt_util.utcnow() - self.gewekt >= wacht:
            self._wek()

    @callback
    def _wek(self) -> None:
        self.gewekt = dt_util.utcnow()
        self.pogingen += 1
        self._stuur("Het scherm gaat aan.")

    @callback
    def _stuur(self, tekst: str, titel: str | None = None, geluid: bool = False) -> None:
        dienst = self.o["wake_tablet"].removeprefix("notify.")
        if not self.hass.services.has_service("notify", dienst):
            _LOGGER.debug("Kiosk wekken: %s bestaat (nog) niet", dienst)
            return
        data = {"message": tekst, "data": {"tag": TAG, "push": {"sound": "default" if geluid else "none"}}}
        if titel:
            data["title"] = titel
        self.hass.async_create_task(self._roep(dienst, data), f"{DOMAIN}_kiosk_wekken")

    async def _roep(self, dienst: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call("notify", dienst, data, blocking=True)
        except Exception as err:  # noqa: BLE001 - geen internet of telefoon weg mag verder niets raken
            _LOGGER.debug("Kiosk wekken lukte niet: %s", err)

    # ---------- berichten ----------

    @callback
    def async_bericht(self, soort: str, titel: str, tekst: str, proef: bool = False) -> None:
        """Bericht van een slimme regel: groot op het scherm, en zo nodig eerst het scherm wekken, ook 's nachts (Johan 25-12)."""
        if not self.o["enabled"] or self.stil or not (self.o["notes"] or proef):
            return
        nu = dt_util.utcnow()
        self.bericht = Bericht(nu.isoformat(), soort, titel, tekst, nu)
        if not self.aan_het_werk:
            return
        if not self.in_beeld:
            self._wek()
        if self.o["sound"] and self._geluid is None:
            # een geluid tijdens het wekken breekt af, dus dat komt pas als het scherm aan is
            self._geluid = async_call_later(self.hass, 0 if self.in_beeld else GELUID_NA, self._speel)

    @callback
    def _speel(self, _nu: datetime | None = None) -> None:
        if self._geluid is not None:
            self._geluid()
            self._geluid = None
        if self.bericht is not None and not self.stil:
            self._stuur(self.bericht.tekst or self.bericht.titel, self.bericht.titel, geluid=True)

    # ---------- de tablet ----------

    @callback
    def async_teken(self, app: bool) -> dict[str, Any]:
        """De pagina is in beeld. Antwoord: staat er iets aan, en welk bericht hoort op het scherm."""
        nu = dt_util.utcnow()
        if app:                                        # een browser elders als kiosk zegt niets over de tablet
            self.teken, self.pogingen = nu, 0
            if self._geluid is not None:
                self._speel()
        b, stil = self.bericht, self.stil
        if b is not None and (stil or nu - b.sinds > BERICHT_GELDIG):
            b = self.bericht = None
        return {"active": self.iets_aan and not stil, "quiet": stil,
                "note": None if b is None else {"id": b.id, "kind": b.soort, "title": b.titel, "text": b.tekst}}
