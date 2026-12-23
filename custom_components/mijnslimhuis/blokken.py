"""Groene en rode blokken kiezen: de golf in de prijs volgen (strategie 15 van mijnslimhuis.nl/blokken-simulatie).

Een dal in de prijs wordt groen, een piek rood, als de prijs daarna echt draait (GOLF). Zodra de prijzen van
morgen er zijn (rond 13:00) wordt gekozen tot het einde van die prijzen, en een gekozen blok verandert nooit meer.
Ligt het beste blok tegen het einde van de bekende prijzen, dan wacht het op de volgende dag ("verwacht").

Dit is dezelfde regel als golfRustig in public/js/blokken-rekenen.js van de site, op dezelfde prijzen met dezelfde
uitkomst (tests/test_blokken.py rekent dat na op echte prijzen). Wijzig ze dus alleen samen.

Alles rekent in kwartieren sinds 1970 (UTC) en in de beursprijs zonder btw, zonder Home Assistant erbij.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from itertools import accumulate
import math
from typing import Any
from zoneinfo import ZoneInfo

GROEN, ROOD = "goedkoop", "duur"       # dezelfde woorden als in de entiteit-id's
KWARTIER = 900                         # seconden
UUR = 4                                # kwartieren per uur
SCHAAL = 4e5                           # optellen in hele getallen, zodat afronding nooit een gelijke stand beslist
GOLF = 0.02 / 1.21                     # 2 cent inclusief btw: zoveel moet de prijs draaien
BLIK = 3 * UUR                         # een hikje korter dan 3 uur is geen golf
BEWAAR = 7 * 24 * UUR                  # zo lang blijven afgelopen blokken onthouden


def eenheden(prijs: float) -> int:
    """Beursprijs (EUR/kWh) als heel getal."""
    return math.floor(prijs * SCHAAL + 0.5)


def _rond(x: float) -> float:
    return math.floor(x * 1e6 + 0.5) / 1e6


def _kwartier(dag: date, uur: int, zone: ZoneInfo) -> int:
    return int(datetime.combine(dag, time(uur), zone).timestamp()) // KWARTIER


@dataclass(frozen=True)
class Blok:
    """Een blok, of een top of dal in de prijs. begin en eind in kwartieren sinds 1970."""

    soort: str
    begin: int
    eind: int
    prijs: float                       # gemiddelde beursprijs zonder btw, EUR/kWh
    keus: int = 1                      # 1 = beste van de dag, 2 = tweede keus
    golf: int = -1                     # bij welke golf dit hoort; -1 = geen
    gekozen: int = 0
    verwacht: bool = False             # ligt nog niet vast


class _Prijzen:
    """Prijzen van aaneengesloten dagen, per kwartier; per uur krijgt elk kwartier het uurgemiddelde."""

    def __init__(self, dagen: dict[date, dict[int, int]], per_uur: bool, zone: ZoneInfo) -> None:
        self.stap = UUR if per_uur else 1
        self.grenzen = [(_kwartier(d, 0, zone), _kwartier(d + timedelta(days=1), 0, zone)) for d in sorted(dagen)]
        self.begin, self.eind = self.grenzen[0][0], self.grenzen[-1][1]
        alle = {q: v for dag in dagen.values() for q, v in dag.items()}
        p: list[float] = [alle[q] for q in range(self.begin, self.eind)]
        if per_uur:
            for i in range(0, len(p), UUR):
                p[i:i + UUR] = [math.floor(sum(p[i:i + UUR]) / UUR + 0.5)] * UUR
        self._som = [0, *accumulate(p)]

    def gemiddeld(self, a: int, b: int) -> float:
        return (self._som[b - self.begin] - self._som[a - self.begin]) / SCHAAL / (b - a)

    def dag(self, q: int) -> tuple[int, int]:
        return next(g for g in self.grenzen if g[0] <= q < g[1])

    def beste(self, van: int, tot: int, duur: int, soort: str, mijd: list[Blok] = []) -> Blok | None:  # noqa: B006
        """Goedkoopste (of duurste) blok binnen van-tot, buiten de blokken in mijd. Bij gelijke prijs het vroegste."""
        best: Blok | None = None
        for s in range(-(-van // self.stap) * self.stap, tot - duur + 1, self.stap):
            if any(s < b.eind and s + duur > b.begin for b in mijd):
                continue
            g = _rond(self.gemiddeld(s, s + duur))
            if best is None or _beter(soort, g, best.prijs):
                best = Blok(soort, s, s + duur, g)
        return best


def _beter(soort: str, a: float, b: float, marge: float = 0) -> bool:
    return a < b - marge if soort == GROEN else a > b + marge


class Planner:
    """Kiest de blokken voor één blokduur. Elke dag één keer stap(); wat gekozen is blijft staan."""

    def __init__(self, uren: int, per_uur: bool, zone: ZoneInfo) -> None:
        self.duur, self.per_uur, self.zone = uren * UUR, per_uur, zone
        self.blik = max(self.duur, BLIK)
        self.blokken: dict[str, list[Blok]] = {GROEN: [], ROOD: []}
        self.verwacht: list[Blok] = []
        self.laatste: date | None = None                 # laatste dag waarop gekozen is
        # waar we in de golf zitten
        self._punten: list[Blok] = []                    # bevestigde toppen en dalen
        self._kant = 0                                   # 1 = op weg omhoog, -1 = omlaag, 0 = nog onbekend
        self._verder: int | None = None                  # tot hier zijn de prijzen bekeken
        self._laag: tuple[Blok, Blok] | None = None      # laagste blik tot nu toe, en het beste blok daarbinnen
        self._hoog: tuple[Blok, Blok] | None = None
        self._nr = 0

    # ---- kiezen ----
    def stap(self, vandaag: date, prijzen: dict[date, dict[int, int]]) -> None:
        """Kies om 13:00 van vandaag. prijzen: per dag {kwartier: eenheden}, minstens vandaag en morgen, en bij een
        eerste keer ook gisteren: zonder gisteren is niet te zien waar we in de golf zitten."""
        if self.laatste is not None and vandaag <= self.laatste:
            return
        morgen = vandaag + timedelta(days=1)
        if self.laatste is not None and vandaag > self.laatste + timedelta(days=1):
            self._vergeet_golf()                         # dagen gemist: de golf opnieuw oppakken
        dagen, dag = {morgen: prijzen[morgen], vandaag: prijzen[vandaag]}, vandaag - timedelta(days=1)
        while self._verder is None and dag in prijzen:   # aaneengesloten dagen ervoor
            dagen[dag] = prijzen[dag]
            dag -= timedelta(days=1)
        r = _Prijzen(dagen, self.per_uur, self.zone)
        nu, straks, bekend = _kwartier(vandaag, 13, self.zone), _kwartier(morgen, 13, self.zone), r.eind
        self._volg(r, bekend)
        punten = self._punten[-12:]
        open_ = self._open()
        op_grens = open_ is not None and open_[0].eind >= bekend
        if open_ and not op_grens:
            punten.append(replace(open_[1], golf=self._nr))
        for b in self._plan(r, punten, nu, bekend):
            self._bewaar(replace(b, gekozen=nu))
        self.verwacht = []
        if open_ and op_grens:
            self._reserve(r, open_[0].soort, nu, bekend)
            self.verwacht = [replace(b, gekozen=straks, verwacht=True)
                             for b in self._plan(r, [replace(open_[1], golf=self._nr)], nu, bekend, rand=True)]
        self.laatste = vandaag
        for rij in self.blokken.values():
            rij[:] = [b for b in rij if b.eind > nu - BEWAAR]

    def _vergeet_golf(self) -> None:
        self._punten, self._kant, self._verder, self._laag, self._hoog = [], 0, None, None, None

    def _bewaar(self, blok: Blok) -> None:
        self.blokken[blok.soort].append(blok)
        self.blokken[blok.soort].sort(key=lambda b: b.begin)

    def _open(self) -> tuple[Blok, Blok] | None:
        """De laatste top of het laatste dal: nog niet bevestigd, want de prijs is nog niet gedraaid."""
        return self._hoog if self._kant > 0 else self._laag if self._kant < 0 else None

    def _volg(self, r: _Prijzen, bekend: int) -> None:
        """Loop langs de gemiddelde prijs per blik en leg elke top en elk dal vast zodra de prijs gedraaid is."""
        s = r.begin if self._verder is None else max(self._verder, r.begin)
        while s + self.blik <= bekend:
            prijs = _rond(r.gemiddeld(s, s + self.blik))
            if self._laag is None or prijs < self._laag[0].prijs:
                self._laag = self._kijk(r, GROEN, s, prijs)
            if self._hoog is None or prijs > self._hoog[0].prijs:
                self._hoog = self._kijk(r, ROOD, s, prijs)
            keer = (self._hoog if self._kant >= 0 and self._hoog[0].prijs - prijs >= GOLF
                    else self._laag if self._kant <= 0 and prijs - self._laag[0].prijs >= GOLF else None)
            if keer:
                self._kant = -1 if keer[0].soort == ROOD else 1
                self._punten = [*self._punten[-11:], replace(keer[1], golf=self._nr)]
                self._nr += 1
                self._laag, self._hoog = self._kijk(r, GROEN, s, prijs), self._kijk(r, ROOD, s, prijs)
            s += r.stap
        self._verder = s

    def _kijk(self, r: _Prijzen, soort: str, s: int, prijs: float) -> tuple[Blok, Blok]:
        blik = Blok(soort, s, s + self.blik, prijs)
        return blik, (r.beste(blik.begin, blik.eind, self.duur, soort) if self.blik > self.duur else blik)

    def _plan(self, r: _Prijzen, punten: list[Blok], nu: int, bekend: int, rand: bool = False) -> list[Blok]:
        """De blokken bij de toppen en dalen vanaf nu, 1e keus eerst."""
        kandidaten = []
        for p in punten:
            if not nu <= p.begin < bekend:
                continue
            begin, eind = r.dag(p.begin)
            rij = self.blokken[p.soort]
            if not _beter(p.soort, p.prijs, r.gemiddeld(begin, eind), GOLF / 2):
                continue                                 # nauwelijks beter dan de rest van de dag
            if any(b.golf == p.golf and not _beter(p.soort, p.prijs, b.prijs, GOLF) for b in rij[-6:]):
                continue                                 # deze golf heeft al een blok
            tweede = any(b.keus == 1 and begin <= b.begin < eind for b in rij) or any(
                q.soort == p.soort and q is not p and nu <= q.begin and begin <= q.begin < eind
                and (_beter(p.soort, q.prijs, p.prijs) or (q.prijs == p.prijs and q.begin < p.begin)) for q in punten)
            kandidaten.append(replace(p, keus=2 if tweede else 1))
        nieuw: list[Blok] = []
        for p in sorted(kandidaten, key=lambda p: (p.keus, p.begin)):
            # raken een top en een dal elkaar, dan het beste vrije moment er vlak naast
            mijd = self.blokken[GROEN][-4:] + self.blokken[ROOD][-4:] + nieuw
            b = r.beste(max(nu, p.begin - self.duur + 1), min(p.eind + self.duur - 1, bekend), self.duur, p.soort, mijd)
            if b is None or not _beter(p.soort, b.prijs, r.gemiddeld(*r.dag(p.begin)), GOLF / 2):
                continue
            if not rand and b.eind >= bekend:
                continue                                 # tegen de grens: na middernacht kan het nog beter worden
            nieuw.append(replace(b, keus=p.keus, golf=p.golf))
        return nieuw

    def _reserve(self, r: _Prijzen, soort: str, nu: int, bekend: int) -> None:
        """Het beste blok ligt tegen de grens en wacht: 2e keus op het beste moment ervoor."""
        if any(b.begin >= nu for b in self.blokken[soort]):
            return
        teken = -1 if soort == ROOD else 1
        h = bekend - self.blik
        # de helling naar de grens telt niet mee: loop terug tot waar die begint
        while h - r.stap >= nu and teken * (r.gemiddeld(h - r.stap, h - r.stap + self.blik)
                                            - r.gemiddeld(h, h + self.blik)) >= 0:
            h -= r.stap
        b = r.beste(nu, h, self.duur, soort, self.blokken[GROEN][-6:] + self.blokken[ROOD][-6:])
        if b and _beter(soort, b.prijs, r.gemiddeld(*r.dag(b.begin))):
            self._bewaar(replace(b, keus=2, gekozen=nu))

    # ---- lezen ----
    def komend(self, soort: str, nu: float) -> list[Blok]:
        """Lopende en komende blokken op volgorde, ook wat pas verwacht wordt. nu: kwartieren sinds 1970."""
        rij = self.blokken[soort] + [b for b in self.verwacht if b.soort == soort]
        return sorted((b for b in rij if b.eind > nu), key=lambda b: b.begin)

    # ---- bewaren ----
    def naar_dict(self) -> dict[str, Any]:
        def paar(x: tuple[Blok, Blok] | None) -> Any:
            return [asdict(b) for b in x] if x else None
        return {"laatste": self.laatste.isoformat() if self.laatste else None,
                "blokken": [asdict(b) for rij in self.blokken.values() for b in rij],
                "verwacht": [asdict(b) for b in self.verwacht], "punten": [asdict(b) for b in self._punten],
                "kant": self._kant, "verder": self._verder, "nr": self._nr,
                "laag": paar(self._laag), "hoog": paar(self._hoog)}

    def lees(self, d: dict[str, Any]) -> None:
        """Alles terugzetten van voor een herstart; gooit KeyError/TypeError/ValueError bij onleesbare gegevens."""
        def paar(x: Any) -> tuple[Blok, Blok] | None:
            return (Blok(**x[0]), Blok(**x[1])) if x else None
        blokken: dict[str, list[Blok]] = {GROEN: [], ROOD: []}
        for b in (Blok(**x) for x in d["blokken"]):
            blokken[b.soort].append(b)
        verwacht, punten = [Blok(**x) for x in d["verwacht"]], [Blok(**x) for x in d["punten"]]
        laag, hoog = paar(d["laag"]), paar(d["hoog"])
        laatste = date.fromisoformat(d["laatste"]) if d["laatste"] else None
        self._kant, self._verder, self._nr = int(d["kant"]), d["verder"], int(d["nr"])
        self.blokken, self.verwacht, self._punten = blokken, verwacht, punten
        self._laag, self._hoog, self.laatste = laag, hoog, laatste
