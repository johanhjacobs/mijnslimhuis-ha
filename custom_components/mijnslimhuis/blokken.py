"""Groene en rode blokken kiezen, op een van drie manieren (REGELS); de klant kiest op Systeem.

golf          De golf volgen (standaard). Een dal in de prijs wordt groen, een piek rood, als de prijs daarna echt
              draait. Ligt het beste blok tegen het einde van de bekende prijzen, dan wacht het nog ("verwacht").
speling       Elke 24 uur, met 6 uur speling. Het volgende blok begint 18 tot 30 uur na het vorige.
kalenderdag   Vast, per kalenderdag. Voor morgen een groen en een rood blok.

Bij golf en kalenderdag zit een vangnet: er begint altijd binnen 30 uur een nieuw groen en een nieuw rood blok.
Bij speling volgt dat al uit de regel zelf.

Naar buiten is een blok gewoon groen of rood. De rangorde (keus) is alleen voor de berekening: een tweede dal of piek
op dezelfde dag blijft verborgen tot hij meetelt (Blok.telt), omdat hij hoog genoeg is of het vangnet hem nodig heeft.

Bij alle drie wordt gekozen zodra de prijzen van morgen er zijn (rond 13:00), en een gekozen blok verandert nooit meer.
Het zijn strategie 17, 12 en 18 (golfNet, speling, perDagNet) in public/js/blokken-rekenen.js van de site, op dezelfde
prijzen met dezelfde uitkomst (tests/test_blocks.py rekent dat na op echte prijzen). Wijzig ze dus alleen samen.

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
HOOG = 0.10 / 1.21                     # 10 cent inclusief btw: een tweede piek die zo ver van het daggemiddelde ligt telt mee
NET = 30 * UUR                         # vangnet: binnen zoveel tijd begint er een nieuw blok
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
    keus: int = 1                      # 1 = beste van de dag, 2 = tweede keus, 3 = gezocht door het vangnet
    golf: int = -1                     # bij welke golf dit hoort; -1 = geen
    gekozen: int = 0
    verwacht: bool = False             # ligt nog niet vast
    reserve: bool = False              # 2e keus omdat het beste moment tegen de grens ligt en nog wacht
    hoog: bool = False                 # 2e keus die ver genoeg van het daggemiddelde ligt om mee te tellen
    vangnet: int = 0                   # wanneer het vangnet dit blok liet meetellen; 0 = niet

    @property
    def telt(self) -> bool:
        """Een groen of rood blok voor de klant; anders alleen bewaard voor de berekening."""
        return self.keus != 2 or self.hoog or self.vangnet > 0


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

    AANLOOP = 7                        # bij een eerste start zoveel dagen terug beginnen met kiezen
    MET_NET = False                    # met het vangnet van 30 uur

    def __init__(self, uren: int, per_uur: bool, zone: ZoneInfo) -> None:
        self.duur, self.per_uur, self.zone = uren * UUR, per_uur, zone
        self.blokken: dict[str, list[Blok]] = {GROEN: [], ROOD: []}
        self.verwacht: list[Blok] = []
        self.laatste: date | None = None                 # laatste dag waarop gekozen is
        self.zonder_net = False                          # teruggelezen van een versie zonder vangnet: zie haal_net_in

    def stap(self, vandaag: date, prijzen: dict[date, dict[int, int]]) -> None:
        """Kies om 13:00 van vandaag. prijzen: per dag {kwartier: eenheden}, minstens vandaag en morgen, en bij een
        eerste keer ook de dagen ervoor: zonder gisteren is niet te zien waar we in de golf zitten."""
        if self.laatste is not None and vandaag <= self.laatste:
            return
        een, morgen = timedelta(days=1), vandaag + timedelta(days=1)
        opnieuw = self.laatste is None or vandaag > self.laatste + een    # eerste keer, of dagen gemist
        self.zonder_net = False
        dagen, dag = {morgen: prijzen[morgen], vandaag: prijzen[vandaag]}, vandaag - een
        while opnieuw and dag in prijzen:                # aaneengesloten dagen ervoor
            dagen[dag] = prijzen[dag]
            dag -= een
        r = _Prijzen(dagen, self.per_uur, self.zone)
        nu = _kwartier(vandaag, 13, self.zone)
        self.verwacht = []
        self._kies(r, nu, _kwartier(morgen, 13, self.zone), opnieuw)
        self.laatste = vandaag
        for rij in self.blokken.values():
            rij[:] = [b for b in rij if b.eind > nu - BEWAAR]

    def haal_net_in(self, prijzen: dict[date, dict[int, int]]) -> None:
        """Na het bijwerken van een versie zonder vangnet: laat de regels van nu los op de laatste keuze. Wat gekozen
        was blijft staan, er komt alleen bij. prijzen: van de laatste dag waarop gekozen is en de dag erna."""
        morgen = self.laatste + timedelta(days=1)
        r = _Prijzen({d: prijzen[d] for d in (self.laatste, morgen)}, self.per_uur, self.zone)
        self._net(r, _kwartier(self.laatste, 13, self.zone))
        self.zonder_net = False

    def _net(self, r: _Prijzen, nu: int) -> None:
        """Vangnet: zit er van begin tot begin meer dan 30 uur tussen twee blokken die meetellen, dan telt de 2e keus
        mee die het gat dicht. Is die er niet, dan het beste moment 18 tot 30 uur na het vorige blok. Zijn de prijzen
        tot die 30 uur nog niet bekend, dan wachten we: om 13:00 morgen is er altijd nog tijd genoeg."""
        for soort in (GROEN, ROOD):
            while True:
                rij = self.blokken[soort]
                mee = [b for b in rij if b.telt]
                i = next((i for i, b in enumerate(mee) if b.begin + NET >= nu
                          and not (i + 1 < len(mee) and mee[i + 1].begin - b.begin <= NET)), None)
                if i is None or (laatst := mee[i].begin + NET) + self.duur > r.eind:
                    break
                vorige = mee[i].begin
                vroegst = max(nu, mee[i + 1].begin - NET if i + 1 < len(mee) else vorige + 18 * UUR)
                tweede = [b for b in rij if not b.telt and b.begin > vorige and vroegst <= b.begin <= laatst]
                if tweede:
                    b = min(tweede, key=lambda b: (b.prijs if soort == GROEN else -b.prijs, b.begin))
                    rij[rij.index(b)] = replace(b, vangnet=nu)
                    continue
                # Bij lange blokken past het niet altijd: dan telt een verborgen 2e keus niet als bezet, dan mag het
                # eerder dan 18 uur, en anders wordt het het eerste vrije moment na die 30 uur.
                alles = self.blokken[GROEN][-8:] + self.blokken[ROOD][-8:]
                bezet = [b for b in alles if b.telt]
                van, tot = max(nu, vorige + 18 * UUR), laatst + self.duur
                b = (r.beste(van, tot, self.duur, soort, alles) or r.beste(van, tot, self.duur, soort, bezet)
                     or r.beste(max(nu, vorige + self.duur), tot, self.duur, soort, bezet))
                while b is None and tot < (mee[i + 1].begin if i + 1 < len(mee) else r.eind):
                    tot += r.stap
                    b = r.beste(van, tot, self.duur, soort, bezet)
                if b is None:
                    break
                for lijst in self.blokken.values():         # een verborgen 2e keus die nu in de weg ligt vervalt
                    lijst[:] = [c for c in lijst if c.telt or c.begin >= b.eind or c.eind <= b.begin]
                self._bewaar(replace(b, keus=3, gekozen=nu, vangnet=nu))

    def _kies(self, r: _Prijzen, nu: int, straks: int, opnieuw: bool) -> None:
        """nu en straks: 13:00 vandaag en morgen. De prijzen zijn bekend tot r.eind."""
        raise NotImplementedError

    def _bewaar(self, blok: Blok) -> None:
        self.blokken[blok.soort].append(blok)
        self.blokken[blok.soort].sort(key=lambda b: b.begin)

    def komend(self, soort: str, nu: float) -> list[Blok]:
        """Lopende en komende blokken die meetellen op volgorde, ook wat pas verwacht wordt. nu: kwartieren sinds 1970."""
        rij = self.blokken[soort] + [b for b in self.verwacht if b.soort == soort]
        return sorted((b for b in rij if b.eind > nu and b.telt), key=lambda b: b.begin)

    # ---- bewaren ----
    def naar_dict(self) -> dict[str, Any]:
        return {"laatste": self.laatste.isoformat() if self.laatste else None, "net": self.MET_NET and not self.zonder_net,
                "blokken": [asdict(b) for rij in self.blokken.values() for b in rij],
                "verwacht": [asdict(b) for b in self.verwacht]}

    def lees(self, d: dict[str, Any]) -> None:
        """Alles terugzetten van voor een herstart; gooit KeyError/TypeError/ValueError bij onleesbare gegevens."""
        blokken: dict[str, list[Blok]] = {GROEN: [], ROOD: []}
        for b in (Blok(**x) for x in d["blokken"]):
            blokken[b.soort].append(b)
        verwacht = [Blok(**x) for x in d["verwacht"]]
        self.laatste = date.fromisoformat(d["laatste"]) if d["laatste"] else None
        self.blokken, self.verwacht = blokken, verwacht
        self.zonder_net = self.MET_NET and self.laatste is not None and not d.get("net")


class KalenderdagPlanner(Planner):
    """Voor de kalenderdag van morgen het goedkoopste blok, en het duurste daarbuiten."""

    MET_NET = True

    def _kies(self, r: _Prijzen, nu: int, straks: int, opnieuw: bool) -> None:
        groen = r.beste(*r.dag(straks), self.duur, GROEN)
        rood = r.beste(*r.dag(straks), self.duur, ROOD, [groen])
        for b in (groen, rood):
            self._bewaar(replace(b, gekozen=nu))
        self._net(r, nu)


class SpelingPlanner(Planner):
    """Het beste moment 18 tot 30 uur na het begin van het vorige blok, zodra al die prijzen bekend zijn."""

    def _kies(self, r: _Prijzen, nu: int, straks: int, opnieuw: bool) -> None:
        for soort, ander in ((GROEN, ROOD), (ROOD, GROEN)):
            rij = self.blokken[soort]
            vorige = None if opnieuw or not rij else rij[-1].begin
            while True:
                van = nu if vorige is None else max(nu, vorige + 18 * UUR)
                tot = (nu + 24 * UUR if vorige is None else vorige + 30 * UUR) + self.duur
                if tot > r.eind or (b := r.beste(van, tot, self.duur, soort, self.blokken[ander][-3:])) is None:
                    break
                self._bewaar(replace(b, gekozen=nu))
                vorige = b.begin


class GolfPlanner(Planner):
    """Toppen en dalen in de prijs volgen."""

    MET_NET = True

    def __init__(self, uren: int, per_uur: bool, zone: ZoneInfo) -> None:
        super().__init__(uren, per_uur, zone)
        self.blik = max(self.duur, BLIK)
        # waar we in de golf zitten
        self._punten: list[Blok] = []                    # bevestigde toppen en dalen
        self._kant = 0                                   # 1 = op weg omhoog, -1 = omlaag, 0 = nog onbekend
        self._verder: int | None = None                  # tot hier zijn de prijzen bekeken
        self._laag: tuple[Blok, Blok] | None = None      # laagste blik tot nu toe, en het beste blok daarbinnen
        self._hoog: tuple[Blok, Blok] | None = None
        self._nr = 0

    def _kies(self, r: _Prijzen, nu: int, straks: int, opnieuw: bool) -> None:
        if opnieuw:
            self._vergeet_golf()
        bekend = r.eind
        self._volg(r, bekend)
        punten = self._punten[-12:]
        open_ = self._open()
        op_grens = open_ is not None and open_[0].eind >= bekend
        if open_ and not op_grens:
            punten.append(replace(open_[1], golf=self._nr))
        for b in self._plan(r, punten, nu, bekend):
            self._bewaar(replace(b, gekozen=nu))
        if open_ and op_grens:
            self._reserve(r, open_[0].soort, nu, bekend)
        self._net(r, nu)
        if open_ and op_grens:
            self.verwacht = [replace(b, gekozen=straks, verwacht=True)
                             for b in self._plan(r, [replace(open_[1], golf=self._nr)], nu, bekend, rand=True)]

    def _net(self, r: _Prijzen, nu: int) -> None:
        """Eerst telt een hoge tweede piek (of een diep tweede dal) mee, daarna het vangnet."""
        for soort, rij in self.blokken.items():
            for i, b in enumerate(rij):
                if (b.keus == 2 and not b.reserve and b.begin >= r.begin
                        and _beter(soort, b.prijs, r.gemiddeld(*r.dag(b.begin)), HOOG)):
                    rij[i] = replace(b, hoog=True)
        super()._net(r, nu)

    def _vergeet_golf(self) -> None:
        self._punten, self._kant, self._verder, self._laag, self._hoog = [], 0, None, None, None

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
            if any(b.keus == 3 and b.begin < p.eind and b.eind > p.begin for b in rij):
                continue                                 # hier ligt al een blok van het vangnet
            tweede = any(b.keus == 1 and begin <= b.begin < eind for b in rij) or any(
                q.soort == p.soort and q is not p and nu <= q.begin and begin <= q.begin < eind
                and (_beter(p.soort, q.prijs, p.prijs) or (q.prijs == p.prijs and q.begin < p.begin)) for q in punten)
            kandidaten.append(replace(p, keus=2 if tweede else 1))
        nieuw: list[Blok] = []
        for p in sorted(kandidaten, key=lambda p: (p.keus, p.begin)):
            # raken een top en een dal elkaar, dan het beste vrije moment er vlak naast
            mijd = self.blokken[GROEN][-8:] + self.blokken[ROOD][-8:] + nieuw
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
        b = r.beste(nu, h, self.duur, soort, self.blokken[GROEN][-8:] + self.blokken[ROOD][-8:])
        if b and _beter(soort, b.prijs, r.gemiddeld(*r.dag(b.begin))):
            self._bewaar(replace(b, keus=2, gekozen=nu, reserve=True))

    # ---- bewaren ----
    def naar_dict(self) -> dict[str, Any]:
        def paar(x: tuple[Blok, Blok] | None) -> Any:
            return [asdict(b) for b in x] if x else None
        return {**super().naar_dict(), "punten": [asdict(b) for b in self._punten], "kant": self._kant,
                "verder": self._verder, "nr": self._nr, "laag": paar(self._laag), "hoog": paar(self._hoog)}

    def lees(self, d: dict[str, Any]) -> None:
        def paar(x: Any) -> tuple[Blok, Blok] | None:
            return (Blok(**x[0]), Blok(**x[1])) if x else None
        punten, laag, hoog = [Blok(**x) for x in d["punten"]], paar(d["laag"]), paar(d["hoog"])
        self._kant, self._verder, self._nr = int(d["kant"]), d["verder"], int(d["nr"])
        self._punten, self._laag, self._hoog = punten, laag, hoog
        super().lees(d)


# keuze van de klant (optie block_rule) -> planner; de eerste is de standaard
REGELS: dict[str, type[Planner]] = {"golf": GolfPlanner, "speling": SpelingPlanner, "kalenderdag": KalenderdagPlanner}
