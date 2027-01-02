"""Nul op de meter met één of meer thuisbatterijen. Alleen rekenen, geen Home Assistant.

Elke paar seconden: hoeveel vraagt het huis zonder de batterijen, en welke batterij doet wat? Tekens overal: positief is
ontladen (naar het huis), negatief is laden. Het net is positief bij inkoop.

Twee batterijen werken in tegenfase. De grootste houdt één richting vast, de andere vangt het korte heen en weer op. Zo
schakelt de grote niet steeds om. Pas als het de andere kant op blijft gaan, draait de grote ook. Ze werken nooit tegen
elkaar in, en er gaat nooit bewust stroom uit een batterij naar het net.

Een batterij kan een korte piek niet bijhouden: hij is pas op vermogen als de piek voorbij is. Daarom kijken we terug.
Gewoon telt de laagste vraag van de laatste minuut, zodat er zo min mogelijk naar het net gaat en een korte piek voorbijgaat.
Is stroom nu duur, dan telt de middelste vraag en mikken we lager: wat langer duurt volgt hij, en soms gaat er iets terug.
Naar beneden volgt hij dan al na een paar seconden: ontladen stopt een batterij snel, en zo gaat er weinig naar het net.
Een kookplaat of magnetron die steeds aan en uit gaat is niet te volgen. Dan telt ook in dure uren de laagste vraag.
Hoeveel dat mag worden is begrensd, want de batterij is er voor het huis.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

NOM, BEWAREN, LADEN = "nom", "bewaren", "laden"        # wat er mag: beide kanten op, niets afgeven, vol uit het net

DOEL_ONTLADEN, DOEL_LADEN = 50, 0                      # W op de meter; gewoon: liever wat inkoop dan iets terug
DUUR_ONTLADEN, DUUR_LADEN = 0, -30                     # W op de meter; duur: liever iets terug dan inkoop
BEGIN = 100                                            # W; pas bij zoveel inkoop of verkoop beginnen
MARGE = 25                                             # W; dichter bij het doel niet bijstellen
DICHTBIJ = 100                                         # W; zo dicht bij het doel doet hij per ronde de helft
TERUGKIJK = 60                                         # s; gewoon: de laagste vraag van zo lang telt
TERUGKIJK_DUUR = 30                                    # s; duur: de middelste vraag van zo lang telt
OMLAAG_DUUR = 6                                        # s; duur: is er al twee metingen minder vraag (of minder zon over), dan meteen terug
GOLF_KIJK, GOLF_KEER, GOLF = 90, 2, 300                # s, keer en W; duur: zakt de vraag zo vaak, dan telt de laagste
TERUG_MAX, TERUG_PER_UUR = 100, 200                    # Wh; meer batterijstroom naar het net, dan weer gewoon regelen
KLEINST = 25                                           # W; minder is stoppen
BEGIN_NA = 8                                           # s; zo lang moet het duren voor een batterij begint
SLUIMER, SLUIMER_LANG = 30, 90                          # W, en hoeveel s een batterij zo klaar blijft staan voor hij stopt
DRAAI_NA = 60                                          # s; zo lang kan niemand helpen, dan draait de grote om
DRAAI_NA_DEELS = 180                                   # s; de andere helpt al, maar het is niet genoeg
RUST = 60                                              # s; zo lang blijft een batterij minstens in zijn richting
NET_MAX = 5000                                         # W inkoop waar we bij laden uit het net onder blijven, tenzij anders ingesteld
RUIMTE_KIJK = 20                                       # s; bij laden uit het net telt de hoogste vraag van zo lang
ERBIJ, WEER_NA = 300, 120                              # W ruimte voor een batterij (weer) gaat laden, en s na het stoppen
TEKORT, TEKORT_NA = 75, 20                             # W minder dan gevraagd, en zoveel s, dan kan de batterij nu niet meer
SPELING = 2                                            # %; leeg of vol, dan pas weer meedoen als er zoveel bij of af is


@dataclass(frozen=True)
class Toestel:
    id: str
    inhoud: float                                      # kWh
    laden: int                                         # W
    ontladen: int                                      # W
    onder: float                                       # %
    boven: float                                       # %


@dataclass(frozen=True)
class Meting:
    soc: float                                         # %
    vermogen: float                                    # W, zoals de batterij het zelf meet


@dataclass(frozen=True)
class Fasen:
    """Laden uit het net met een grens per fase in plaats van op het totaal."""

    net: Mapping[str, float]                           # W per fase op de meter, positief is inkoop
    van: Mapping[str, str]                             # batterij -> fase
    grens: float                                       # W inkoop per fase


@dataclass
class _Stand:
    zet: int = 0                                       # W dat we vragen
    richting: int = 0                                  # 1 ontladen, -1 laden, 0 nog niets gedaan
    sinds: float = float("-inf")                       # laatste keer omgedraaid
    gestopt: float = float("-inf")                     # laatste keer dat hij stopte met laden uit het net
    leeg: bool = False
    vol: bool = False
    kan: float = float("inf")                          # W; zoveel haalt hij nu echt, een warme of bijna lege batterij levert minder
    te_weinig_sinds: float | None = None


def _dalingen(vragen: Sequence[float]) -> int:
    """Hoe vaak de vraag flink zakte. Hij telt pas opnieuw als de vraag daarna weer flink omhoog ging."""
    keer, top, dal, laag = 0, vragen[0], vragen[0], False
    for v in vragen:
        if laag:
            dal = min(dal, v)
            if v > dal + GOLF:
                laag, top = False, v
        else:
            top = max(top, v)
            if v < top - GOLF:
                laag, dal, keer = True, v, keer + 1
    return keer


@dataclass
class NulRegeling:
    toestellen: Sequence[Toestel]
    _s: dict[str, _Stand] = field(default_factory=dict)
    _hoofd: int = 0                                    # richting van de grootste
    _vraag_sinds: dict[int, float] = field(default_factory=dict)
    _tekort_sinds: float | None = None
    _sluimert_sinds: float | None = None               # er is even niets te doen, één batterij blijft klaar staan
    _was: deque[tuple[float, dict[str, float]]] = field(default_factory=lambda: deque(maxlen=60))    # (tijd, vermogen per batterij)
    _per_fase: deque[tuple[float, dict[str, float]]] = field(default_factory=lambda: deque(maxlen=30))   # vraag van het huis per fase
    _vragen: deque[tuple[float, float]] = field(default_factory=lambda: deque(maxlen=30))   # (tijd, vraag van het huis)
    _terug: float = 0                                  # Wh uit de batterijen naar het net, loopt langzaam weer leeg
    _te_veel: bool = False
    _was_klaar: bool = False                           # bij laden uit het net: ze zijn allemaal al zover als gevraagd
    _vorige: float | None = None

    def __post_init__(self) -> None:
        self.toestellen = sorted(self.toestellen, key=lambda t: -t.inhoud)
        self._s = {t.id: _Stand() for t in self.toestellen}

    @property
    def hoofdrichting(self) -> int:
        return self._hoofd

    def stil(self) -> dict[str, int]:
        """Alles op nul: de meter of alle batterijen zijn weg, of we stoppen."""
        for s in self._s.values():
            s.zet = 0
        self._vraag_sinds.clear()
        self._tekort_sinds = self._sluimert_sinds = None
        return {t.id: 0 for t in self.toestellen}

    def stap(self, nu: float, net: float, metingen: Mapping[str, Meting], mag: str = NOM, doel: float = 100,
             leeftijd: float = 0, duur: bool = False, net_max: float = NET_MAX,
             fasen: Fasen | None = None) -> dict[str, int]:
        """Wat elke bereikbare batterij moet doen. nu in seconden, net in W, doel in % (alleen bij laden uit het net).

        leeftijd: hoeveel seconden geleden de meter dit mat. Een batterij is dan alweer verder, dus tellen we op wat hij
        toen deed. Zonder dat gaat de regeling slingeren bij een meter die maar af en toe iets meldt.
        duur: stroom is nu duurder dan gemiddeld. net_max: W inkoop waar laden uit het net onder blijft.
        fasen: is van elke batterij de fase bekend, dan geldt de grens per fase en telt net_max niet.
        """
        mee = [t for t in self.toestellen if t.id in metingen]
        for t in self.toestellen:
            if t.id not in metingen:
                self._s[t.id].zet = 0
        for t in mee:
            self._grenzen(t, metingen[t.id].soc)
            self._haalt(nu, self._s[t.id], metingen[t.id].vermogen)
        self._was.append((nu, {t.id: metingen[t.id].vermogen for t in mee}))
        per_accu = min(self._was, key=lambda x: abs(x[0] - (nu - leeftijd)))[1]
        toen = sum(per_accu.values())
        vraag = net + toen                                               # wat het huis vraagt zonder deze batterijen
        self._vragen.append((nu, vraag))
        if fasen:
            self._per_fase.append((nu, {f: w + sum(v for i, v in per_accu.items() if fasen.van[i] == f) for f, w in fasen.net.items()}))
        self._tel_terug(nu, min(max(0.0, -net), max(0.0, toen)))
        klaar = mag == LADEN and all(self._s[t.id].vol or metingen[t.id].soc >= doel for t in mee)
        if mag == LADEN and not (klaar and self._was_klaar):
            self._vraag_sinds.clear()
            self._tekort_sinds = self._sluimert_sinds = None
            uit = self._uit_het_net(nu, mee, metingen, doel, net_max, fasen)
        elif klaar:                                                      # genoeg uit het net, maar zon die over is gaat er altijd in
            uit = self._nul(nu, mee, vraag, BEWAREN, duur and not self._te_veel)
        else:
            uit = self._nul(nu, mee, vraag, mag, duur and not self._te_veel)
        self._was_klaar = klaar
        for t in mee:
            s, w = self._s[t.id], uit.get(t.id, 0)
            r = (w > 0) - (w < 0)
            if r and r != s.richting:
                s.richting, s.sinds, s.kan = r, nu, float("inf")
            s.zet = w
        return {t.id: self._s[t.id].zet for t in mee}

    def _tel_terug(self, nu: float, watt: float) -> None:
        uren = 0.0 if self._vorige is None else min(30.0, nu - self._vorige) / 3600
        self._vorige = nu
        self._terug = max(0.0, self._terug + (watt - TERUG_PER_UUR) * uren)
        self._te_veel = self._terug > (TERUG_MAX / 2 if self._te_veel else TERUG_MAX)

    def _haalt(self, nu: float, s: _Stand, vermogen: float) -> None:
        """Levert (of laadt) een batterij langere tijd minder dan we vragen, dan rekenen we met wat hij echt doet. We blijven
        hem het hele vermogen vragen, zodat we meteen zien dat hij weer meer kan."""
        echt = max(0.0, vermogen if s.zet > 0 else -vermogen)
        if s.zet and echt > s.kan + TEKORT:
            s.kan = float("inf")
        if abs(s.zet) - echt < TEKORT:
            s.te_weinig_sinds = None
        elif s.te_weinig_sinds is None:
            s.te_weinig_sinds = nu
        elif nu - s.te_weinig_sinds >= TEKORT_NA:
            s.kan = echt

    def _grenzen(self, t: Toestel, soc: float) -> None:
        s = self._s[t.id]
        s.leeg = soc <= t.onder or (s.leeg and soc < t.onder + SPELING)
        s.vol = soc >= t.boven or (s.vol and soc > t.boven - SPELING)

    # ---- laden uit het net ----
    def _uit_het_net(self, nu: float, mee: list[Toestel], metingen: Mapping[str, Meting], doel: float, net_max: float,
                     fasen: Fasen | None) -> dict[str, int]:
        """De grootste krijgt de ruimte het eerst. Minder kan meteen, meer pas als de ruimte er even is, en een batterij die
        moest stoppen wacht even. Anders schakelt een kleine batterij steeds aan en uit."""
        if fasen:
            kort = [f for t, f in self._per_fase if nu - t <= RUIMTE_KIJK]
            ruimte = {f: max(0.0, fasen.grens - max(x[f] for x in kort if f in x)) for f in fasen.net}
        else:
            ruimte = {"": max(0.0, net_max - max(v for t, v in self._vragen if nu - t <= RUIMTE_KIJK))}
        uit = {}
        for t in mee:
            if self._s[t.id].vol or metingen[t.id].soc >= doel:
                continue
            f = fasen.van[t.id] if fasen else ""
            s, w = self._s[t.id], int(min(t.laden, ruimte[f]) // 50 * 50)
            if s.zet >= 0 and (w < min(ERBIJ, t.laden // 50 * 50) or nu - s.gestopt < WEER_NA):
                continue
            if w:
                uit[t.id] = -w
                ruimte[f] -= w
            else:
                s.gestopt = nu
        return uit

    # ---- nul op de meter ----
    def _nul(self, nu: float, mee: list[Toestel], vraag: float, mag: str, duur: bool) -> dict[str, int]:
        bezig = sum(max(-s.kan, min(s.kan, s.zet)) for s in (self._s[t.id] for t in mee))
        laatst = sorted(v for t, v in self._vragen if nu - t <= (TERUGKIJK_DUUR if duur else TERUGKIJK))
        vraag = laatst[len(laatst) // 2 if duur else 0]
        if duur:
            golf = [v for t, v in self._vragen if nu - t <= GOLF_KIJK]
            snel = max(v for t, v in self._vragen if nu - t <= OMLAAG_DUUR)
            vraag = min(golf) if _dalingen(golf) >= GOLF_KEER else min(vraag, snel)
            if bezig < 0 and vraag < 0:                                  # laadt op zon en er gaat iets aan: niet duur uit het net verder laden
                vraag = max(vraag, min(0.0, min(v for t, v in self._vragen if nu - t <= OMLAAG_DUUR)))
        ontladen, laden = (DUUR_ONTLADEN, DUUR_LADEN) if duur else (DOEL_ONTLADEN, DOEL_LADEN)
        kant = 1 if vraag > ontladen else -1 if vraag < laden else 0
        nodig = vraag - ontladen if kant > 0 else laden - vraag if kant < 0 else 0.0
        if (bezig > 0) - (bezig < 0) != kant:                            # beginnen of omdraaien: even aankijken
            for andere in (1, -1):
                if andere != kant:
                    self._vraag_sinds.pop(andere, None)
            if not kant or abs(vraag) < BEGIN or nu - self._vraag_sinds.setdefault(kant, nu) < BEGIN_NA or bezig:
                return self._even_niets(nu, mee, mag)
        if bezig * kant > 0 and abs(nodig - abs(bezig)) <= MARGE and not self._klopt_niet(mee, mag):
            return {t.id: self._s[t.id].zet for t in mee}                # goed genoeg, niet blijven bijstellen
        if nodig < KLEINST or (kant > 0 and mag == BEWAREN):
            self._tekort_sinds = None
            return self._even_niets(nu, mee, mag)
        self._sluimert_sinds = None
        verschil = nodig - abs(bezig)
        if bezig * kant > 0 and MARGE < abs(verschil) <= DICHTBIJ and not self._klopt_niet(mee, mag):
            nodig = abs(bezig) + verschil / 2                        # dichtbij: rustig ernaartoe schuiven
        return self._verdeel(nu, mee, kant, nodig)

    def _even_niets(self, nu: float, mee: list[Toestel], mag: str) -> dict[str, int]:
        """Een wolk, of een droger die even uit is: niet meteen stoppen en weer starten. De batterij die het meeste deed blijft
        op een laag pitje klaar staan. Dat spaart de schakelaars, en als het verder gaat is hij er meteen weer bij."""
        bezig = [t for t in mee if self._s[t.id].zet]
        if not bezig or self._klopt_niet(mee, mag):
            self._sluimert_sinds = None
            return {}
        if self._sluimert_sinds is None:
            self._sluimert_sinds = nu
        if nu - self._sluimert_sinds >= SLUIMER_LANG:
            return {}
        t = max(bezig, key=lambda t: abs(self._s[t.id].zet))
        return {t.id: SLUIMER if self._s[t.id].zet > 0 else -SLUIMER}

    def _klopt_niet(self, mee: list[Toestel], mag: str) -> bool:
        """Een batterij doet iets wat niet meer mag: leeg, vol, of er mag niets meer uit."""
        return any((z := self._s[t.id].zet) > 0 and (self._s[t.id].leeg or mag == BEWAREN) or z < 0 and self._s[t.id].vol for t in mee)

    def _verdeel(self, nu: float, mee: list[Toestel], kant: int, nodig: float) -> dict[str, int]:
        kan = [t for t in mee if not (self._s[t.id].leeg if kant > 0 else self._s[t.id].vol)]
        groot = self.toestellen[0]
        self._hoofd = self._hoofd or kant
        anderen = [t for t in kan if t is not groot]
        if groot in kan and self._hoofd != kant:
            over = nodig - sum(self._cap(t, kant) for t in anderen)
            if over < BEGIN:
                self._tekort_sinds = None
            else:
                if self._tekort_sinds is None:
                    self._tekort_sinds = nu
                if nu - self._tekort_sinds >= (DRAAI_NA_DEELS if anderen else DRAAI_NA):
                    self._hoofd, self._tekort_sinds = kant, None
        else:
            self._tekort_sinds = None
        volgorde = [groot, *anderen] if groot in kan and self._hoofd == kant else anderen
        uit: dict[str, int] = {}
        for t in volgorde:
            s = self._s[t.id]
            if s.richting == -kant and nu - s.sinds < RUST and t is not groot and len(volgorde) > 1:
                continue                                                 # net nog andersom, en een ander kan het
            # een tweede batterij pas erbij als het de moeite waard is
            if nodig < (KLEINST if s.zet * kant > 0 or not uit else BEGIN):
                break
            w = int(min(nodig, t.ontladen if kant > 0 else t.laden))
            uit[t.id] = kant * w
            nodig -= min(w, s.kan)
        return uit

    def _cap(self, t: Toestel, kant: int) -> float:
        s, w = self._s[t.id], t.ontladen if kant > 0 else t.laden
        return min(w, s.kan) if s.richting == kant else w
