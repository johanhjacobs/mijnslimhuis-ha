"""Mijn Slim Huis regelt de thuisbatterijen zelf: nul op de meter, tegenfase en het laadplan. Standaard uit.

Zolang het uit staat, kijken we alleen. "Overnemen" zet eerst de automatiseringen uit die dezelfde batterijen aansturen en
onthoudt welke dat waren; "Teruggeven" zet de batterijen stil en precies die automatiseringen weer aan.

Veilig bij storing:
- de meter meldt niets meer: alle batterijen op nul, en vanzelf verder als hij er weer is
- een batterij is weg: de andere gaat door, en wat de weggevallen batterij doet zien we vanzelf op de meter
- iets anders stuurt dezelfde batterij: we stoppen en zeggen het, want twee regelaars werken elkaar tegen
- Home Assistant stopt of de integratie herlaadt: alle batterijen op nul. Valt de stroom van Home Assistant weg, dan kan dat
  niet; een Zendure houdt dan haar laatste opdracht en stopt zelf op haar onder- of bovengrens.
- een Marstek regelt weer zelf zodra wij loslaten of stoppen. Valt Home Assistant weg, dan merkt het kastje
  aan de batterij dat na 30 seconden zelf
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Iterable
from dataclasses import asdict
from datetime import timedelta
import json
import logging
from time import monotonic
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import calc, nulregeling
from .const import CONF_PHASE_FUSE, DEFAULT_PHASE_FUSE, DOMAIN
from .hub import MshHub
from .laadplan import Accu
from .marstek import Marstek, herken
from .nulregeling import Fasen, Meting, NulRegeling, Toestel
from .p1 import discover_phases
from .zendure import RUST, Rapport, Zendure, ZendureFout, opdracht, snelheid

_LOGGER = logging.getLogger(__name__)

SUBENTRY = "thuisbatterij"
NAAM, ADRES, SN, INHOUD, LADEN, ONTLADEN, ONDER, BOVEN = (
    "naam", "adres", "sn", "inhoud", "laden", "ontladen", "onder", "boven")
MERK, MARSTEK = "merk", "marstek"                      # zonder merk is het een Zendure

ELKE = timedelta(seconds=4)
RUSTIG = 8                                             # staat het uit, dan maar elke zoveelste keer lezen
METER_OUD = 60                                         # s; zo oud mag de laatste melding van de meter zijn
WEG_NA = 3                                             # zoveel keer achter elkaar niet bereikbaar
KLEINE_STAP = 10                                       # W; kleinere verschillen niet sturen
ANDERS_NA = 10                                         # s; zo lang na onze opdracht moet de batterij hem overgenomen hebben
ANDERS_KEER, ANDERS_IN = 5, 120                        # zo vaak in zoveel seconden iets anders dan wij vroegen
GRENZEN_ELKE = 600                                     # s; wijken de grenzen af, dan hooguit zo vaak opnieuw zetten

MEET_WATT, MEET_MIN = 1500, 300                        # W; de stap waarmee we de snelheid meten, en wat te klein is
MEET_LANG = 60                                         # s; zo lang mag een batterij erover doen
MEET_FASE = 10                                         # s; zo lang blijven laden om te zien op welke fase hij zit
MEET_RUIMTE = 3                                        # %; dichter bij leeg of vol niet meten

UIT, REGELT, START, METER_WEG, ACCU_WEG, ANDERS, METEN = "uit", "regelt", "start", "meter_weg", "accu_weg", "anders", "meten"
STANDEN = [UIT, REGELT, START, METER_WEG, ACCU_WEG, ANDERS, METEN]


def accus(entry: ConfigEntry) -> dict[str, dict[str, Any]]:
    return {i: {**s.data, NAAM: s.title} for i, s in entry.subentries.items() if s.subentry_type == SUBENTRY}


def _acties(config: Any) -> list[dict[str, Any]]:
    """Alle losse acties, ook die in een keuze of een als-dan zitten."""
    uit: list[dict[str, Any]] = []
    if isinstance(config, list):
        for x in config:
            uit += _acties(x)
    elif isinstance(config, dict):
        if "action" in config or "service" in config:
            uit.append(config)
        for x in config.values():
            if isinstance(x, (list, dict)):
                uit += _acties(x)
    return uit


def _stuurt(actie: dict[str, Any]) -> bool:
    """Geeft deze actie een Zendure een opdracht, of zet hij een hulpknop daarvan om?"""
    dienst = str(actie.get("action") or actie.get("service") or "")
    if dienst.startswith("automation."):
        return False
    doel = json.dumps([actie.get("target"), actie.get("entity_id"), (actie.get("data") or {}).get("entity_id")
                       if isinstance(actie.get("data"), dict) else None], default=str)
    return "zendure" in dienst.lower() or "zendure" in doel.lower()


def _wijst_aan(config: Any, wie: set[str]) -> bool:
    """Stuurt een actie hierin iets aan wat bij een van deze ids hoort? Alleen lezen, in een voorwaarde of bericht, telt niet."""
    if isinstance(config, list):
        return any(_wijst_aan(x, wie) for x in config)
    if not isinstance(config, dict):
        return False
    if not {"condition", "trigger", "platform"} & config.keys() and {"action", "service", "device_id"} & config.keys():
        if "marstek" in str(config.get("action") or config.get("service") or "").lower():
            return True
        doel = [config.get("target"), config.get("entity_id"), config.get("device_id")]
        if isinstance(config.get("data"), dict):
            doel.append(config["data"].get("entity_id"))
        if any(f'"{w}"' in json.dumps(doel, default=str) for w in wie):
            return True
    return any(_wijst_aan(x, wie) for x in config.values() if isinstance(x, (list, dict)))


def automatiseringen(hass: HomeAssistant, marsteks: Iterable[str] = (), zendure: bool = True) -> list[dict[str, str]]:
    """Automatiseringen die aan staan en een gekoppelde batterij aansturen, en die alleen zulke automatiseringen aan- of uitzetten."""
    component = hass.data.get("automation")
    alle = {e.entity_id: _acties((e.raw_config or {}).get("actions") or (e.raw_config or {}).get("action") or [])
            for e in (component.entities if component else ()) if getattr(e, "raw_config", None)}
    mee = {i for i, acties in alle.items() if zendure and any(_stuurt(a) for a in acties)}
    if wie := {x for sn in marsteks for x in herken(hass, sn)}:
        mee |= {e.entity_id for e in component.entities if e.entity_id in alle
                and _wijst_aan(e.raw_config.get("actions") or e.raw_config.get("action") or [], wie)} if component else set()
    for i, acties in alle.items():
        doelen: set[str] = set()
        for a in acties:
            wie = (a.get("target") or {}).get("entity_id") if isinstance(a.get("target"), dict) else a.get("entity_id")
            doelen |= {wie} if isinstance(wie, str) else set(wie or ["?"])
        if acties and doelen and doelen <= mee:
            mee.add(i)
    return [{"id": i, "naam": st.name} for i in sorted(mee) if (st := hass.states.get(i)) and st.state == "on"]


class _Batterij:
    def __init__(self, hass: HomeAssistant, sid: str, k: dict[str, Any]) -> None:
        self.id, self.k = sid, k
        self._verbind(hass)
        self.toestel = Toestel(sid, k[INHOUD], int(k[LADEN]), int(k[ONTLADEN]), k[ONDER], k[BOVEN])
        self.rapport: Rapport | None = None
        self.mis = 0
        self.gezet: int | None = None                  # onze laatste opdracht, None als we niets gestuurd hebben
        self.gezet_om = float("-inf")
        self.grenzen_om = float("-inf")
        self.anders: deque[float] = deque(maxlen=ANDERS_KEER)

    def _verbind(self, hass: HomeAssistant) -> None:
        self.api: Any = Zendure(async_get_clientsession(hass), self.k[ADRES])

    @property
    def weg(self) -> bool:
        return self.rapport is None or self.mis >= WEG_NA

    async def lees(self) -> bool:
        try:
            r = await self.api.rapport()
            if r.sn != self.k[SN]:
                raise ZendureFout("Op dit adres zit nu een andere batterij")
        except ZendureFout as err:
            self.mis += 1
            if self.mis == WEG_NA:
                _LOGGER.warning("%s: %s", self.k[NAAM], err)
            return False
        self.rapport, self.mis = r, 0
        return True

    async def zet(self, watt: int) -> None:
        await self.api.schrijf(self.k[SN], opdracht(watt))
        self.gezet, self.gezet_om = watt, monotonic()

    async def rust(self) -> bool:
        """Stil zetten, ook na stroomuitval. Lukt het niet, nog twee keer proberen."""
        for _ in range(3):
            try:
                await self.api.schrijf(self.k[SN], RUST)
            except ZendureFout:
                continue
            self.gezet, self.gezet_om = 0, monotonic()
            return True
        _LOGGER.warning("%s kon niet op nul gezet worden", self.k[NAAM])
        return False

    async def los(self) -> bool:
        """Wij regelen niet meer. Een Zendure blijft dan stil staan."""
        return await self.rust()

    def ander_stuurt(self, nu: float) -> bool:
        """Staat er steeds iets anders ingesteld dan wij vroegen? Een enkele keer is een herstart van de batterij."""
        r = self.rapport
        if r is None or self.gezet is None or nu - self.gezet_om < ANDERS_NA:
            return False
        bijna = r.soc <= self.k[ONDER] + 1 or r.soc >= self.k[BOVEN] - 1       # dan mag de batterij zelf stoppen
        if abs(r.zet - self.gezet) > KLEINE_STAP and not (bijna and r.zet == 0):
            self.anders.append(nu)
            self.gezet = None                          # de volgende ronde opnieuw sturen
        return len(self.anders) == ANDERS_KEER and nu - self.anders[0] <= ANDERS_IN

    async def grenzen(self, nu: float) -> None:
        r, k = self.rapport, self.k
        if r is None or nu - self.grenzen_om < GRENZEN_ELKE:
            return
        wil = {"minSoc": round(k[ONDER] * 10), "socSet": round(k[BOVEN] * 10), "chargeMaxLimit": int(k[LADEN]),
               "inverseMaxPower": int(k[ONTLADEN])}
        heeft = {"minSoc": round(r.onder * 10), "socSet": round(r.boven * 10), "chargeMaxLimit": r.max_laden,
                 "inverseMaxPower": r.max_ontladen}
        if anders := {s: w for s, w in wil.items() if heeft[s] != w}:
            self.grenzen_om = nu
            await self.api.schrijf(k[SN], {"smartMode": 1, **anders})


class _Marstek(_Batterij):
    """Een Marstek kan ook zelf regelen. Laten we hem los, dan doet hij dat weer."""

    def _verbind(self, hass: HomeAssistant) -> None:
        self.api = Marstek(hass, self.k[SN])

    async def zet(self, watt: int) -> None:
        await self.api.vermogen(watt)
        self.gezet, self.gezet_om = watt, monotonic()

    async def rust(self) -> bool:
        for _ in range(3):
            try:
                await self.zet(0)
            except ZendureFout:
                continue
            return True
        _LOGGER.warning("%s kon niet op nul gezet worden", self.k[NAAM])
        return False

    async def los(self) -> bool:
        self.gezet = None
        try:
            await self.api.teruggeven()
        except ZendureFout as err:
            _LOGGER.warning("%s: %s. Het kastje geeft de batterij binnen een halve minuut zelf terug.", self.k[NAAM], err)
            return False
        return True

    async def grenzen(self, nu: float) -> None:
        """De grenzen in de batterij blijven zoals ze zijn, want die gelden ook als hij weer zelf regelt."""


class AccuSturing:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, hub: MshHub) -> None:
        self.hass, self.entry, self.hub = hass, entry, hub
        self.batterijen = [(_Marstek if k.get(MERK) == MARSTEK else _Batterij)(hass, i, k) for i, k in accus(entry).items()]
        self.regeling = NulRegeling([b.toestel for b in self.batterijen])
        self.advies: Any = None                        # LaadAdviseur, als er prijzen zijn
        self.stand = UIT
        self.mag = nulregeling.NOM
        self.duur = False                              # stroom is nu duur: pieken volgen
        self.snelheden: dict[str, dict[str, Any]] = {}    # per batterij: laden en ontladen, gemeten
        self.fases: dict[str, str] = {}                # per batterij: L1, L2 of L3, gevonden bij het meten
        self.per_fase = False                          # de grens bij laden uit het net geldt nu per fase
        self._breek_af = False                         # een lopende meting stoppen
        self.aan = False
        self.uitgezet: list[str] = []                  # automatiseringen die wij uitzetten
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.batterij")
        self._slot = asyncio.Lock()
        self._af: list[CALLBACK_TYPE] = []
        self._afsluiten: CALLBACK_TYPE = lambda: None
        self._luisteraars: list[CALLBACK_TYPE] = []
        self._tel = 0
        self._klaar = False                            # al een keer gestart sinds overnemen of herladen

    # ---- opstarten en stoppen ----
    async def async_start(self) -> None:
        d = await self._store.async_load() or {}
        self.aan, self.uitgezet = bool(d.get("aan")), list(d.get("uitgezet", []))
        self.snelheden, self.fases = dict(d.get("snelheden", {})), dict(d.get("fases", {}))
        self.stand = START if self.aan else d.get("stand", UIT)
        self._af.append(async_at_started(self.hass, self._begin))
        self._afsluiten = self.hass.async_add_shutdown_job(HassJob(self._stil, "mijnslimhuis batterijen stil"))

    @callback
    def _begin(self, _hass: HomeAssistant) -> None:
        self._af.append(async_track_time_interval(self.hass, self._tik, ELKE))
        self.entry.async_create_background_task(self.hass, self._tik(), "mijnslimhuis_batterij")

    async def async_stop(self) -> None:
        self._afsluiten()
        await self._stil()

    async def _stil(self) -> None:
        while self._af:
            self._af.pop()()
        self._breek_af = True
        async with self._slot:
            if self.aan:
                self.regeling.stil()
                await asyncio.gather(*(b.los() for b in self.batterijen))

    async def _bewaar(self) -> None:
        await self._store.async_save({"aan": self.aan, "uitgezet": self.uitgezet, "stand": self.stand if self.stand == ANDERS else UIT,
                                      "snelheden": self.snelheden, "fases": self.fases})

    def luister(self, functie: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._luisteraars.append(functie)
        return lambda: self._luisteraars.remove(functie)

    def _meld(self) -> None:
        for functie in list(self._luisteraars):
            functie()

    # ---- overnemen en teruggeven ----
    def automatiseringen(self) -> list[dict[str, str]]:
        marsteks = [b.k[SN] for b in self.batterijen if isinstance(b, _Marstek)]
        return automatiseringen(self.hass, marsteks, len(marsteks) < len(self.batterijen))

    async def overnemen(self) -> None:
        if self.aan:
            return
        async with self._slot:
            await asyncio.gather(*(b.lees() for b in self.batterijen))
            if weg := [b.k[NAAM] for b in self.batterijen if b.mis]:
                raise ZendureFout(f"Niet bereikbaar: {', '.join(weg)}. Er is niets veranderd.")
            if self._net()[0] is None:
                raise ZendureFout("De slimme meter meldt nu niets. Er is niets veranderd.")
            erbij = [a["id"] for a in self.automatiseringen()]
            self.uitgezet = list(dict.fromkeys([*self.uitgezet, *erbij]))
            await self._bewaar()                       # eerst onthouden, dan pas uitzetten
            if erbij:
                await self.hass.services.async_call("automation", "turn_off", {"entity_id": erbij, "stop_actions": True}, blocking=True)
            for b in self.batterijen:
                b.anders.clear()
            if not all(await asyncio.gather(*(b.rust() for b in self.batterijen))):
                await asyncio.gather(*(b.los() for b in self.batterijen if isinstance(b, _Marstek)))
                await self._weer_aan()
                raise ZendureFout("Een batterij neemt geen opdracht aan. Alles staat weer zoals het was.")
            self.regeling.stil()
            self.aan, self.stand, self._klaar = True, START, True
            await self._bewaar()
        self._meld()

    async def teruggeven(self) -> None:
        self._breek_af = True
        async with self._slot:
            was, self.aan, self.stand = self.aan, False, UIT
            self.regeling.stil()
            if was:
                await asyncio.gather(*(b.los() for b in self.batterijen))
            for b in self.batterijen:
                b.gezet = None
            await self._weer_aan()
            await self._bewaar()
        self._meld()

    async def _weer_aan(self) -> None:
        if er_nog := [i for i in self.uitgezet if self.hass.states.get(i)]:
            await self.hass.services.async_call("automation", "turn_on", {"entity_id": er_nog}, blocking=True)
        self.uitgezet = []

    # ---- hoe snel volgt een batterij? ----
    async def snelheid(self) -> None:
        """Per batterij even laden uit het net en even het huis voorzien, en kijken hoe snel hij volgt. Loopt op de achtergrond."""
        if not self.aan or self.stand != REGELT:
            raise ZendureFout("Meten kan alleen als Mijn Slim Huis de batterijen regelt en alles bereikbaar is.")
        self.entry.async_create_background_task(self.hass, self._meet_alles(), "mijnslimhuis_batterij_snelheid")

    async def _meet_alles(self) -> None:
        async with self._slot:
            if not self.aan:
                return
            self.stand, self._breek_af = METEN, False
            self._meld()
            self.regeling.stil()
            try:
                await asyncio.gather(*(b.zet(0) for b in self.batterijen))
                for b in self.batterijen:
                    self.snelheden[b.id] = {"laden": await self._meet(b, -1), "ontladen": await self._meet(b, 1)}
            except ZendureFout as err:
                _LOGGER.warning("Snelheid meten gestopt: %s", err)
            finally:
                for b in self.batterijen:
                    b.gezet = None                     # de volgende ronde stuurt weer elke batterij
                self.stand = START if self.aan else UIT
                await asyncio.gather(*(b.rust() for b in self.batterijen))
            await self._bewaar()
        self._meld()

    async def _meet(self, b: _Batterij, kant: int) -> dict[str, Any] | None:
        """Eén stap van stil naar vermogen. Ontladen nooit verder dan wat het huis nu vraagt. None: dat kon nu niet."""
        for _ in range(MEET_LANG):                     # eerst moet alles stil staan
            await self._seconde(b)
            if all(x.rapport and abs(x.rapport.vermogen) < 30 for x in self.batterijen):
                break
        else:
            return None
        net, soc = self._net()[0] or 0.0, b.rapport.soc if b.rapport else 0.0
        if kant > 0:
            ruimte, mag = net - nulregeling.DOEL_ONTLADEN, soc > b.k[ONDER] + MEET_RUIMTE
        else:
            ruimte, mag = self._net_max() - net, soc < b.k[BOVEN] - MEET_RUIMTE
        watt = int(min(ruimte, MEET_WATT, b.k[ONTLADEN if kant > 0 else LADEN]))
        if not mag or watt < MEET_MIN:
            return None
        begin, punten, voor = monotonic(), [(0.0, 0.0)], self._per_fase()
        await b.zet(kant * watt)
        while punten[-1][0] < MEET_LANG and punten[-1][1] < watt * 0.95:
            await self._seconde(b)
            punten.append((monotonic() - begin, max(0.0, kant * b.rapport.vermogen) if b.rapport else 0.0))
        if kant < 0 and len(voor) > 1:
            for _ in range(MEET_FASE):
                await self._seconde(b)
            na, w = self._per_fase(), abs(b.rapport.vermogen) if b.rapport else 0.0
            past = [f for f in voor if f in na and abs(na[f] - voor[f] - w) <= w * 0.25]
            if len(past) == 1:                         # anders ging er net iets in huis aan of uit
                self.fases[b.id] = past[0]
        await b.zet(0)
        return asdict(s) if (s := snelheid(punten, watt)) else None

    async def _seconde(self, b: _Batterij) -> None:
        """Een seconde verder, en stoppen zodra er iets niet klopt."""
        await asyncio.sleep(1)
        await asyncio.gather(*(x.lees() for x in self.batterijen))
        net = self._net()[0]
        if self._breek_af or b.mis or net is None or net > self._net_max() + 500:
            raise ZendureFout("afgebroken" if self._breek_af else "de meter of een batterij viel weg, of er is te veel verbruik")

    # ---- meten ----
    def _net_max(self) -> float:
        return self.advies.net_max() if self.advies else nulregeling.NET_MAX

    def _net(self) -> tuple[float | None, float]:
        """(W op de meter, hoeveel seconden geleden gemeld). None als de meter te lang niets zei."""
        w, p1 = self.hub.net_power(), self.hub.p1
        if w is None or p1 is None:
            return None, 0
        staten = [st for e in (*p1.power_plus, *p1.power_minus) if (st := self.hass.states.get(e))]
        oud = (dt_util.utcnow() - min(st.last_reported for st in staten)).total_seconds()
        return (None if oud > METER_OUD else w), max(0.0, oud)

    def _per_fase(self) -> dict[str, float]:
        """W per fase op de meter. Leeg als de meter dat niet voor elke fase meldt."""
        uit: dict[str, float] = {}
        for f in discover_phases(self.hass, self.hub.p1).items:
            w = calc.net_power((f["plus"],), (f["minus"],) if f["minus"] else (), self.hub.get)
            if w is None:
                return {}
            uit[str(f["name"])] = w
        return uit

    def _fasen(self) -> Fasen | None:
        """Is van elke batterij de fase bekend, dan bewaken we de zekering per fase (die staat op Systeem)."""
        net = self._per_fase()
        van = {b.id: next(iter(net)) for b in self.batterijen} if len(net) == 1 else self.fases
        if any(van.get(b.id) not in net for b in self.batterijen):
            return None
        # 25 A is 5750 W; net als in het grafiekje Fases blijven we op 5000 W, en bij 35 A op 7000 W
        return Fasen(net, van, int(self.entry.options.get(CONF_PHASE_FUSE, DEFAULT_PHASE_FUSE)) * 200)

    def laadniveau(self) -> float | None:
        """Van alle batterijen samen, een grote telt zwaarder."""
        if not self.batterijen or any(b.rapport is None for b in self.batterijen):
            return None
        return round(sum(b.rapport.soc * b.k[INHOUD] for b in self.batterijen) / self._som(INHOUD), 1)  # type: ignore[union-attr]

    def _som(self, wat: str) -> float:
        return sum(b.k[wat] for b in self.batterijen)

    def accu(self, rendement: float) -> Accu:
        """Alle batterijen als één, voor het laadplan."""
        inhoud = self._som(INHOUD)
        onder, boven = (sum(b.k[g] * b.k[INHOUD] for b in self.batterijen) / inhoud for g in (ONDER, BOVEN))
        return Accu(inhoud, self._laadt() / 1000, self._som(ONTLADEN) / 1000, rendement, onder, boven)

    def _laadt(self) -> float:
        """W waarmee ze samen vol raken. Een kleine is eerder vol, daarna laadt alleen de grote nog. Met alles bij elkaar
        opgeteld begint het plan te laat en is de grote niet vol als de goedkope uren om zijn."""
        nodig = [(max(0.0, b.k[BOVEN] - b.rapport.soc) * b.k[INHOUD] if b.rapport else 0.0, b.k[LADEN]) for b in self.batterijen]
        langst = max((n / w for n, w in nodig if w), default=0.0)
        return sum(n for n, _ in nodig) / langst if langst else self._som(LADEN)

    # ---- elke paar seconden ----
    async def _tik(self, _nu: Any = None) -> None:
        if self._slot.locked():
            return                                     # de vorige ronde is nog bezig
        self._tel += 1
        if not self.aan and self._tel % RUSTIG != 1:
            return
        async with self._slot:
            was = self.stand
            await asyncio.gather(*(b.lees() for b in self.batterijen))
            if self.aan:
                try:
                    await self._ronde(monotonic())
                except Exception:  # noqa: BLE001 - een fout hier mag geen batterij laten doorlopen
                    _LOGGER.exception("Regelen van de batterijen")
                    self.regeling.stil()
                    await asyncio.gather(*(b.rust() for b in self.batterijen))
        if self.stand != was or (self._tel % 4 == 0 or not self.aan):
            self._meld()

    async def _ronde(self, nu: float) -> None:
        if not self._klaar:                            # Home Assistant is opnieuw gestart
            await asyncio.gather(*(b.rust() for b in self.batterijen))
            self._klaar = True
        if any(b.ander_stuurt(nu) for b in self.batterijen):
            _LOGGER.warning("Iets anders stuurt ook een thuisbatterij aan. Mijn Slim Huis stopt met regelen.")
            self.aan, self.stand = False, ANDERS       # is er echt een ander, dan neemt die het zo over
            self.regeling.stil()
            await asyncio.gather(*(b.los() for b in self.batterijen))
            for b in self.batterijen:
                b.gezet = None
            await self._bewaar()
            return
        net, oud = self._net()
        # een of twee keer geen antwoord telt niet: dan rekenen we met de vorige meting en loopt alles door
        mee = {b.id: Meting(b.rapport.soc, b.rapport.vermogen) for b in self.batterijen if b.rapport and not b.weg}
        if net is None or not mee:
            self.stand = METER_WEG if net is None else ACCU_WEG
            wil = {b.id: 0 for b in self.batterijen}
            self.regeling.stil()
        else:
            self.stand = ACCU_WEG if any(b.weg for b in self.batterijen) else REGELT
            self.mag, doel = self.advies.nu() if self.advies else (nulregeling.NOM, 100.0)
            self.duur = self.advies.duur() if self.advies else False
            fasen = self._fasen()
            self.per_fase = fasen is not None
            wil = self.regeling.stap(nu, net, mee, self.mag, doel, oud, self.duur, self._net_max(), fasen)
        await asyncio.gather(*(self._stuur(b, wil[b.id], nu) for b in self.batterijen if b.id in wil))

    async def _stuur(self, b: _Batterij, watt: int, nu: float) -> None:
        try:
            if b.gezet is None or (watt != b.gezet and (watt == 0 or b.gezet == 0 or abs(watt - b.gezet) >= KLEINE_STAP)):
                await b.zet(watt)
            await b.grenzen(nu)
        except ZendureFout:
            b.gezet = None                             # weet niet of het aankwam: de volgende ronde opnieuw

    # ---- voor de kaart ----
    def toestand(self) -> dict[str, Any]:
        return {
            "mag": self.mag if self.stand == REGELT else None,
            "duur": self.duur, "per_fase": self.per_fase,
            "uitgezet": [st.name for i in self.uitgezet if (st := self.hass.states.get(i))],
            "batterijen": [{
                "naam": b.k[NAAM], "bereikbaar": not b.weg, "laadniveau": b.rapport.soc if b.rapport else None,
                "vermogen": round(b.rapport.vermogen) if b.rapport else None, "snelheid": self.snelheden.get(b.id),
                "fase": self.fases.get(b.id), **({MERK: MARSTEK} if isinstance(b, _Marstek) else {}),
            } for b in self.batterijen],
        }


# ---- knoppen op de kaart, alleen voor beheerders ----
def _sturing(hass: HomeAssistant) -> AccuSturing | None:
    return next((e.runtime_data.accusturing for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/batterij", vol.Required("wat"): vol.In(["bekijk", "overnemen", "teruggeven", "snelheid"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_batterij(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """bekijk: welke automatiseringen gaan er uit bij overnemen?"""
    if (sturing := _sturing(hass)) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Er is geen batterij gekoppeld")
        return
    try:
        if msg["wat"] != "bekijk":
            await getattr(sturing, msg["wat"])()
    except ZendureFout as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], {"automatiseringen": sturing.automatiseringen()})


@callback
def async_setup_accu_ws(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_batterij)
