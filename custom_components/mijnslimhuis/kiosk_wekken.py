"""Het scherm van de kiosk (een iPad) echt uit laten gaan en weer wekken als er iets gebeurt.

Een webpagina of app kan het scherm van een iPad niet uit- of aanzetten. Wel gaat hij zelf in slaap (automatisch
slot), en een melding maakt hem weer wakker. Begeleide toegang verbergt de melding; je ziet dan meteen het dashboard.

De pagina op de tablet laat elke paar seconden weten dat hij in beeld is (async_teken). Slaapt de tablet, dan stopt dat
vanzelf. Een melding naar een tablet die al aan is, stelt het automatisch slot niet uit, dus die sturen we niet. Zo mag
een automatisering de actie kiosk_wekken gerust elke halve minuut doen, en blijft het toch ver onder de 500 meldingen
per dag die mogen.

Wanneer het scherm aan moet, en wanneer juist niet (alarm, nacht), verschilt per huis. Dat staat dus niet hier: daar zijn
de acties kiosk_wekken en kiosk_bericht voor, en de gebeurtenis mijnslimhuis_bericht (Johan 25-12).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_BERICHT

_LOGGER = logging.getLogger(__name__)

IN_BEELD = timedelta(seconds=25)                       # zo lang na het laatste teken is het scherm nog aan (teken elke 10 s)
OPNIEUW = [timedelta(minutes=m) for m in (1, 2, 5, 15)]  # wordt hij niet wakker, dan steeds minder vaak proberen
NIEUW_NA = timedelta(seconds=150)                    # zo lang niet gevraagd: er stond niets meer aan
GELUID_NA = 8                                          # seconden na het wekken, als er dan nog geen teken is
BERICHT_GELDIG = timedelta(minutes=10)
TAG = f"{DOMAIN}_kiosk"


@dataclass
class Bericht:
    id: str
    soort: str
    titel: str
    tekst: str
    sinds: datetime


class Wekker:
    """Houdt bij of het scherm aan is en wekt het als dat nodig is."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self.hass = hass
        self.o = options
        self.teken: datetime | None = None             # laatst iets gehoord van de tablet
        self.gewekt: datetime | None = None
        self.pogingen = 0
        self.fout: str | None = None                   # waarom de laatste melding niet verstuurd kon worden
        self.bericht: Bericht | None = None
        self.gevraagd: datetime | None = None          # laatste keer dat een automatisering het scherm aan wilde
        self._geluid: CALLBACK_TYPE | None = None      # het geluid van een bericht moet nog
        self._los: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> None:
        self._los = self.hass.bus.async_listen(EVENT_BERICHT, self._van_regel)

    @callback
    def async_stop(self) -> None:
        for wat in ("_los", "_geluid"):
            if (los := getattr(self, wat)) is not None:
                los()
                setattr(self, wat, None)

    @callback
    def async_options(self, options: dict[str, Any]) -> None:
        """Nieuwe keuzes van de beheerpagina."""
        self.o = options

    @property
    def aan_het_werk(self) -> bool:
        return bool(self.o["enabled"] and self.o["wake_tablet"])

    @property
    def in_beeld(self) -> bool:
        return self.teken is not None and dt_util.utcnow() - self.teken < IN_BEELD

    @callback
    def async_wek(self) -> None:
        """Het scherm moet aan zijn (actie kiosk_wekken). Is het al aan, dan gebeurt er niets."""
        nu, vorige = dt_util.utcnow(), self.gevraagd
        self.gevraagd = nu
        if vorige is None or nu - vorige > NIEUW_NA:   # er gaat net iets aan: niet wachten op eerdere pogingen
            self.pogingen = 0
        if not self.aan_het_werk or self.in_beeld:
            return
        wacht = OPNIEUW[min(self.pogingen, len(OPNIEUW)) - 1] if self.pogingen else timedelta(0)
        if self.gewekt is None or nu - self.gewekt >= wacht:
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
            self.fout = f"notify.{dienst} bestaat niet"
            _LOGGER.debug("Kiosk wekken: %s", self.fout)
            return
        data = {"message": tekst, "data": {"tag": TAG, "push": {"sound": "default" if geluid else "none"}}}
        if titel:
            data["title"] = titel
        self.hass.async_create_task(self._roep(dienst, data), f"{DOMAIN}_kiosk_wekken")

    async def _roep(self, dienst: str, data: dict[str, Any]) -> None:
        self.fout = None
        try:
            await self.hass.services.async_call("notify", dienst, data, blocking=True)
        except Exception as err:  # noqa: BLE001 - geen internet of telefoon weg mag verder niets raken
            self.fout = str(err) or type(err).__name__
            _LOGGER.debug("Kiosk wekken lukte niet: %s", err)

    # ---------- berichten ----------

    @callback
    def _van_regel(self, event: Event) -> None:
        """Slimme regel heeft iets te melden. Alleen als de beheerder dat zo wil; anders regelt een automatisering het."""
        if self.o["notes"]:
            d = event.data
            self.async_bericht(d["titel"], d["tekst"], d["soort"], geluid=self.o["sound"])

    @callback
    def async_bericht(self, titel: str, tekst: str = "", soort: str = "", geluid: bool = True, wekken: bool = True) -> None:
        """Groot op het scherm, en zo nodig eerst het scherm wekken."""
        if not self.o["enabled"]:
            return
        nu = dt_util.utcnow()
        self.bericht = Bericht(nu.isoformat(), soort, titel, tekst, nu)
        if not self.aan_het_werk:
            return
        if not self.in_beeld and wekken:
            self._wek()
        if geluid and self._geluid is None and (wekken or self.in_beeld):
            # een geluid tijdens het wekken breekt af, dus dat komt pas als het scherm aan is
            self._geluid = async_call_later(self.hass, 0 if self.in_beeld else GELUID_NA, self._speel)

    @callback
    def _speel(self, _nu: datetime | None = None) -> None:
        if self._geluid is not None:
            self._geluid()
            self._geluid = None
        if self.bericht is not None:
            self._stuur(self.bericht.tekst or self.bericht.titel, self.bericht.titel, geluid=True)

    # ---------- de tablet ----------

    @callback
    def async_teken(self, app: bool) -> dict[str, Any]:
        """De pagina is in beeld. Antwoord: moet het scherm aan blijven, en welk bericht hoort op het scherm."""
        nu = dt_util.utcnow()
        if app:                                        # een browser elders als kiosk zegt niets over de tablet
            self.teken, self.pogingen = nu, 0
            if self._geluid is not None:
                self._speel()
        b = self.bericht
        if b is not None and nu - b.sinds > BERICHT_GELDIG:
            b = self.bericht = None
        return {"active": self.gevraagd is not None and nu - self.gevraagd < NIEUW_NA,
                "note": None if b is None else {"id": b.id, "kind": b.soort, "title": b.titel, "text": b.tekst}}
