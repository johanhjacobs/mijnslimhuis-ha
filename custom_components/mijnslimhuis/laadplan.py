"""Hoeveel laadt de thuisbatterij op goedkope stroom? Alleen rekenen, geen Home Assistant, en er wordt niets aangestuurd.

De batterij levert alleen aan het huis, nooit aan het net. Per uur weten we de inkoopprijs, wat het huis waarschijnlijk
vraagt en wat de zon waarschijnlijk geeft. Een kWh uit het net opslaan loont alleen als hij later een duurder uur
vervangt, en het verschil groter is dan wat er bij laden en ontladen verloren gaat plus de slijtage.

Zo rekenen we (van achter naar voren door de uren, `waarden`): wat is elke kWh in de batterij waard? De meest waardevolle
gaat naar het duurste uur, de volgende naar het uur daarna, en zo verder tot de batterij op is. Kost laden in een uur
minder dan zo'n kWh straks waard is, dan laden we hem. Daarmee is de uitkomst voor deze verwachting de goedkoopste die er
is, en bewaren voor de dure uren volgt er vanzelf uit. Eén ding gaat voor: zon die over is moet er altijd nog bij passen
(`plafond`). Over is wat boven het gewone verbruik van het huis uitkomt, de Zon-drempel op Systeem.

De voorraad telt in kWh die er nog uit komt: het verlies zit helemaal aan de kant van het laden.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math

SLIJTAGE = 0.02                        # EUR per kWh die de batterij levert (aanname)
MINSTENS = 0.10                        # EUR; levert een plan minder op, dan regelt de batterij zichzelf
NACHT = 6                              # uren zonder zon over: daarna begint een nieuwe zonnedag
NUL = 1e-6
KLEIN = 0.05                           # kWh; minder is geen laden of leveren

LADEN, ZON, HUIS, BEWAREN, STIL = "laden", "zon", "huis", "bewaren", "stil"


@dataclass(frozen=True)
class Uur:
    """Een uur (het eerste kan korter zijn). Prijzen in EUR/kWh, verbruik en zon in kWh in dit uur."""

    begin: datetime
    eind: datetime
    inkoop: float
    verkoop: float
    verbruik: float
    zon: float = 0.0
    nominaal: float = math.inf         # kWh; meer zon dan dit gebruikt het huis niet meteen, ook al is het gemiddelde hoger

    @property
    def duur(self) -> float:
        return (self.eind - self.begin).total_seconds() / 3600

    @property
    def meteen(self) -> float:
        """Zon die het huis meteen gebruikt. Het verbruik is een gemiddelde met pieken erin, zoals een warmtepomp die even
        draait. Daarom kan er in hetzelfde uur zon over zijn en op een ander moment stroom tekort."""
        return min(self.zon, self.verbruik, self.nominaal)

    @property
    def tekort(self) -> float:
        return self.verbruik - self.meteen

    @property
    def over(self) -> float:
        return self.zon - self.meteen


@dataclass(frozen=True)
class Accu:
    capaciteit: float                  # kWh
    laden: float                       # kW
    ontladen: float                    # kW
    rendement: float = 0.8             # van stopcontact tot stopcontact
    onder: float = 10                  # %, ondergrens en bovengrens zoals de batterij ze heeft
    boven: float = 100

    @property
    def ruimte(self) -> float:
        """Wat een volle batterij tot de ondergrens aan het huis levert (kWh)."""
        return self.capaciteit * (self.boven - self.onder) / 100 * math.sqrt(self.rendement)

    def voorraad(self, procent: float) -> float:
        return min(1.0, max(0.0, (procent - self.onder) / (self.boven - self.onder))) * self.ruimte

    def procent(self, voorraad: float) -> float:
        return self.onder + (self.boven - self.onder) * voorraad / self.ruimte


@dataclass(frozen=True)
class Stap:
    """Wat de batterij in een uur doet, in kWh aan de kant van het huis."""

    uur: Uur
    net: float                         # geladen uit het net
    zon: float                         # geladen van eigen zon
    huis: float                        # geleverd aan het huis
    voorraad: float                    # na dit uur

    @property
    def wat(self) -> str:
        if self.net > KLEIN:
            return LADEN
        if self.zon > KLEIN:           # zon gaat er bij bewaren ook in, maar dan komt er niets uit
            return BEWAREN if self.huis <= KLEIN < self.uur.tekort else ZON
        if self.huis > KLEIN:
            return HUIS
        return BEWAREN if self.voorraad > KLEIN and self.uur.tekort > NUL else STIL


@dataclass(frozen=True)
class Plan:
    stappen: tuple[Stap, ...]
    voordeel: float                    # EUR ten opzichte van een batterij die zichzelf regelt
    loont: bool                        # False: de stappen zijn die van een batterij die zichzelf regelt
    gemist: float = 0.0                # EUR die laden uit het net op zou leveren, maar te weinig is (onder MINSTENS)

    @property
    def uit_net(self) -> float:
        return sum(s.net for s in self.stappen)


Waarden = list[tuple[float, float]]    # (kWh, EUR per kWh), van veel naar weinig waard


def _opties(u: Uur, a: Accu) -> tuple[float, float, Waarden]:
    """(kWh die het huis kan gebruiken, wat dat per kWh oplevert, manieren om te laden met hun prijs)."""
    r, kan = a.rendement, a.laden * u.duur * a.rendement
    van_zon = min(kan, u.over * r)
    # zon die over is gaat altijd voor: wat verkoop op zou leveren telt niet mee, alleen of verkoop geld kost
    laden = [(van_zon, min(0.0, u.verkoop, u.inkoop) / r), (kan - van_zon, u.inkoop / r)]
    # is inkoop onder nul, dan is stroom van het net beter dan uit de batterij
    return min(a.ontladen * u.duur, u.tekort), min(u.inkoop - SLIJTAGE, u.inkoop / r), laden


def _knip(w: Waarden, van: float, tot: float) -> Waarden:
    uit, p = [], 0.0
    for kwh, eur in w:
        a, b = max(p, van), min(p + kwh, tot)
        if b - a > NUL:
            uit.append((b - a, eur))
        p += kwh
    return uit


def waarden(uren: list[Uur], a: Accu, rest: float) -> list[Waarden]:
    """Wat elke kWh in de batterij waard is na elk uur. rest = waarde van wat er na het laatste uur nog in zit."""
    w: Waarden = [(a.ruimte, rest)]
    uit = [w]
    for u in reversed(uren[1:]):
        kan_uit, waard, laden = _opties(u, a)
        erbij = sum(k for k, _ in laden)
        w = sorted([*w, (kan_uit, waard), *laden], key=lambda x: -x[1])
        w = _knip(w, erbij, erbij + a.ruimte)
        uit.append(w)
    return uit[::-1]


def plafond(uren: list[Uur], a: Accu, levert: list[float]) -> float:
    """Tot hoever we uit het net laden in het eerste van deze uren: de zon die op de eerstvolgende zonnedag over is moet er
    nog bij passen. Wat de batterij voor en tussen de zon aan het huis levert (`levert`, kWh per uur) maakt zelf al ruimte,
    maar niet meer dan het huis gewoonlijk gebruikt. Betaalt het net ons om te laden, dan mag hij vol."""
    erbij = nodig = stil = 0.0
    for u, kwh in zip(uren, levert):
        stil = 0.0 if u.over > NUL else stil + u.duur
        if nodig > 0 and stil >= NACHT:
            break
        erbij += min(u.over, a.laden * u.duur) * a.rendement - min(kwh, u.nominaal)
        nodig = max(nodig, erbij)
    return a.ruimte if not uren or uren[0].inkoop < 0 else max(0.0, a.ruimte - nodig)


def _stap(u: Uur, a: Accu, voorraad: float, w: Waarden, tot: float) -> Stap:
    kan_uit, waard, laden = _opties(u, a)
    begin, vol = voorraad, a.ruimte                                     # de eerste manier van laden is zon, de tweede het net
    for kwh, kost in laden:
        doel = sum(k for k, eur in w if eur > kost + NUL)              # tot hier is een kWh straks meer waard
        erbij = min(kwh, max(0.0, min(doel, vol) - voorraad))
        voorraad, vol = voorraad + erbij, tot
    # zon eerst: van zon en van het net uit elkaar halen
    totaal, van_zon = voorraad - begin, 0.0
    if totaal > NUL:
        zon_kwh = min(a.laden * u.duur * a.rendement, u.over * a.rendement)
        van_zon = min(totaal, zon_kwh)
    eruit = 0.0
    if totaal - van_zon <= NUL:        # niet leveren terwijl hij uit het net laadt
        houden = sum(k for k, eur in w if eur > waard + NUL)
        eruit = min(kan_uit, max(0.0, voorraad - houden))
    return Stap(u, (totaal - van_zon) / a.rendement, van_zon / a.rendement, eruit, voorraad - eruit)


def _loop(uren: list[Uur], a: Accu, voorraad: float, w: list[Waarden], tot: list[float]) -> list[Stap]:
    uit: list[Stap] = []
    for u, waard, hoogst in zip(uren, w, tot):
        uit.append(_stap(u, a, voorraad, waard, hoogst))
        voorraad = uit[-1].voorraad
    return uit


def vanzelf(uren: list[Uur], a: Accu, voorraad: float) -> list[Stap]:
    """Een batterij die zichzelf regelt: zon over gaat erin, tekort komt eruit, nooit laden uit het net."""
    uit = []
    for u in uren:
        erin = min(u.over * a.rendement, a.laden * u.duur * a.rendement, a.ruimte - voorraad)
        eruit = min(u.tekort, a.ontladen * u.duur, voorraad)
        voorraad += erin - eruit
        uit.append(Stap(u, 0.0, erin / a.rendement, eruit, voorraad))
    return uit


def kosten(stappen: list[Stap], rest: float = 0.0) -> float:
    """Stroomrekening van deze uren in EUR, min wat er nog in de batterij zit."""
    som = 0.0
    for s in stappen:
        som += (s.uur.tekort - s.huis + s.net) * s.uur.inkoop - (s.uur.over - s.zon) * s.uur.verkoop
    return som - (stappen[-1].voorraad * rest if stappen else 0.0)


def maak(uren: list[Uur], a: Accu, laadniveau: float) -> Plan:
    """Het beste plan zolang de prijzen bekend zijn. laadniveau in procent."""
    begin = a.voorraad(laadniveau)
    gewoon = vanzelf(uren, a, begin)
    if not uren:
        return Plan((), 0.0, False)
    # wat overblijft is voorzichtig geteld: zoveel als het goedkoopste uur. Zo laden we nooit voor een dag die we niet kennen
    rest = max(0.0, min(u.inkoop for u in uren) - SLIJTAGE)
    w = waarden(uren, a, rest)
    stappen = _loop(uren, a, begin, w, [a.ruimte] * len(uren))           # eerst zonder ruimte voor zon: wat levert hij dan?
    levert = [s.huis for s in stappen]
    stappen = _loop(uren, a, begin, w, [plafond(uren[i:], a, levert[i:]) for i in range(len(uren))])
    voordeel = kosten(gewoon, rest) - kosten(stappen, rest)
    slijtage = SLIJTAGE * (sum(s.huis for s in stappen) - sum(s.huis for s in gewoon))
    if voordeel - slijtage < MINSTENS:
        uit_net = sum(s.net for s in stappen) > KLEIN
        return Plan(tuple(gewoon), 0.0, False, max(0.0, voordeel - slijtage) if uit_net else 0.0)
    return Plan(tuple(stappen), voordeel, True)
