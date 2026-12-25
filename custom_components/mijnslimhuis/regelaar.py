"""Slimme regels uitvoeren: elke minuut kijken wat elk gekoppeld apparaat moet doen (regels.py) en, als dat verandert,
schakelen (koppelen.py).

- Er wordt alleen geschakeld als het besluit verandert. Zet iemand iets met de hand om, dan blijft dat zo tot de
  volgende wissel. Lukt schakelen niet, dan proberen we het elke minuut opnieuw.
- Meekijken: alles rekenen en in het logboek zetten, maar niets aanraken. Zo begint elk nieuw apparaat.
- Stopt Home Assistant, of gaat een regel uit, dan zetten we terug wat wij veranderd hadden.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HassJob, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import calc, koppelen, regels, vaatwasser
from .const import DOMAIN
from .hub import MshHub
from .koppelen import KoppelFout
from .prices import CHEAP, EXPENSIVE, PriceCoordinator
from .regels import AAN, BEHALVE_ROOD, KLAAR_NIET, NORMAAL, UIT, VERBRUIKERS, Beeld, Besluit, Blokje, Prijs, VoorIngreep

_LOGGER = logging.getLogger(__name__)

SUBENTRY = "slim_apparaat"
STORE_KEY = f"{DOMAIN}.regels"
LOG_LENGTE = 60
OPSTARTEN = timedelta(minutes=15)                      # zolang wachten we na een start op de prijzen
TEST_DUUR = timedelta(minutes=1)
WAKKER_NA = timedelta(seconds=10)                      # vaatwasser: zo lang na het aanzetten pas starten
WAKKER_OPNIEUW = timedelta(seconds=55)                 # nog steeds uit: elke minuut nog eens aanzetten, niet vaker
WAKKER_UITERLIJK = timedelta(minutes=2)                # langer wachten we niet tot hij zegt dat hij klaar is
KWIJT_NA, WEG_NA = timedelta(minutes=5), timedelta(minutes=15)  # vaatwasser: niet meer klaar, of niet bereikbaar
KWIJT_GEMELD = "gemeld"
NIEUWE_TIJD_NA = timedelta(minutes=1)
START_MIS, START_VERGEET = timedelta(minutes=5), timedelta(hours=2)  # vaatwasser: draait hij na het startsein nog niet?
ALSOF_DUUR = timedelta(minutes=15)
ALSOF_NIET = "niet"
ALSOF = (ALSOF_NIET, "groen", "rood", "gewoon", "verkoop_onder_nul", "inkoop_onder_nul")

# wat er in het logboek en bij de status staat
WOORDEN = {
    regels.AAN: "aan", regels.UIT: "uit", regels.HOGER: "iets hoger", regels.LAGER: "iets lager",
    regels.NORMAAL: "weer gewoon", regels.BEPERKT: "verkoopt even niet", regels.LADEN: "laadt uit het net",
}
ZOU = {
    regels.AAN: "Zou nu aan gaan", regels.UIT: "Zou nu uit gaan", regels.HOGER: "Zou nu iets hoger gaan",
    regels.LAGER: "Zou nu iets lager gaan", regels.NORMAAL: "Zou nu weer gewoon doen",
    regels.BEPERKT: "Zou nu even niet verkopen", regels.LADEN: "Zou nu laden uit het net",
}


def store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, STORE_KEY)


def gewoon(k: dict[str, Any]) -> str:
    """De stand waarin een apparaat staat als wij er niet zijn."""
    return AAN if k[koppelen.SOORT] in (*VERBRUIKERS, regels.SEINTJE) else NORMAAL


@dataclass
class Regel:
    """Eén gekoppeld apparaat. k = koppeling van de beheerder; de rest kan de klant zelf zetten of houden wij bij."""

    id: str
    titel: str
    k: dict[str, Any]
    aan: bool = True
    meekijken: bool = True
    uren: int = 3
    klaar_om: str = KLAAR_NIET
    gezet: str | None = None                           # laatst echt geschakelde stand
    geheugen: dict[str, Any] | None = None             # hoe het stond, om terug te zetten
    hand: dict[str, Any] | None = None                 # "nu toch aan" of een test: {stand, tot, test, voor}
    voor: dict[str, Any] | None = None                 # panelen: meting vlak voor het beperken
    bericht: str | None = None                         # laatste seintje
    zon_aan: bool = False
    al_uit: bool = False                               # stond al uit toen rood begon: dan zetten wij hem niet aan
    graden: dict[str, float] | None = None             # warm water: temperatuur bij groen, gewoon en rood
    warm: list[str] | None = None                      # begin en eind van de laatste keer warm water bij groen
    nieuwe_vaat: bool = False                          # vaatwasser: Remote Start is uit geweest sinds de vorige beurt
    startbericht: dict[str, Any] | None = None         # vaatwasser: {sinds, gelukt, tekst, mis}, tot het bericht weg is
    programma: str | None = None                       # vaatwasser: gekozen toen hij klaargezet werd
    kwijt: str | None = None                           # vaatwasser: sinds wanneer hij niet meer klaarstaat
    klaarbericht: str | None = None                    # vaatwasser: starttijd die we gemeld hebben ("" = nog onbekend)
    gemeld: str | None = None                          # bij meekijken: laatste stand in het logboek
    # alleen in het geheugen
    besluit: Besluit | None = None
    fout: str | None = None
    klok: datetime | None = None                       # sinds wanneer een wissel op zich laat wachten
    klok_voor: str | None = None
    gewekt: datetime | None = None                     # vaatwasser: toen zetten we hem weer aan
    direct: datetime | None = None                     # vaatwasser: Nu starten, maar hij stond nog uit
    opnieuw: bool = False                              # temperatuur gewijzigd: nog eens zetten
    lijn: tuple[Any, list[list[str]]] | None = None    # tijdlijn voor het dashboard, met waar hij bij hoort

    BEWAAR = ("aan", "meekijken", "uren", "klaar_om", "gezet", "geheugen", "hand", "voor", "bericht", "zon_aan", "al_uit",
              "graden", "warm", "nieuwe_vaat", "startbericht", "klaarbericht",
              "programma", "kwijt", "gemeld")

    @property
    def soort(self) -> str:
        return self.k[koppelen.SOORT]

    @property
    def eigen_graden(self) -> bool:
        """Drie losse temperaturen in plaats van iets hoger en lager. Aan een thermostaat draait de bewoner zelf;
        een doeltemperatuur voor warm water staat vast."""
        return self.soort == regels.WARMTE and koppelen.domein(self.k[koppelen.ENTITEIT]) != "climate"

    @property
    def nu(self) -> dict[str, Any]:
        """De koppeling met de temperaturen zoals ze nu ingevuld zijn."""
        return {**self.k, **(self.graden or {})}

    def laatst_warm(self) -> Blokje | None:
        return Blokje(*(datetime.fromisoformat(t) for t in self.warm)) if self.warm else None

    def doelen(self) -> dict[str, float] | None:
        return {s: self.graden[v] for s, v in koppelen.DOEL.items()} if self.graden else None

    @property
    def wanneer(self) -> str:
        return self.k.get(koppelen.WANNEER, BEHALVE_ROOD)

    @property
    def schoon(self) -> bool:
        """Staat er niets meer anders door ons?"""
        return self.gezet in (None, gewoon(self.k)) and not self.geheugen

    def naar_dict(self) -> dict[str, Any]:
        return {**{s: getattr(self, s) for s in self.BEWAAR}, "titel": self.titel, "koppeling": self.k}


class Regelaar:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, hub: MshHub, prices: PriceCoordinator | None) -> None:
        self.hass, self.entry, self.hub, self.prices = hass, entry, hub, prices
        self.aan = True                                # hoofdschakelaar
        self.alsof: dict[str, Any] | None = None       # {wat, sinds, tot}
        self.log: list[dict[str, Any]] = []
        self.regels: dict[str, Regel] = {}
        self._oud: list[Regel] = []                    # verwijderd of anders gekoppeld: eerst terugzetten
        self._store = store(hass)
        self._luisteraars: list[CALLBACK_TYPE] = []
        self._slot = asyncio.Lock()
        self._af: list[CALLBACK_TYPE] = []
        self._gestart: datetime | None = None
        self._nog_eens = False

    # ---- opstarten en stoppen ----
    async def async_start(self) -> None:
        opgeslagen = await self._store.async_load() or {}
        self.aan = bool(opgeslagen.get("aan", True))
        self.alsof = opgeslagen.get("alsof")
        self.log = list(opgeslagen.get("log", []))
        bekend = dict(opgeslagen.get("regels", {}))
        for sid, sub in self.entry.subentries.items():
            if sub.subentry_type != SUBENTRY:
                continue
            k = dict(sub.data)
            oud = bekend.pop(sid, None)
            r = Regel(sid, sub.title, k, uren=int(regels.UREN_STANDAARD.get(k[koppelen.SOORT], 3)),
                      klaar_om="07:00" if k[koppelen.SOORT] == regels.AUTO else KLAAR_NIET)
            r.graden = _graden_uit(k)
            if oud:
                self._lees(r, oud)
                if _zonder_telefoon(oud.get("koppeling") or {}) != _zonder_telefoon(k):
                    self._oud.append(self._lees(Regel(sid, oud["titel"], oud["koppeling"]), oud))
                    r.gezet, r.geheugen, r.voor, r.hand, r.zon_aan, r.al_uit = None, None, None, None, False, False
                    r.nieuwe_vaat, r.graden = False, _graden_uit(k)
            self.regels[sid] = r
        for sid, oud in bekend.items():
            self._oud.append(self._lees(Regel(sid, oud["titel"], oud["koppeling"]), oud))
        self._af.append(async_at_started(self.hass, self._ha_gestart))
        # vóór de stop-melding: dan zijn de andere integraties nog in de lucht en komt het terugzetten aan
        self._af.append(self.hass.async_add_shutdown_job(HassJob(self._ha_stopt, "mijnslimhuis regels terugzetten")))

    @staticmethod
    def _lees(r: Regel, d: dict[str, Any]) -> Regel:
        for s in Regel.BEWAAR:
            if s in d:
                setattr(r, s, d[s])
        return r

    async def _ha_gestart(self, _hass: HomeAssistant) -> None:
        self._gestart = dt_util.utcnow()
        self._af.append(async_track_time_change(self.hass, self._tik, second=3))
        # de vaatwasser meteen volgen: kort uit en weer aan drukken mogen we niet missen
        if hoort_bij := [e for r in self.regels.values() if r.soort == regels.VAATWASSER
                         for e in vaatwasser.entiteiten(self.hass, r.k[vaatwasser.TOESTEL]).values()]:
            self._af.append(async_track_state_change_event(self.hass, hoort_bij, self._vaatwasser_anders))
        if self.prices is not None:
            self._af.append(self.prices.async_add_listener(self.nu_kijken))
        self.nu_kijken()

    async def _ha_stopt(self) -> None:
        """Home Assistant gaat uit: laat niets hangen in een stand die wij gezet hebben."""
        async with self._slot:
            self._stop_klokken()
            await asyncio.gather(*(self._terug(r, helemaal=False) for r in self.regels.values()))
            await self._store.async_save(self._bewaar())

    def _stop_klokken(self) -> None:
        for af in self._af:
            af()
        self._af.clear()
        self._gestart = None

    async def async_stop(self) -> None:
        """Herladen of uitschakelen. Bij herladen blijft alles staan: een seconde later gaan we weer verder."""
        async with self._slot:
            if self.hass.is_stopping:
                return
            self._stop_klokken()
            if self.entry.disabled_by is not None:
                for r in self.regels.values():
                    await self._terug(r, helemaal=True)
            await self._store.async_save(self._bewaar())

    async def _terug(self, r: Regel, helemaal: bool) -> bool:
        """Terug naar gewoon. helemaal=False (Home Assistant stopt): een apparaat dat op groen wacht mag uit blijven.
        Geeft False als het niet lukte; dan proberen we het later nog eens."""
        if r.schoon:
            return True
        if not helemaal and r.gezet == UIT and r.wanneer == regels.ALLEEN_GROEN:
            return True
        geheugen = r.geheugen or {}
        try:
            if not r.al_uit:
                await koppelen.zet(self.hass, r.nu, gewoon(r.k), geheugen)
        except KoppelFout as err:
            if r.fout != str(err):
                _LOGGER.warning("%s kon niet worden teruggezet: %s", r.titel, err)
            r.fout, r.geheugen = str(err), geheugen or None
            return False
        r.gezet, r.geheugen, r.voor, r.fout, r.al_uit = None, geheugen or None, None, None, False
        return True

    # ---- bewaren en melden ----
    def _bewaar(self) -> dict[str, Any]:
        # oude koppelingen onder een eigen sleutel: na een herstart zetten we ook die nog terug
        oud = {f"{r.id.split('#')[0]}#{i}": r.naar_dict() for i, r in enumerate(self._oud)}
        return {"aan": self.aan, "alsof": self.alsof, "log": self.log,
                "regels": {**oud, **{r.id: r.naar_dict() for r in self.regels.values()}}}

    @callback
    def luister(self, functie: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._luisteraars.append(functie)
        return lambda: self._luisteraars.remove(functie)

    @callback
    def _meld(self) -> None:
        self._store.async_delay_save(self._bewaar, 2)
        for functie in list(self._luisteraars):
            functie()

    def _noteer(self, r: Regel, tekst: str, soort: str = "") -> None:
        self.log.append({"t": dt_util.utcnow().isoformat(), "naam": r.titel, "tekst": tekst,
                         "soort": soort or ("meekijken" if r.meekijken else "echt")})
        del self.log[:-LOG_LENGTE]

    # ---- bediening ----
    @callback
    def zet_optie(self, r: Regel, naam: str, waarde: Any) -> None:
        """Een instelling van de klant of beheerder, vanaf het dashboard."""
        setattr(r, naam, waarde)
        r.klok = None
        self.nu_kijken()

    @callback
    def zet_graden(self, r: Regel, welke: str, waarde: float) -> None:
        """Temperatuur bij groen, gewoon of rood. Geldt die stand nu, dan zetten we hem meteen om."""
        r.graden = {**(r.graden or {}), welke: waarde}
        if r.gezet is not None and koppelen.DOEL[r.gezet] == welke:
            r.opnieuw = True
        self.nu_kijken()

    @callback
    def zet_aan(self, aan: bool) -> None:
        self.aan = aan
        self.nu_kijken()

    @callback
    def zet_alsof(self, wat: str) -> None:
        nu = dt_util.utcnow()
        self.alsof = None if wat == ALSOF_NIET else {
            "wat": wat, "sinds": nu.isoformat(), "tot": (nu + ALSOF_DUUR).isoformat()}
        for r in self.regels.values():
            r.klok = None
        self.nu_kijken()

    @callback
    def nu_aan(self, r: Regel, aan: bool) -> None:
        """'Nu toch aan' van de klant: aan, ook bij rood, tot de tijd om is of hij het zelf uitzet."""
        if aan and r.gezet == AAN:
            r.gezet = None                             # iemand kan hem uitgezet hebben: nog eens echt aanzetten
        r.hand = {"stand": AAN, "tot": (dt_util.utcnow() + regels.NU_AAN[r.soort]).isoformat()} if aan else None
        self.nu_kijken()

    async def nu_starten(self, r: Regel) -> None:
        """Vaatwasser: niet wachten op groen. Gooit KoppelFout als het niet kan."""
        async with self._slot:
            nu = self._volg(r)
            if nu.aan is False and nu.remote_start and not nu.deur_open and not nu.bezig:
                r.direct = dt_util.utcnow()            # eerst aanzetten, de volgende ronde start hem
            else:
                await vaatwasser.start(self.hass, r.k[vaatwasser.TOESTEL], r.programma)
                r.nieuwe_vaat, r.fout, r.klaarbericht = False, None, None
                self._noteer(r, "Zelf gestart, niet gewacht op groen.", "echt")
        self.nu_kijken()

    @callback
    def _vaatwasser_anders(self, _event: Event) -> None:
        for r in self.regels.values():
            if r.soort == regels.VAATWASSER:
                self._volg(r)
        self.nu_kijken()

    async def test(self, r: Regel) -> None:
        """Koppeling testen: een minuut in de andere stand en dan weer terug, ook bij meekijken."""
        if r.soort == regels.VAATWASSER:               # niets starten, alleen laten zien wat we van hem weten
            self._noteer(r, f"Gezien: {vaatwasser_tekst(self._volg(r))}.", "test")
            self._meld()
            if naar := r.k.get(koppelen.BERICHT_NAAR):
                await koppelen.stuur(self.hass, naar, "Proefbericht van Mijn Slim Huis",
                                     f"Zo hoor je straks wanneer de {r.titel.lower()} start.")
            return
        if r.soort == regels.SEINTJE:
            await koppelen.stuur(self.hass, r.k[koppelen.BERICHT_NAAR], "Proefbericht van Mijn Slim Huis",
                                 "Zo ziet een seintje eruit als stroom goedkoop is.")
            self._noteer(r, "Proefbericht verstuurd.", "test")
            self._meld()
            return
        if r.hand and r.hand.get("test"):
            return
        stand = {regels.WARMTE: regels.HOGER, regels.ZON: regels.BEPERKT, regels.BATTERIJ: regels.LADEN}.get(r.soort)
        voor = r.gezet
        if stand is None:                              # verbruiker: het tegendeel van hoe hij nu staat
            st = self.hass.states.get(r.k.get(koppelen.ENTITEIT) or "")
            is_aan = r.gezet != UIT if st is None or koppelen.domein(st.entity_id) in koppelen.KNOP else (
                koppelen.zelfde(st.state, r.k.get(koppelen.WAARDE_IN)))
            stand, voor = (UIT, AAN) if is_aan else (AAN, UIT)
        r.hand = {"stand": stand, "tot": (dt_util.utcnow() + TEST_DUUR).isoformat(), "test": True, "voor": voor}
        await self._ronde()

    # ---- kijken ----
    @callback
    def nu_kijken(self) -> None:
        if self._gestart is not None:
            self.entry.async_create_task(self.hass, self._ronde(), "mijnslimhuis regels")

    async def _tik(self, _nu: datetime) -> None:
        await self._ronde()

    async def _ronde(self) -> None:
        if self._slot.locked():                        # er loopt al een ronde: daarna meteen nog een keer
            self._nog_eens = True
            return
        async with self._slot:
            while True:
                self._nog_eens = False
                await self._kijk()
                if not self._nog_eens:
                    break

    async def _kijk(self) -> None:
        nu = dt_util.utcnow()
        if self.alsof and nu >= datetime.fromisoformat(self.alsof["tot"]):
            self.alsof = None
        for oud in list(self._oud):
            weg = (e := oud.k.get(koppelen.ENTITEIT)) and self.hass.states.get(e) is None
            if await self._terug(oud, helemaal=True) or (weg and self._gestart and nu - self._gestart > OPSTARTEN):
                self._oud.remove(oud)
        for r in self.regels.values():
            try:
                await self._behandel(r, self.beeld(r.uren))
            except Exception:  # noqa: BLE001 - één kapotte regel mag de andere niet stilleggen
                _LOGGER.exception("Slimme regel %s", r.titel)
                r.fout = "Er ging iets mis, zie het logboek van Home Assistant."
        self._meld()

    def beeld(self, uren: int) -> Beeld:
        """Prijzen, blokken en metingen van dit moment, of zoals de beheerder ze nadoet ("doe alsof")."""
        nu, p = dt_util.utcnow(), self.prices
        prijzen: list[Prijs] = []
        blok: dict[str, list[Blokje]] = {CHEAP: [], EXPENSIVE: [], "tweede": [], "verwacht": []}
        if p is not None:
            for dag in sorted(p.data or {}):
                prijzen += [Prijs(s.start, s.end, p.buy(s), p.sell(s)) for s in p.day(dag)]
            for soort in (CHEAP, EXPENSIVE):
                for b in p.blocks(soort, uren, nu - timedelta(hours=48)):
                    if b.expected and soort == CHEAP:
                        blok["verwacht"].append(Blokje(b.start, b.end))
                    elif b.choice == 1 and not b.expected:
                        blok[soort].append(Blokje(b.start, b.end))
                    elif soort == CHEAP:
                        blok["tweede"].append(Blokje(b.start, b.end))
        b = Beeld(nu, dt_util.get_default_time_zone(), tuple(prijzen), tuple(blok[CHEAP]), tuple(blok[EXPENSIVE]),
                  tuple(blok["tweede"]), tuple(blok["verwacht"]), self.hub.net_power(), self.hub.battery_power(), self.hub.solar_power(),
                  self.hub.battery_soc())
        return self._doe_alsof(b) if self.alsof else b

    def _doe_alsof(self, b: Beeld) -> Beeld:
        wat, sinds, tot = self.alsof["wat"], *(datetime.fromisoformat(self.alsof[s]) for s in ("sinds", "tot"))
        dit = Blokje(sinds, tot)

        def zonder(blokken: tuple[Blokje, ...]) -> tuple[Blokje, ...]:
            """Wat er van echte blokken overblijft voor en na het doen alsof."""
            voor = (Blokje(x.begin, min(x.eind, sinds)) for x in blokken if x.begin < sinds)
            return (*voor, *(Blokje(max(x.begin, tot), x.eind) for x in blokken if x.eind > tot))

        inkoop = -0.05 if wat == "inkoop_onder_nul" else 0.25
        verkoop = {"inkoop_onder_nul": -0.25, "verkoop_onder_nul": -0.05}.get(wat, 0.10)
        prijzen: list[Prijs] = []
        for p in b.prijzen:
            if p.eind <= sinds or p.begin >= tot:
                prijzen.append(p)
                continue
            if p.begin < sinds:
                prijzen.append(replace(p, eind=sinds))
            if p.eind > tot:
                prijzen.append(replace(p, begin=tot))
        prijzen.append(Prijs(sinds, tot, inkoop, verkoop))
        return replace(b, prijzen=tuple(sorted(prijzen, key=lambda p: p.begin)),
                       groen=zonder(b.groen) + ((dit,) if wat == "groen" else ()),
                       rood=zonder(b.rood) + ((dit,) if wat == "rood" else ()))

    def _zon_over(self, r: Regel, b: Beeld) -> bool:
        """Is er lang genoeg achter elkaar zoveel zon over dat dit apparaat erop kan draaien? Stroom uit de batterij
        telt niet als zon, en wat de batterij wil laden gaat voor (dat zien we niet op de meter)."""
        watt = float(r.k.get(koppelen.VERMOGEN) or 0)
        if not watt or b.net is None or r.wanneer != regels.ALLEEN_GROEN:
            r.zon_aan = False
            return False
        over = -b.net - max(0.0, b.batterij or 0.0)
        if r.zon_aan and not r.meekijken and r.gezet == AAN:
            over += self._verbruik(r) if self._verbruik(r) is not None else watt
        klopt = over >= watt * regels.ZON_BLIJF if r.zon_aan else over >= watt
        if klopt == r.zon_aan:
            r.klok = None
            return r.zon_aan
        if r.klok is None:
            r.klok = b.nu
        if b.nu - r.klok >= (regels.ZON_UIT_NA if r.zon_aan else regels.ZON_AAN_NA):
            r.zon_aan, r.klok = klopt, None
            if klopt:                                  # dezelfde zon niet aan twee apparaten tegelijk geven
                for ander in self.regels.values():
                    if ander is not r and not ander.zon_aan:
                        ander.klok = None
        return r.zon_aan

    def _verbruik(self, r: Regel) -> float | None:
        """Gemeten vermogen van het apparaat zelf (W)."""
        return calc.power_sum([s], self.hub.get) if (s := r.k.get(koppelen.VERMOGEN_SENSOR)) else None

    def _besluit(self, r: Regel, b: Beeld) -> Besluit:
        als = self.hass.states.get(r.k.get(koppelen.ALLEEN_ALS) or "")
        if als is not None and als.state in ("off", "not_home"):
            stand = UIT if r.soort in VERBRUIKERS and r.wanneer == regels.ALLEEN_GROEN else gewoon(r.k)
            r.zon_aan = False
            return Besluit(stand, "alleen_als", "De auto is niet aangesloten." if r.soort == regels.AUTO
                           else f"Doet nu niet mee: {als.name} staat uit.")
        if r.soort in VERBRUIKERS:
            return regels.verbruiker(b, r.wanneer, r.uren, r.klaar_om, self._zon_over(r, b))
        if r.soort == regels.WARMTE:
            besluit = regels.warmte(b, r.doelen(), r.uren, self._laatst_warm(r, b))
            if warm := regels.warm_geweest(besluit, b.nu, None if self.alsof else r.laatst_warm()):
                r.warm = [warm.begin.isoformat(), warm.eind.isoformat()]
            return besluit
        if r.soort == regels.VAATWASSER:
            nu = self._volg(r)
            if r.direct and (nu.bezig or not nu.remote_start or b.nu - r.direct > START_MIS):
                r.direct = None
            if r.direct:
                return Besluit(AAN, "zelf", "Zelf gestart, niet gewacht op groen.")
            besluit = regels.vaatwasser(b, self._niet_klaar(r, nu), nu.bezig)
            if besluit.reden == "wacht" and nu.aan is False:
                besluit = replace(besluit, tekst=f"{besluit.tekst} Hij staat nu uit en gaat dan vanzelf weer aan.")
            return besluit
        if r.soort == regels.BATTERIJ:
            return regels.batterij(b)
        if r.soort == regels.SEINTJE:
            return regels.seintje(b)
        voor = None
        if r.voor and not r.meekijken:
            voor = VoorIngreep(datetime.fromisoformat(r.voor["sinds"]), r.voor["zon"], r.voor["laden"])
        return regels.zonnepanelen(b, r.k.get(koppelen.PANELEN_MANIER, regels.UITZETTEN), voor)

    def _laatst_warm(self, r: Regel, b: Beeld) -> Blokje | None:
        """Wanneer ging het water voor het laatst naar de groene temperatuur? Nieuw gekoppeld: het vorige groene blok,
        en is dat er niet, dan tellen we vanaf nu."""
        if not r.eigen_graden or self.alsof:               # doen alsof telt niet mee
            return None
        if r.warm is None:
            vorige = max((g for g in b.groen if g.eind <= b.nu), key=lambda g: g.begin, default=Blokje(b.nu, b.nu))
            r.warm = [vorige.begin.isoformat(), vorige.eind.isoformat()]
        return r.laatst_warm()

    async def _behandel(self, r: Regel, b: Beeld) -> None:
        vorige = r.besluit
        if not self.aan or not r.aan:
            await self._regel_uit(r)
            return
        if b.prijs() is None and self._gestart and b.nu - self._gestart < OPSTARTEN:
            r.besluit = vorige or Besluit(r.gezet or gewoon(r.k), "opstarten", "Net gestart, wacht op de prijzen.")
            return
        if r.eigen_graden and not r.graden and not self._neem_over(r):
            return
        test = await self._hand_voorbij(r, b)
        besluit = self._besluit(r, b)
        if r.hand:
            tot = datetime.fromisoformat(r.hand["tot"])
            besluit = Besluit(r.hand["stand"], "test" if test else "hand",
                              "Test: over een minuut weer terug." if test else f"Zelf aangezet, tot {b.tijd(tot)}.", tot)
        elif besluit.wacht and vorige and besluit.stand != vorige.stand and vorige.reden not in ("uit", "opstarten"):
            if r.klok is None or r.klok_voor != besluit.stand:
                r.klok, r.klok_voor = b.nu, besluit.stand
            if b.nu - r.klok < besluit.wacht:
                return                                 # nog even aankijken: oude besluit blijft staan
            r.klok = None
        elif r.soort == regels.ZON:
            r.klok = None
        r.besluit = besluit
        if r.soort == regels.SEINTJE:
            await self._seintje(r, b)
            return
        if r.soort == regels.VAATWASSER:
            await self._vaatwasser(r, besluit, b)
            return
        if r.meekijken and not test:
            if not await self._terug(r, helemaal=True):    # net op meekijken gezet: laat het apparaat gewoon achter
                return
            r.gezet, r.fout = None, None
            if besluit.stand != (r.gemeld or gewoon(r.k)):
                self._noteer(r, f"{ZOU[besluit.stand]}. {besluit.tekst}")
            r.gemeld = besluit.stand
            return
        r.gemeld = None
        await self._schakel(r, b, besluit, vorige)

    def _neem_over(self, r: Regel) -> bool:
        """Koppeling van voor proef4, met graden erbij en eraf: daar drie losse temperaturen van maken."""
        entiteit = r.k[koppelen.ENTITEIT]
        gewoon_ = (r.geheugen or {}).get(entiteit, {}).get("was", koppelen.waarde_nu(self.hass, entiteit))
        if gewoon_ is None:
            r.fout = f"{entiteit} heeft nu geen waarde"
            return False
        r.graden = {koppelen.DOEL_GROEN: float(gewoon_) + float(r.k[koppelen.GRADEN_HOGER]), koppelen.DOEL_GEWOON: float(gewoon_),
                    koppelen.DOEL_ROOD: float(gewoon_) - float(r.k[koppelen.GRADEN_LAGER])}
        laag, hoog = koppelen.grenzen(self.hass, r.k)
        r.graden = {w: round(min(max(g, laag), hoog), 1) for w, g in r.graden.items()}
        r.fout = None
        return True

    async def _hand_voorbij(self, r: Regel, b: Beeld) -> bool:
        """Handmatige stand of test afgelopen? Geeft True zolang er een test loopt."""
        if not r.hand:
            return False
        if b.nu < datetime.fromisoformat(r.hand["tot"]):
            return bool(r.hand.get("test"))
        hand, r.hand = r.hand, None
        if hand.get("test") and r.meekijken:           # terug naar hoe het voor de test stond en dan weer afblijven
            stand = hand["voor"] if hand["voor"] in (AAN, UIT) and r.soort in VERBRUIKERS else gewoon(r.k)
            geheugen = r.geheugen or {}
            try:
                await koppelen.na_test(self.hass, r.nu, stand, geheugen)
                self._noteer(r, "Test klaar, alles staat weer zoals het stond.", "test")
                r.gezet, r.fout, r.voor = None, None, None
            except KoppelFout as err:                  # volgende minuut nog eens proberen
                if r.fout != str(err):
                    self._noteer(r, f"Terugzetten na de test lukte niet: {err}. We proberen het opnieuw.", "fout")
                r.fout, r.hand = str(err), hand
            r.geheugen = geheugen or None
            return bool(r.hand)
        return False

    async def _schakel(self, r: Regel, b: Beeld, besluit: Besluit, vorige: Besluit | None) -> None:
        stand = besluit.stand
        if r.gezet == stand and not r.opnieuw and not (stand == NORMAAL and r.geheugen):
            return
        zelf = besluit.reden in ("hand", "test")
        if stand == gewoon(r.k) and not zelf and (r.al_uit or (
                r.gezet is None and not r.geheugen and r.wanneer == BEHALVE_ROOD and not r.eigen_graden)):
            r.gezet, r.fout, r.al_uit = stand, None, False   # wij hebben niets veranderd, dus er is niets te doen
            return
        if stand == UIT and r.wanneer == BEHALVE_ROOD and not zelf and r.fout is None:
            # stond hij al uit (vakantie, storing), dan zetten we hem na rood ook niet aan
            r.al_uit = koppelen.staat_uit(self.hass, r.nu)
        if stand == regels.BEPERKT and not r.voor:
            r.voor = {"sinds": b.nu.isoformat(), "zon": b.zon or 0.0, "laden": max(0.0, -(b.batterij or 0.0))}
        geheugen = r.geheugen if r.geheugen is not None else {}
        eerder = r.gezet
        try:
            klaar = await koppelen.zet(self.hass, r.nu, stand, geheugen)
        except KoppelFout as err:
            if r.fout != str(err):
                self._noteer(r, f"{WOORDEN[stand].capitalize()} lukte niet: {err}. We proberen het opnieuw.", "fout")
            r.fout, r.geheugen = str(err), geheugen or None
            return
        r.geheugen = geheugen or None
        if not klaar:                                  # thermostaat staat uit: niets aan de hand, later weer kijken
            r.fout = None
            return
        r.gezet, r.fout, r.opnieuw = stand, None, False
        if stand == AAN:
            r.al_uit = False
        if stand != regels.BEPERKT:
            r.voor = None
        if stand != eerder and not (eerder is None and stand == NORMAAL):
            self._noteer(r, f"{WOORDEN[stand].capitalize()}. {besluit.tekst}", "test" if besluit.reden == "test" else "")

    async def _regel_uit(self, r: Regel) -> None:
        r.hand, r.klok, r.zon_aan = None, None, False
        was_actief = not r.schoon
        if not await self._terug(r, helemaal=True):
            return
        if r.besluit is None or r.besluit.reden != "uit":
            if r.besluit is not None:
                self._noteer(r, "Slim regelen uitgezet." + (" Alles staat weer gewoon." if was_actief else ""))
            r.besluit = Besluit(gewoon(r.k), "uit", "Slim regelen staat uit.")
        r.gezet, r.fout = None, None

    def _volg(self, r: Regel) -> vaatwasser.Stand:
        """Bijhouden of er een nieuwe vaat klaarstaat. Remote Start gaat uit als de deur opengaat. Is hij sinds de vorige
        beurt niet uit geweest, dan zit daar waarschijnlijk nog de schone vaat in, of Remote Start staat op altijd aan."""
        nu = vaatwasser.stand(self.hass, r.k[vaatwasser.TOESTEL])
        if nu.bezig:
            r.nieuwe_vaat, r.klaarbericht, r.kwijt, r.gewekt = False, None, None, None
        elif nu.remote_start is False:
            if r.klaarbericht is not None and r.kwijt is None:
                r.kwijt = dt_util.utcnow().isoformat()
            r.nieuwe_vaat, r.klaarbericht, r.gewekt = True, None, None
        elif nu.remote_start is None:
            if r.klaarbericht is not None and r.kwijt is None:
                r.kwijt = dt_util.utcnow().isoformat()
        elif not nu.deur_open and nu.aan is not False and r.gewekt is None:
            r.programma = nu.programma or r.programma
        return nu

    @staticmethod
    def _niet_klaar(r: Regel, nu: vaatwasser.Stand) -> str | None:
        if nu.remote_start is None:
            return "onbekend"
        if not nu.remote_start:
            return "remote_uit"
        if nu.deur_open:
            return "deur_open"
        return None if r.nieuwe_vaat else "remote_opnieuw"

    async def _vaatwasser(self, r: Regel, besluit: Besluit, b: Beeld) -> None:
        """Eén keer starten. Uitzetten of terugzetten bestaat hier niet: een programma loopt altijd gewoon af."""
        await self._startbericht(r, besluit)
        await self._kwijtbericht(r, besluit)
        await self._klaarbericht(r, besluit, b)
        if besluit.stand != AAN or besluit.reden == "bezig":
            r.gemeld, r.fout = None, None
            return
        if r.meekijken:
            if r.gemeld != AAN:
                self._noteer(r, f"Zou nu starten. {besluit.tekst}")
            r.gemeld, r.fout = AAN, None
            return
        try:
            if await self._nog_wakker_worden(r):
                r.besluit = replace(besluit, tekst="Hij was uitgegaan. We zetten hem aan en starten hem daarna.")
                return
            await vaatwasser.start(self.hass, r.k[vaatwasser.TOESTEL], r.programma)
        except KoppelFout as err:
            if r.fout != str(err):
                self._noteer(r, f"Starten lukte niet: {err}. We proberen het opnieuw.", "fout")
            r.fout = str(err)
            if r.startbericht is None:
                r.startbericht = {"sinds": dt_util.utcnow().isoformat(), "gelukt": False, "tekst": str(err)}
            return
        r.startbericht = {"sinds": dt_util.utcnow().isoformat(), "gelukt": True, "tekst": besluit.tekst}
        r.nieuwe_vaat, r.fout, r.gemeld, r.klaarbericht, r.gewekt, r.direct = False, None, None, None, None, None
        self._noteer(r, f"Gestart. {besluit.tekst}")
        r.besluit = replace(besluit, tekst=f"Gestart. {besluit.tekst}")

    async def _nog_wakker_worden(self, r: Regel) -> bool:
        """Is hij vanzelf uitgegaan? Zet hem aan, wacht tien seconden, en langer als hij dan nog niet klaar is."""
        nu, stand = dt_util.utcnow(), vaatwasser.stand(self.hass, r.k[vaatwasser.TOESTEL])
        if stand.aan is False:
            if r.gewekt is None or nu - r.gewekt >= WAKKER_OPNIEUW:
                r.gewekt = nu
                if r.startbericht is None:             # lukt het niet, dan komt daar vanzelf bericht van
                    r.startbericht = {"sinds": nu.isoformat(), "gelukt": False, "tekst": "hij gaat niet aan"}
                await vaatwasser.zet_aan(self.hass, r.k[vaatwasser.TOESTEL])
                self.entry.async_on_unload(async_call_later(self.hass, WAKKER_NA, self._tik))
            return True
        if r.gewekt is None:
            return False
        duurt = nu - r.gewekt
        return duurt < WAKKER_NA or (stand.toestand not in (None, "ready") and duurt < WAKKER_UITERLIJK)

    async def _startbericht(self, r: Regel, besluit: Besluit) -> None:
        """Bericht op de telefoon zodra hij echt draait, of als dat na een paar minuten nog niet zo is."""
        if (s := r.startbericht) is None:
            return
        duurt = dt_util.utcnow() - datetime.fromisoformat(s["sinds"])
        if besluit.reden == "bezig":
            r.startbericht = None
            if s["gelukt"]:                            # anders heeft iemand hem zelf gestart
                await self._stuur(r, f"{r.titel} is begonnen", s["tekst"])
        elif besluit.reden == "wacht" or duurt > START_VERGEET:
            r.startbericht = None
        elif duurt >= START_MIS and not s.get("mis"):
            r.startbericht = {**s, "mis": True}
            await self._stuur(r, f"{r.titel} is niet begonnen", "Hij kreeg het startsein, maar draait nog niet." if s["gelukt"]
                              else f"Starten lukt niet: {s['tekst']}. We blijven het proberen zolang het groene blok duurt.")

    async def _klaarbericht(self, r: Regel, besluit: Besluit, b: Beeld) -> None:
        """Eén bericht zodra hij klaarstaat, met de starttijd. Daarna alleen nog als er een andere vaste starttijd komt."""
        if besluit.reden not in ("wacht", "geen_prijs") or r.meekijken:
            r.klok = None
            return
        start = besluit.tot.isoformat() if besluit.tot else ""
        if start == r.klaarbericht:
            r.klok = None
            return
        if nieuw := r.klaarbericht is not None:
            if self.alsof or not any(g.begin == besluit.tot for g in b.groen):
                return
            if r.klok is None:                         # niet bij elke tik op het aantal uren een bericht
                r.klok = b.nu
            if b.nu - r.klok < NIEUWE_TIJD_NA:
                return
        r.klok, r.klaarbericht = None, start
        await self._stuur(r, f"{r.titel}: nieuwe starttijd" if nieuw else f"{r.titel} staat klaar",
                          besluit.tekst.removeprefix("Klaargezet. "))

    async def _kwijtbericht(self, r: Regel, besluit: Besluit) -> None:
        """Stond klaar en nu niet meer: niet stil laten verlopen. Eerst even wachten, want na het bijvullen drukt iemand
        vaak meteen weer op Remote Start."""
        if besluit.reden not in ("remote_uit", "deur_open", "remote_opnieuw", "onbekend"):
            if r.kwijt == KWIJT_GEMELD:                # weer klaar: dat laten we ook weten
                r.klaarbericht = None
            r.kwijt = None
        if r.kwijt is None or r.kwijt == KWIJT_GEMELD or r.meekijken:
            return
        weg = besluit.reden == "onbekend"
        if dt_util.utcnow() - datetime.fromisoformat(r.kwijt) >= (WEG_NA if weg else KWIJT_NA):
            r.kwijt = KWIJT_GEMELD
            self._noteer(r, "Niet meer bereikbaar." if weg else "Staat niet meer klaar.")
            await self._stuur(r, f"{r.titel} is niet bereikbaar" if weg else f"{r.titel} staat niet meer klaar",
                              "Zo kan hij straks niet vanzelf starten." if weg else f"Hij start nu niet vanzelf. {besluit.tekst}")

    async def _stuur(self, r: Regel, titel: str, tekst: str) -> None:
        if not (naar := r.k.get(koppelen.BERICHT_NAAR)):
            return
        try:
            await koppelen.stuur(self.hass, naar, titel, tekst)
        except KoppelFout as err:
            self._noteer(r, f"Bericht sturen lukte niet: {err}", "fout")
            return
        self._noteer(r, f"Bericht gestuurd: {titel}.")

    async def _seintje(self, r: Regel, b: Beeld) -> None:
        if (m := regels.bericht(b)) is None or m.sleutel == r.bericht:
            return
        if r.meekijken:
            r.bericht = m.sleutel
            self._noteer(r, f"Zou dit bericht sturen: {m.titel}. {m.tekst}")
            return
        try:
            await koppelen.stuur(self.hass, r.k[koppelen.BERICHT_NAAR], m.titel, m.tekst)
        except KoppelFout as err:
            if r.fout != str(err):
                self._noteer(r, f"Bericht sturen lukte niet: {err}", "fout")
            r.fout = str(err)
            return
        r.bericht, r.fout = m.sleutel, None
        self._noteer(r, f"Bericht gestuurd: {m.titel}. {m.tekst}")

    # ---- voor het dashboard ----
    def toestand(self, r: Regel) -> dict[str, Any]:
        b = self.beeld(r.uren)
        d = r.besluit
        return {
            "soort": r.soort, "tekst": d.tekst if d else "", "reden": d.reden if d else None,
            "tot": d.tot.isoformat() if d and d.tot else None, "fout": r.fout,
            "anders_gezet": bool(r.aan and self.aan and not r.meekijken and r.gezet and koppelen.anders_gezet(self.hass, r.nu, r.gezet)),
            "vermogen": self._verbruik(r), "koppeling": omschrijf(self.hass, r.k),
            "verloop": self._tijdlijn(r, b),
            "doel": koppelen.doel(self.hass, r.nu, d.stand) if r.graden and d and d.stand in koppelen.DOEL else None,
        }

    @staticmethod
    def _tijdlijn(r: Regel, b: Beeld) -> list[list[str]]:
        """Wat er de komende uren gebeurt. Alleen opnieuw rekenen bij een nieuw kwartier, prijzen, blokken of keuze."""
        sleutel = (int(b.nu.timestamp()) // 900, b.prijzen, b.groen, b.rood, b.tweede, b.verwacht, r.uren, r.klaar_om, tuple(r.warm or ()))
        if r.lijn is None or r.lijn[0] != sleutel:
            r.lijn = (sleutel, [[v.isoformat(), t.isoformat(), stand, reden] for v, t, stand, reden in
                                regels.verloop(b, r.soort, r.wanneer, r.uren, r.klaar_om, r.doelen(), r.laatst_warm())])
        return r.lijn[1]

    def nu_signaal(self) -> str:
        """Kort: wat voor moment is het? Met blokken van 3 uur, zoals op Start."""
        b = self.beeld(3)
        p = b.prijs()
        if p is None:
            return "geen_prijs"
        if p.inkoop < 0:
            return "inkoop_onder_nul"
        if p.verkoop < 0:
            return "verkoop_onder_nul"
        return "rood" if any(x.loopt(b.nu) for x in b.rood) else "groen" if any(x.loopt(b.nu) for x in b.groen) else "gewoon"

    def diagnose(self) -> dict[str, Any]:
        return {"aan": self.aan, "alsof": self.alsof, "log": self.log[-20:],
                "regels": [{**r.naar_dict(), "besluit": {k: str(v) for k, v in asdict(r.besluit).items()} if r.besluit else None,
                            "fout": r.fout} for r in self.regels.values()]}


def _zonder_telefoon(k: dict[str, Any]) -> dict[str, Any]:
    """Een andere telefoon kiezen verandert niets aan het apparaat zelf."""
    return {s: w for s, w in k.items() if s != koppelen.BERICHT_NAAR}


def _graden_uit(k: dict[str, Any]) -> dict[str, float] | None:
    return {v: float(k[v]) for v in koppelen.DOEL.values()} if koppelen.DOEL_GEWOON in k else None


def vaatwasser_tekst(nu: vaatwasser.Stand) -> str:
    """Wat we van de vaatwasser weten, voor het logboek."""
    if nu.remote_start is None:
        return "niet bereikbaar"
    return ", ".join((f"Remote Start {'aan' if nu.remote_start else 'uit'}", f"deur {'open' if nu.deur_open else 'dicht'}",
                      *(() if nu.aan is None else ("aan",) if nu.aan else ("uitgegaan",)),
                      f"programma {(nu.programma or 'niet gekozen').removeprefix('dishcare_dishwasher_program_')}",
                      "bezig" if nu.bezig else "niet bezig"))


def omschrijf(hass: HomeAssistant, k: dict[str, Any]) -> str:
    """De koppeling in gewone woorden, voor de beheerder."""
    def naam(eid: str | None) -> str:
        st = hass.states.get(eid or "")
        return f"{st.name} ({eid})" if st else str(eid)

    def waarde(w: Any) -> str:
        if isinstance(w, float):
            return f"{w:g}".replace(".", ",").replace("-", "−")
        return {"on": "aan", "off": "uit"}.get(str(w), str(w))

    s = koppelen
    if vaatwasser.TOESTEL in k:
        d = dr.async_get(hass).async_get(k[vaatwasser.TOESTEL])
        if d is None:
            return "Home Connect-apparaat bestaat niet (meer)"
        naar = ", ".join(k.get(s.BERICHT_NAAR) or [])
        return f"{d.name_by_user or d.name} (Home Connect)" + (f", bericht naar {naar}" if naar else "")
    if s.BERICHT_NAAR in k:
        return "Bericht naar " + ", ".join(k[s.BERICHT_NAAR])
    if s.ACTIES_IN in k:
        return "Eigen acties"
    if k[s.SOORT] == regels.WARMTE and s.domein(k[s.ENTITEIT]) != "climate":
        grens = [f"{w} {waarde(float(k[g]))}" for w, g in (("laagste", s.LAAGSTE), ("hoogste", s.HOOGSTE)) if k.get(g) is not None]
        return naam(k[s.ENTITEIT]) + (": " + ", ".join(grens) if grens else "")
    if s.GRADEN_HOGER in k:
        hoger, lager = (f"{float(k[g]):g}".replace(".", ",") for g in (s.GRADEN_HOGER, s.GRADEN_LAGER))
        return f"{naam(k[s.ENTITEIT])}: +{hoger} bij groen, −{lager} bij rood"
    if s.TERUG_KNOP in k:
        return f"{naam(k[s.ENTITEIT])}, terug met {naam(k[s.TERUG_KNOP])}"
    tekst = f"{naam(k[s.ENTITEIT])}: {waarde(k[s.WAARDE_IN])}"
    if k[s.SOORT] in VERBRUIKERS:
        tekst += f" of {waarde(k.get(s.WAARDE_UIT))}"
    else:
        tekst += " bij ingrijpen, daarna terug zoals het stond"
    if k.get(s.EXTRA):
        tekst += f"; eerst {naam(k[s.EXTRA])} op {waarde(k[s.EXTRA_WAARDE])}"
    return tekst


async def async_alles_terug(hass: HomeAssistant) -> None:
    """Integratie verwijderd: wat wij nog anders hadden staan terugzetten en ons geheugen wissen."""
    bewaard = store(hass)
    for sid, d in ((await bewaard.async_load()) or {}).get("regels", {}).items():
        r = Regelaar._lees(Regel(sid, d["titel"], d["koppeling"]), d)
        if r.schoon or r.al_uit:
            continue
        try:
            await koppelen.zet(hass, r.nu, gewoon(r.k), r.geheugen or {})
        except KoppelFout as err:
            _LOGGER.warning("%s kon niet worden teruggezet: %s", r.titel, err)
    await bewaard.async_remove()
