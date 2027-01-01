"""Thuisbatterij, meekijken: wat zou de batterij nu het beste doen, en hoeveel laden we uit het net? Alleen kijken.

Dit bestand haalt de gegevens op (prijzen, laadniveau, verbruik van de laatste week, verwachte zon) en laat laadplan.py
rekenen. Er is bewust geen enkele opdracht naar de batterij: het resultaat is een sensor en een blok op Slimme regels.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import laadplan, nulregeling
from .accusturing import AccuSturing
from .battery import async_energy_sources
from .const import CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD, SIGNAL_SOLAR_THRESHOLD
from .hub import MshHub
from .laadplan import Accu, Plan, Uur
from .prices import PriceCoordinator, local_today
from .solar_forecast import forecast_watts, hourly

_LOGGER = logging.getLogger(__name__)

LADEN, BEWAREN, HUIS, ZELF, ONBEKEND = "laden", "bewaren", "huis", "zelf", "onbekend"
LEEG = "leeg"                                          # alleen in het verloop: er zit niets meer in, wachten op laden
STANDEN = [LADEN, BEWAREN, HUIS, ZELF, ONBEKEND]
STAND = {laadplan.LADEN: LADEN, laadplan.BEWAREN: BEWAREN, laadplan.HUIS: HUIS, laadplan.ZON: ZELF, laadplan.STIL: ZELF}

ELKE = timedelta(minutes=5)                            # zo vaak opnieuw rekenen
OUD = timedelta(minutes=20)                            # een ouder plan volgen we niet meer
DAGEN = 7                                              # verwacht verbruik: gemiddelde per uur van zoveel dagen
MINSTENS_UREN = 48                                     # minder geschiedenis is geen verwachting
RAAR = 50                                              # kWh in een uur: meterwissel, telt niet mee


@dataclass(frozen=True)
class Instelling:
    """In te vullen op Slimme regels; bewaard in de opties van de integratie."""

    sleutel: str
    standaard: float
    laagst: float
    hoogst: float
    stap: float
    eenheid: str


INSTELLINGEN = (
    Instelling("battery_capacity", 0, 0, 200, 0.01, "kWh"),            # 0 = zoals in Energie
    Instelling("battery_charge_power", 2400, 100, 50000, 50, "W"),
    Instelling("battery_discharge_power", 2400, 100, 50000, 50, "W"),
    Instelling("battery_min", 10, 0, 90, 1, "%"),
    Instelling("battery_max", 100, 20, 100, 1, "%"),
    Instelling("battery_efficiency", 80, 40, 100, 1, "%"),
    Instelling("battery_grid_limit", nulregeling.NET_MAX, 1000, 50000, 100, "W"),   # bij laden uit het net
)

Gemiddeld = dict[int, float]                           # uur van de dag -> kWh


def meters(bronnen: Iterable[dict[str, Any]]) -> tuple[dict[str, int], set[str]]:
    """(meter -> +1 als hij bij het huisverbruik telt of -1 als hij eraf gaat, meters van de zon) uit Energie."""
    teken: dict[str, int] = {}
    zon: set[str] = set()
    for b in bronnen:
        soort = b.get("type")
        if soort not in ("grid", "solar", "battery"):
            continue
        # het net kent een oude vorm (lijsten) en een nieuwe (rechtstreeks in de bron)
        for deel in (b, *(b.get("flow_from") or []), *(b.get("flow_to") or [])):
            if erin := deel.get("stat_energy_from"):
                teken[erin] = 1
                if soort == "solar":
                    zon.add(erin)
            if eruit := deel.get("stat_energy_to"):
                teken[eruit] = -1
    return teken, zon


def gemiddeld(rijen: dict[str, list[dict[str, Any]]], teken: dict[str, int]) -> tuple[Gemiddeld, int]:
    """Gemiddeld per uur van de dag (plaatselijke tijd), en over hoeveel uren dat gemeten is."""
    per_uur: dict[float, float] = {}
    for meter, plus in teken.items():
        for rij in rijen.get(meter, [])[1:]:           # het eerste uur van een nieuwe meter is vaak de hele meterstand
            kwh = rij.get("change") or 0.0
            per_uur[rij["start"]] = per_uur.get(rij["start"], 0.0) + (plus * kwh if 0 < kwh <= RAAR else 0.0)
    som: dict[int, list[float]] = {}
    for start, kwh in per_uur.items():
        som.setdefault(dt_util.as_local(dt_util.utc_from_timestamp(start)).hour, []).append(max(0.0, kwh))
    return {u: sum(x) / len(x) for u, x in som.items()}, len(per_uur)


def _hm(t: datetime) -> str:
    return dt_util.as_local(t).strftime("%H:%M")


def _groep(plan: Plan, stand: str) -> list[tuple[datetime, datetime]]:
    """Aaneengesloten stukken met deze stand."""
    uit: list[tuple[datetime, datetime]] = []
    for s in plan.stappen:
        if STAND[s.wat] != stand:
            continue
        if uit and uit[-1][1] == s.uur.begin:
            uit[-1] = (uit[-1][0], s.uur.eind)
        else:
            uit.append((s.uur.begin, s.uur.eind))
    return uit


def _tijden(stukken: list[tuple[datetime, datetime]]) -> str:
    teksten = [f"{_hm(a)} tot {_hm(b)}" for a, b in stukken]
    return teksten[0] if len(teksten) == 1 else f"{', '.join(teksten[:-1])} en {teksten[-1]}"


def _getal(x: float, cijfers: int = 1) -> str:
    return f"{x:.{cijfers}f}".replace(".", ",")


def tekst(plan: Plan, a: Accu) -> str:
    if not plan.loont:
        return "Het prijsverschil is te klein om er iets mee te doen. De batterij regelt zichzelf."
    winst = f"Dat scheelt ongeveer {round(plan.voordeel * 100)} ct."
    if (laden := _groep(plan, LADEN)):
        tot = max(a.procent(s.voorraad) for s in plan.stappen if STAND[s.wat] == LADEN)
        return (f"{_getal(plan.uit_net)} kWh laden uit het net, tot {round(tot)}%, van {_tijden(laden)}. "
                f"Later is stroom duurder en gebruikt je huis het zelf. {winst}")
    if (bewaren := _groep(plan, BEWAREN)):
        return f"Niet laden uit het net. Wel bewaren voor duurdere uren, van {_tijden(bewaren)}. {winst}"
    return f"Niet laden uit het net. {winst}"


class LaadAdviseur:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, hub: MshHub, prices: PriceCoordinator,
                 sturing: AccuSturing | None = None) -> None:
        self.hass, self.entry, self.hub, self.prices, self.sturing = hass, entry, hub, prices, sturing
        if sturing is not None:
            sturing.advies = self
        self.stand = ONBEKEND
        self.gegevens: dict[str, Any] = {"tekst": "Nog aan het rekenen."}
        self._verbruik: Gemiddeld | None = None
        self._zon: Gemiddeld = {}
        self._gerekend: datetime | None = None
        self._gemeten: datetime | None = None          # wanneer het verbruik voor het laatst is opgehaald
        self._luisteraars: list[CALLBACK_TYPE] = []
        self._af: list[CALLBACK_TYPE] = []

    # ---- opstarten en stoppen ----
    @callback
    def async_start(self) -> None:
        self._af = [
            async_at_started(self.hass, self._tik),
            async_track_time_interval(self.hass, self._tik, ELKE),
            self.prices.async_add_listener(self.reken),
            async_dispatcher_connect(self.hass, SIGNAL_SOLAR_THRESHOLD, self.reken),
        ]

    @callback
    def async_stop(self) -> None:
        while self._af:
            self._af.pop()()

    def luister(self, functie: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._luisteraars.append(functie)
        return lambda: self._luisteraars.remove(functie)

    async def _tik(self, _nu: Any = None) -> None:
        uur = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        if self._verbruik is None or self._gemeten != uur:
            await self._haal_verbruik()
            self._gemeten = uur
        self.reken()

    # ---- instellingen ----
    def instelling(self, i: Instelling) -> float:
        return float(self.entry.options.get(i.sleutel, i.standaard))

    @callback
    def zet_instelling(self, i: Instelling, waarde: float) -> None:
        self.hass.config_entries.async_update_entry(self.entry, options={**self.entry.options, i.sleutel: waarde})
        self.reken()

    def drempel(self) -> float:
        """Zon-drempel van Systeem (W): wat dit huis gewoonlijk gebruikt. Zon daarboven is voor de batterij."""
        return float(self.entry.options.get(CONF_SOLAR_THRESHOLD, DEFAULT_SOLAR_THRESHOLD))

    def accu(self) -> Accu | None:
        inhoud, laden, ontladen, onder, boven, rendement, _ = (self.instelling(i) for i in INSTELLINGEN)
        if self.sturing is not None:
            return self.sturing.accu(rendement / 100)
        inhoud = inhoud or self.hub.battery_capacity()
        if not inhoud or boven <= onder:
            return None
        return Accu(inhoud, laden / 1000, ontladen / 1000, rendement / 100, onder, boven)

    # ---- gegevens ----
    async def _haal_verbruik(self) -> None:
        """Wat het huis de laatste week per uur van de dag gebruikte: inkoop, zon en batterij, min wat eruit ging."""
        bronnen = await async_energy_sources(self.hass)
        if not bronnen or "recorder" not in self.hass.config.components:
            return
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        from homeassistant.components.recorder.statistics import statistics_during_period  # noqa: PLC0415

        teken, zon = meters(bronnen)
        eind = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        try:
            rijen = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, eind - timedelta(days=DAGEN, hours=1), eind, set(teken), "hour",
                {"energy": "kWh"}, {"change"})
        except Exception:  # noqa: BLE001 - zonder geschiedenis geen advies, de rest gaat gewoon door
            _LOGGER.debug("Verbruik van de laatste week is niet te lezen", exc_info=True)
            return
        verbruik, uren = gemiddeld(rijen, teken)
        self._verbruik = verbruik if uren >= MINSTENS_UREN and len(verbruik) == 24 else None
        self._zon = gemiddeld(rijen, dict.fromkeys(zon, 1))[0]

    def uren(self, nu: datetime) -> list[Uur]:
        """Alle uren waarvan de prijs bekend is, het lopende uur vanaf nu."""
        verwacht = dict(hourly(forecast_watts(self.hass)))
        per_uur: dict[datetime, list[tuple[float, float, float, datetime]]] = {}
        for dag in (local_today(nu), local_today(nu) + timedelta(days=1)):
            for s in self.prices.day(dag):
                begin, eind = max(s.start, nu), s.end
                if eind > begin:
                    uur = dt_util.as_utc(s.start).replace(minute=0, second=0, microsecond=0)
                    per_uur.setdefault(uur, []).append(
                        ((eind - begin).total_seconds() / 3600, self.prices.buy(s), self.prices.sell(s), eind))
        uit: list[Uur] = []
        for uur, delen in sorted(per_uur.items()):
            begin, duur = max(uur, nu), sum(d[0] for d in delen)
            if uit and uit[-1].eind != begin:          # gat in de prijzen: niet verder kijken
                break
            klok = dt_util.as_local(uur).hour
            zon = verwacht.get(uur, 0.0) / 1000 if verwacht else self._zon.get(klok, 0.0)
            uit.append(Uur(begin, delen[-1][3], sum(d[0] * d[1] for d in delen) / duur, sum(d[0] * d[2] for d in delen) / duur,
                           (self._verbruik or {}).get(klok, 0.0) * duur, zon * duur, self.drempel() / 1000 * duur))
        return uit

    # ---- rekenen ----
    @callback
    def reken(self) -> None:
        try:
            nu = dt_util.utcnow()
            self.stand, self.gegevens = self._advies(nu)
            self._gerekend = nu
        except Exception:  # noqa: BLE001 - een fout hier mag de prijzen en de andere regels niet stilleggen
            _LOGGER.exception("Advies voor de thuisbatterij")
            self.stand, self.gegevens = ONBEKEND, {"tekst": "Er ging iets mis, zie het logboek van Home Assistant."}
        for functie in list(self._luisteraars):
            functie()

    def nu(self) -> tuple[str, float]:
        """Wat een gekoppelde batterij nu mag, en tot hoeveel procent bij laden uit het net. Is er geen vers plan, dan gewoon
        nul op de meter: dat is nooit fout."""
        nu = dt_util.utcnow()
        if self._gerekend and nu - self._gerekend <= OUD:
            for begin, eind, stand, procent in self.gegevens.get("verloop", []):
                if datetime.fromisoformat(begin) <= nu < datetime.fromisoformat(eind):
                    if stand == LADEN:
                        return nulregeling.LADEN, procent
                    return (nulregeling.BEWAREN if stand == BEWAREN else nulregeling.NOM), 100
        return nulregeling.NOM, 100

    def net_max(self) -> float:
        """Hoogste inkoop waar laden uit het net onder blijft."""
        return self.instelling(INSTELLINGEN[-1])

    def duur(self) -> bool:
        """Is stroom nu duurder dan gemiddeld vandaag? Levert terugleveren niets op, dan nooit."""
        nu = dt_util.utcnow()
        vandaag = self.prices.day(local_today(nu))
        slot = next((s for s in vandaag if s.start <= nu < s.end), None)
        if slot is None or self.prices.sell(slot) <= 0:
            return False
        return self.prices.buy(slot) > sum(self.prices.buy(s) for s in vandaag) / len(vandaag)

    def _advies(self, nu: datetime) -> tuple[str, dict[str, Any]]:
        accu = self.accu()
        niveau = self.sturing.laadniveau() if self.sturing else self.hub.battery_soc()
        if accu is None:
            return ONBEKEND, {"tekst": "Vul in hoeveel kWh er in de batterij past."}
        if niveau is None:
            return ONBEKEND, {"tekst": "Het laadniveau van de batterij is niet te lezen."}
        if self._verbruik is None:
            return ONBEKEND, {"tekst": "Er is nog te weinig geschiedenis om je verbruik te schatten. Dat duurt een paar dagen."}
        uren = self.uren(nu)
        if not uren or uren[0].begin > nu:
            return ONBEKEND, {"tekst": "Er zijn nu geen prijzen."}
        plan = laadplan.maak(uren, accu, niveau)
        stand = STAND[plan.stappen[0].wat] if plan.loont else ZELF
        verloop: list[list[Any]] = []
        for s in plan.stappen if plan.loont else ():
            wat = LEEG if s.wat == laadplan.STIL and s.voorraad <= laadplan.KLEIN else STAND[s.wat]
            if verloop and verloop[-1][2] == wat:
                verloop[-1][1], verloop[-1][3] = s.uur.eind.isoformat(), round(accu.procent(s.voorraad))
            else:
                verloop.append([s.uur.begin.isoformat(), s.uur.eind.isoformat(), wat, round(accu.procent(s.voorraad))])
        drempel = self.drempel()
        naar_huis, naar_accu = sum(u.meteen for u in uren), sum(s.zon for s in plan.stappen)
        return stand, {
            "zon_huis": round(naar_huis, 1), "zon_accu": round(naar_accu, 1),
            "zon_verkoop": round(sum(u.zon for u in uren) - naar_huis - naar_accu, 1),
            "zon_drempel": round(drempel),
            # [begin, kWh zon, kWh daarvan boven wat het huis gebruikt]
            "zonuren": [[u.begin.isoformat(), round(u.zon, 2), round(u.over, 2)] for u in uren if u.zon / u.duur * 1000 > drempel],
            "tekst": tekst(plan, accu), "uit_net": round(plan.uit_net, 1), "voordeel": round(plan.voordeel, 2),
            # hele centen naar beneden: 9,8 ct is niet "maar 10 ct", want daar begint het juist
            "gemist_ct": math.floor(plan.gemist * 100), "minstens_ct": round(laadplan.MINSTENS * 100), "morgen_bekend": bool(self.prices.day(local_today(nu) + timedelta(days=1))),
            "laadniveau": niveau, "verbruik": round(sum(u.verbruik for u in uren), 1), "zon": round(sum(u.zon for u in uren), 1),
            "tot": uren[-1].eind.isoformat(), "verloop": verloop,
        }


def geschikt(hub: MshHub, prices: PriceCoordinator | None, slim: bool) -> bool:
    """Alleen met slimme regels aan, dynamische prijzen en een batterij in Energie."""
    return slim and prices is not None and bool(hub.batteries)
