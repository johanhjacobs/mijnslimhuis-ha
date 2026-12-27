"""Het scherm van de kiosk (een iPad) echt uit laten gaan en weer wekken als er iets gebeurt.

Een webpagina of app kan het scherm van een iPad niet uit- of aanzetten. Wel gaat hij zelf in slaap (automatisch
slot), en een melding maakt hem weer wakker. Begeleide toegang verbergt de melding; je ziet dan meteen het dashboard.

De pagina op de tablet laat elke paar seconden weten dat hij in beeld is (async_teken). Slaapt de tablet, dan stopt dat
vanzelf. Een melding naar een tablet die al aan is, stelt het automatisch slot niet uit, dus die sturen we niet. Zo mag
een automatisering de actie kiosk_wekken gerust elke halve minuut doen, en blijft het toch ver onder de 500 meldingen
per dag die mogen. Zolang een automatisering zo blijft vragen, houdt de pagina het scherm
zelf aan (msh-wakker.js). Gaat het toch uit, dan wekken we het meteen weer.

Wanneer het scherm aan moet, en wanneer juist niet (alarm, nacht), verschilt per huis. Dat staat dus niet hier: daar zijn
de acties kiosk_wekken en kiosk_bericht voor, en de gebeurtenis mijnslimhuis_bericht (Johan 25-12).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_BERICHT

_LOGGER = logging.getLogger(__name__)

IN_BEELD = timedelta(seconds=25)                       # zo lang na het laatste teken is het scherm nog aan (teken elke 10 s)
OPNIEUW = [timedelta(minutes=m) for m in (1, 2, 5, 15)]  # wordt hij niet wakker, dan steeds minder vaak proberen
NIEUW_NA = timedelta(seconds=150)                    # zo lang niet gevraagd: er stond niets meer aan
AANHOUDEN = timedelta(seconds=75)                      # zo kort geleden nog gevraagd: het scherm moet aan blijven
METEEN_NA = 2                                          # seconden: even wachten tot de tablet echt slaapt, dan weer wekken
GELUID_NA = 8                                          # seconden na het stille wekken: nog geen teken, dan nog eens met geluid
GELUID_TOT = timedelta(minutes=1)                      # komt het scherm later pas aan, dan geen geluid meer
BERICHT_GELDIG = timedelta(minutes=10)
DOOR_ONS = timedelta(seconds=60)                       # gaat het scherm zo snel na een melding aan, dan kwam het daardoor
NA_START = 90                                          # seconden: zo lang mag de tablet na een herstart doen over verbinden
PROEF = "proef"                                        # soort van het proefbericht
TAG = f"{DOMAIN}_kiosk"
WEKKER = f"{DOMAIN}_kiosk_wekker"                      # hass.data
SCHERM_ID = "msh_kiosk_screen"                          # sensor: staat het scherm aan
SIGNAAL = f"{DOMAIN}_kiosk_bericht"                     # nieuw bericht, meteen naar de open pagina
SIGNAAL_SCHERM = f"{DOMAIN}_kiosk_scherm"               # scherm aan of uit, of andere keuzes


@dataclass
class Bericht:
    id: str
    soort: str
    titel: str
    tekst: str
    sinds: datetime
    geluid: bool

    def voor_pagina(self) -> dict[str, Any]:
        """Komt het scherm pas veel later aan, dan geen geluid meer."""
        return {"id": self.id, "kind": self.soort, "title": self.titel, "text": self.tekst,
                "sound": self.geluid and dt_util.utcnow() - self.sinds < GELUID_TOT}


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
        self.uitslag: dict[str, Any] | None = None     # hoe het laatste wekken ging, voor de beheerpagina
        self._luid: CALLBACK_TYPE | None = None        # straks nog eens wekken, met geluid
        self._met_geluid = False                       # is er bij dit wekken al een melding met geluid geweest
        self.klonk: str | None = None                  # wie het laatste geluid speelde: pagina of melding
        self.laatste_geluid: dict[str, Any] | None = None  # hoe het laatste geluid ging, voor de beheerpagina
        self.vast: str | None = None                   # waarmee de pagina het scherm nu aan houdt, zie msh-wakker.js
        self.geladen = 0                               # seconden sinds de pagina geladen is
        self.gestart = dt_util.utcnow()
        self.mag_geluid: str | None = None             # laat de tablet geluid toe: altijd, tik (tot herladen) of nee
        self.scherm: bool | None = None                # aan of uit, voor de sensor met geschiedenis (None: nog niet bekend)
        self.waardoor: dict[str, str] = {}             # waarom het scherm aanging
        self._reden: dict[str, str] = {}               # waarvoor we het laatst wekten
        self._meteen: CALLBACK_TYPE | None = None      # straks: ging uit, maar moet aan blijven
        self._aanhouden = False                        # dit wekken is daarvoor: liever geen piepje
        self._uit: CALLBACK_TYPE | None = None         # straks: te lang niets gehoord, dus uit
        self._los: CALLBACK_TYPE | None = None

    @callback
    def async_start(self) -> None:
        self._los = self.hass.bus.async_listen(EVENT_BERICHT, self._van_regel)
        self._uit = async_call_later(self.hass, NA_START, self._scherm_uit)
        async_dispatcher_send(self.hass, SIGNAAL_SCHERM)

    @callback
    def async_stop(self) -> None:
        for wat in ("_los", "_luid", "_uit", "_meteen"):
            if (los := getattr(self, wat)) is not None:
                los()
                setattr(self, wat, None)

    @callback
    def async_options(self, options: dict[str, Any]) -> None:
        """Nieuwe keuzes van de beheerpagina."""
        self.o = options
        async_dispatcher_send(self.hass, SIGNAAL_SCHERM)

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
            self.pogingen, self._aanhouden = 0, False
        if not self.aan_het_werk or self.in_beeld or self._meteen is not None:    # dat laatste: wekken staat al klaar
            return
        wacht = OPNIEUW[min(self.pogingen, len(OPNIEUW)) - 1] if self.pogingen else timedelta(0)
        if self.gewekt is None or nu - self.gewekt >= wacht:
            self._reden = {"waardoor": "automatisering"}
            self._wek()

    @callback
    def _wek(self, luid: bool = True) -> None:
        """Eerst stil. Helpt dat niet en mag er geluid bij (`luid`), dan een keer met het gewone piepje."""
        self.gewekt, self.uitslag, self._met_geluid = dt_util.utcnow(), None, False
        self.pogingen += 1
        self._stuur("Het scherm gaat aan.")
        if self._luid is not None:
            self._luid()
            self._luid = None
        if luid and self.pogingen == (2 if self._aanhouden else 1):    # niet bij elke nieuwe poging piepen
            self._luid = async_call_later(self.hass, GELUID_NA, self._wek_luid)

    @callback
    def _wek_luid(self, _nu: datetime) -> None:
        self._luid, self._met_geluid = None, True
        self._stuur("Het scherm gaat aan.", geluid=True)

    @callback
    def _stuur(self, tekst: str, titel: str | None = None, geluid: bool = False, tag: str = TAG) -> None:
        dienst = self.o["wake_tablet"].removeprefix("notify.")
        if not self.hass.services.has_service("notify", dienst):
            self.fout = f"notify.{dienst} bestaat niet"
            _LOGGER.debug("Kiosk wekken: %s", self.fout)
            return
        # time-sensitive gaat door Niet storen en Slaap heen, als dat op de tablet voor Home Assistant mag
        push = {"sound": "default" if geluid else "none", "interruption-level": "time-sensitive"}
        data = {"message": tekst, "data": {"tag": tag, "push": push}}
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
        self.bericht = Bericht(nu.isoformat(), soort, titel, tekst, nu, geluid)
        async_dispatcher_send(self.hass, SIGNAAL, self.bericht.voor_pagina())
        if not self.aan_het_werk:
            return
        if not self.in_beeld and wekken:
            # een geluid tijdens het wekken breekt af; dat van het bericht speelt de pagina zelf als het scherm aan is
            self.pogingen, self.klonk, self._aanhouden = 0, None, False
            self._reden = {"waardoor": "proefbericht"} if soort == PROEF else {"waardoor": "bericht", "bericht": titel}
            self._wek(luid=geluid)

    @callback
    def async_geluid(self, pagina: bool, reden: str = "") -> None:
        """De pagina heeft bij een bericht zelf geluid gespeeld, of mocht dat niet van de tablet. Dan een melding met geluid."""
        self.klonk = "pagina" if pagina else "melding"
        self.laatste_geluid = {"at": dt_util.utcnow().isoformat(), "page": pagina, "why": reden}
        if not pagina and self.aan_het_werk:
            b = self.bericht
            self._stuur(b.tekst or b.titel if b else "Er is een bericht.", b.titel if b else None, geluid=True, tag=f"{TAG}_geluid")

    # ---------- de tablet ----------

    @callback
    def _scherm_aan(self, nu: datetime) -> None:
        """Elk teken stelt het uitgaan uit. Ging het scherm net aan, dan onthouden waardoor."""
        if self._uit is not None:
            self._uit()
        self._uit = async_call_later(self.hass, IN_BEELD, self._scherm_uit)
        if self.scherm:
            return
        if self.pogingen and self.gewekt is not None and nu - self.gewekt < DOOR_ONS:
            self.waardoor = self._reden
        else:
            self.waardoor = {"waardoor": "herstart" if self.scherm is None else "hand"}
        self.scherm = True
        async_dispatcher_send(self.hass, SIGNAAL_SCHERM)

    @callback
    def _scherm_uit(self, _nu: datetime) -> None:
        self._uit, self.scherm, self.waardoor = None, False, {}
        async_dispatcher_send(self.hass, SIGNAAL_SCHERM)
        if self._meteen is None and self._moet_aan():
            self._meteen = async_call_later(self.hass, METEEN_NA, self._weer_aan)

    @callback
    def async_weg(self, vast: str | None = None, geladen: int = 0) -> None:
        """De pagina zegt zelf dat het scherm uitgaat. Dat scheelt wachten tot het volgende teken uitblijft."""
        if not self.scherm:
            return
        self.teken, self.vast, self.geladen = None, vast, geladen
        if self._uit is not None:
            self._uit()
        self._scherm_uit(dt_util.utcnow())

    def _moet_aan(self) -> bool:
        return self.aan_het_werk and self.gevraagd is not None and dt_util.utcnow() - self.gevraagd < AANHOUDEN

    def _houd_aan(self) -> bool | None:
        """Voor de pagina. Net gestart en nog niets gehoord van de automatisering: weten we niet, dan verandert de pagina niets."""
        if self.gevraagd is None and dt_util.utcnow() - self.gestart < AANHOUDEN * 2:
            return None
        return self._moet_aan()

    @callback
    def _weer_aan(self, _nu: datetime) -> None:
        """Het automatisch slot ging af terwijl een automatisering het scherm aan wil: meteen weer wekken."""
        self._meteen = None
        if self.in_beeld or not self._moet_aan():
            return
        self.pogingen, self._aanhouden, self._reden = 0, True, {
            "waardoor": "automatisering", "aanhouden": self.vast or "niet gevraagd", "geladen": self.geladen}
        self._wek(luid=False)

    @callback
    def async_teken(self, app: bool, geluid: str | None = None, vast: str | None = None, geladen: int = 0) -> dict[str, Any]:
        """De pagina is in beeld. Antwoord: welk bericht hoort op het scherm."""
        nu = dt_util.utcnow()
        if app:                                        # een browser elders als kiosk zegt niets over de tablet
            self._scherm_aan(nu)
            if self.pogingen and self.gewekt is not None:
                self.uitslag = {"seconds": round((nu - self.gewekt).total_seconds()), "sound": self._met_geluid}
            self.teken, self.pogingen, self.mag_geluid = nu, 0, geluid
            self.vast, self.geladen = vast, geladen
            if self._luid is not None:
                self._luid()
                self._luid = None
        b = self.bericht
        if b is not None and nu - b.sinds > BERICHT_GELDIG:
            b = self.bericht = None
        return {"note": None if b is None else b.voor_pagina(), "keep": self._houd_aan()}
