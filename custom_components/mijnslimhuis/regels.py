"""Slimme regels: wat moet een apparaat nu doen, en waarom? Alleen rekenen, geen Home Assistant.

Eén lijst voor alles wat stroom verbruikt. Van boven naar beneden, de eerste die past geldt:

    1. Stroom gebruiken levert geld op (inkoop onder nul)     aan
    2. Rood blok: stroom is duur                              uit
    3. Groen blok: stroom is goedkoop                         aan
    4. Genoeg eigen zon over                                  aan    (alleen als er een vermogen is ingevuld)
    5. Auto die 's ochtends klaar moet zijn: beste nachturen  aan    (ook als de prijzen van die nacht ontbreken)
    6. Al lang geen groen en er is ook niets bekend           aan    (de blokken komen elke 30 uur, dus dit is voor storingen)
    7. Anders: "uit bij rood" staat aan, "aan bij groen" wacht

Zonder prijzen staat alles gewoon aan. Vaatwasser, verwarming, zonnepanelen, batterij en seintje hebben hun eigen
korte regel hieronder. Schakelen doet regelaar.py, via koppelen.py.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, tzinfo

# ---- wat een apparaat kan doen ----
AAN, UIT = "aan", "uit"                                # verbruikers, en het seintje
HOGER, LAGER, NORMAAL = "hoger", "lager", "normaal"    # verwarming; normaal ook voor zon en batterij
BEPERKT, LADEN = "beperkt", "laden"                    # zonnepanelen, batterij
STANDEN = (AAN, UIT, HOGER, LAGER, NORMAAL, BEPERKT, LADEN)

# ---- soorten apparaten ----
BOILER, AUTO, APPARAAT = "boiler", "auto", "apparaat"
WARMTE, ZON, BATTERIJ, SEINTJE = "warmte", "zon", "batterij", "seintje"
VAATWASSER = "vaatwasser"
VERBRUIKERS = (BOILER, AUTO, APPARAAT)
SOORTEN = (BOILER, AUTO, VAATWASSER, WARMTE, ZON, BATTERIJ, SEINTJE, APPARAAT)
MET_BLOKKEN = (*VERBRUIKERS, VAATWASSER, WARMTE, SEINTJE)  # deze volgen de groene en rode blokken

BEHALVE_ROOD, ALLEEN_GROEN = "behalve_rood", "alleen_groen"

UREN_STANDAARD = {BOILER: 3, AUTO: 4, APPARAAT: 3, WARMTE: 2, SEINTJE: 3, VAATWASSER: 3}
NU_AAN = {BOILER: timedelta(hours=3), AUTO: timedelta(hours=12), APPARAAT: timedelta(hours=3)}
KLAAR_NIET = "niet"

# ---- grenzen ----
LANG_GEEN_GROEN = timedelta(hours=20)                  # zo lang na het vorige groene blok ...
GROEN_KOMT = timedelta(hours=12)                       # ... en geen nieuw blok binnen deze tijd: gewoon aan
AFMAKEN_DUURDER = 0.03                                 # warm water: zoveel EUR/kWh mag afmaken duurder zijn dan straks bij groen
AFMAKEN_VOOR = timedelta(hours=12)                     # ... en alleen als groen binnen deze tijd begint
AFMAKEN_DUURT = timedelta(hours=1)                     # ... en het zo lang niet rood, hoog of duur wordt: zo lang is hij ongeveer bezig
HOOG = 0.05                                            # vanaf 5% boven het gemiddelde heet de prijs hoog, vanaf 12% duur
NOG_STARTEN = timedelta(minutes=30)                    # vaatwasser: niet meer beginnen als groen bijna voorbij is
NACHT_VANAF = time(18)                                 # vanaf dan zoeken we de nachturen voor de auto
ZON_AAN_NA = timedelta(minutes=5)                      # zoveel minuten achter elkaar zon over, dan pas aan
ZON_UIT_NA = timedelta(minutes=10)
ZON_BLIJF = 0.5                                        # blijft aan zolang de helft van het vermogen uit eigen zon komt
PANELEN_NA = timedelta(minutes=5)
PANELEN_TERUG = 0.7                                    # pas terug als uit laten duidelijk niet meer loont
EXPORT_MIN = 100                                       # W; minder verkoop is ruis
BATTERIJ_VOL = 95                                      # %
OPNIEUW_METEN = timedelta(hours=1)
SEINTJE_VAN, SEINTJE_TOT, SEINTJE_AVOND = time(7), time(22), time(20)


@dataclass(frozen=True)
class Blokje:
    """Een groen of rood blok."""

    begin: datetime
    eind: datetime

    def loopt(self, nu: datetime) -> bool:
        return self.begin <= nu < self.eind


@dataclass(frozen=True)
class Prijs:
    """Prijs van een uur of kwartier, EUR/kWh zoals de klant hem betaalt en krijgt."""

    begin: datetime
    eind: datetime
    inkoop: float
    verkoop: float


@dataclass(frozen=True)
class Beeld:
    """Alles wat een regel mag weten."""

    nu: datetime
    zone: tzinfo
    prijzen: tuple[Prijs, ...] = ()
    groen: tuple[Blokje, ...] = ()                     # vaste blokken, ook die van de afgelopen twee dagen
    rood: tuple[Blokje, ...] = ()
    verwacht: tuple[Blokje, ...] = ()                  # groen dat waarschijnlijk komt maar nog niet vastligt
    net: float | None = None                           # W, positief = inkoop
    batterij: float | None = None                      # W, positief = ontladen
    zon: float | None = None                           # W
    laadniveau: float | None = None                    # %

    def prijs(self) -> Prijs | None:
        return next((p for p in self.prijzen if p.begin <= self.nu < p.eind), None)

    def tijd(self, t: datetime) -> str:
        """'20:00', of 'morgen 03:00' als het niet vandaag is. Middernacht hoort bij de dag die eindigt."""
        lokaal, hier = t.astimezone(self.zone), self.nu.astimezone(self.zone)
        if lokaal.time() == time(0) and (lokaal.date() - hier.date()).days == 1:
            return "24:00"
        dagen = (lokaal.date() - hier.date()).days
        uur = lokaal.strftime("%H:%M")
        return uur if dagen <= 0 else f"morgen {uur}" if dagen == 1 else f"overmorgen {uur}"

    def om(self, t: datetime) -> str:
        """'om 20:00' of 'morgen om 03:00'."""
        dag, _, uur = self.tijd(t).rpartition(" ")
        return f"{dag} om {uur}".strip()


@dataclass(frozen=True)
class Besluit:
    """Wat het apparaat moet doen. reden is een vast woord (voor tests en het dashboard), tekst is voor de klant."""

    stand: str
    reden: str
    tekst: str
    tot: datetime | None = None
    wacht: timedelta = field(default=timedelta())      # pas doen als dit besluit zo lang achter elkaar klopt


def _loopt(blokken: Iterable[Blokje], nu: datetime) -> Blokje | None:
    """Het blok van nu. Sluit er meteen nog een op aan (een paar keer per jaar), dan zijn ze samen één blok."""
    begin = eind = None
    for b in sorted(blokken, key=lambda x: x.begin):
        if eind is None or b.begin > eind:
            if eind is not None and nu < eind:
                break
            begin, eind = b.begin, b.eind
        else:
            eind = max(eind, b.eind)
    return Blokje(begin, eind) if begin is not None and begin <= nu < eind else None


def _onder_nul_tot(b: Beeld, wat: str) -> datetime:
    """Einde van de aaneengesloten periode onder nul waar we nu in zitten."""
    eind = b.nu
    for p in b.prijzen:
        if p.eind <= b.nu:
            continue
        if p.begin > eind or getattr(p, wat) >= 0:
            break
        eind = p.eind
    return eind


def _inkoop_onder_nul(b: Beeld, stand: str, tekst: str) -> Besluit | None:
    p = b.prijs()
    if p is None or p.inkoop >= 0:
        return None
    tot = _onder_nul_tot(b, "inkoop")
    return Besluit(stand, "inkoop_negatief", f"Stroom gebruiken levert nu geld op, tot {b.tijd(tot)}. {tekst}".strip(), tot)


# ---- verbruikers: boiler, auto, ander apparaat ----

def _nacht(b: Beeld, klaar_om: str) -> tuple[datetime, datetime]:
    """De nacht (vanaf 18:00) voor de eerstvolgende keer dat de auto klaar moet zijn."""
    klaar_tijd, lokaal = time.fromisoformat(klaar_om), b.nu.astimezone(b.zone)
    dag = lokaal.date() + timedelta(days=0 if lokaal.time() < klaar_tijd else 1)
    return (datetime.combine(dag - timedelta(days=1), NACHT_VANAF, b.zone), datetime.combine(dag, klaar_tijd, b.zone))


def nachtblok(b: Beeld, klaar_om: str, uren: int) -> Blokje | None:
    """De goedkoopste aaneengesloten uren tussen 18:00 en het tijdstip waarop de auto klaar moet zijn.

    Ligt er al een groen blok helemaal in die nacht, dan is dat het. De prijzen van de hele nacht moeten bekend
    zijn; dat is al zo vanaf 13:00, dus de keuze verspringt 's nachts niet meer."""
    if klaar_om == KLAAR_NIET:
        return None
    van, klaar = _nacht(b, klaar_om)
    for g in b.groen:
        if g.begin >= van and g.eind <= klaar:
            return g
    nacht = [p for p in b.prijzen if p.begin >= van and p.eind <= klaar]
    if not nacht or nacht[0].begin != van or nacht[-1].eind != klaar:
        return None
    beste: tuple[float, Blokje] | None = None
    for mijd_rood in (True, False):
        for i, eerste in enumerate(nacht):
            eind = eerste.begin + timedelta(hours=uren)
            deel = [p for p in nacht[i:] if p.eind <= eind]
            if not deel or deel[-1].eind != eind:
                break
            if mijd_rood and any(r.begin < eind and r.eind > eerste.begin for r in b.rood):
                continue
            som = sum(p.inkoop * (p.eind - p.begin).total_seconds() for p in deel)
            if beste is None or som < beste[0] - 1e-9:
                beste = (som, Blokje(eerste.begin, eind))
        if beste:
            break
    return beste[1] if beste else None


def lang_geen_groen(b: Beeld) -> bool:
    """Al 20 uur geen groen blok gehad, en er komt er ook geen binnen 12 uur. De blokken zelf komen minstens elke
    30 uur, dus dit gebeurt alleen als prijzen te laat zijn."""
    vorige = max((g.eind for g in b.groen if g.eind <= b.nu), default=None)
    if vorige is not None and b.nu - vorige < LANG_GEEN_GROEN:
        return False
    return not any(b.nu < g.begin <= b.nu + GROEN_KOMT for g in (*b.groen, *b.verwacht))


def verbruiker(b: Beeld, wanneer: str, uren: int, klaar_om: str = KLAAR_NIET, zon_over: bool = False) -> Besluit:
    if b.prijs() is None:
        return Besluit(AAN, "geen_prijs", "Er zijn nu geen prijzen, dus alles staat gewoon aan.")
    if besluit := _inkoop_onder_nul(b, AAN, ""):
        return besluit
    if r := _loopt(b.rood, b.nu):
        return Besluit(UIT, "rood", f"Stroom is nu duur, tot {b.tijd(r.eind)}.", r.eind)
    if g := _loopt(b.groen, b.nu):
        return Besluit(AAN, "groen", f"Stroom is nu goedkoop, tot {b.tijd(g.eind)}.", g.eind)
    if wanneer == BEHALVE_ROOD:
        r = next((x for x in sorted(b.rood, key=lambda x: x.begin) if x.begin > b.nu), None)
        return Besluit(AAN, "gewoon", f"Gewoon aan. Gaat {b.om(r.begin)} uit, dan is stroom duur." if r
                       else "Gewoon aan.", r.begin if r else None)
    if zon_over:
        return Besluit(AAN, "zon", "Draait op eigen zon.")
    nacht = nachtblok(b, klaar_om, uren)
    if nacht and nacht.loopt(b.nu):
        return Besluit(AAN, "nacht", f"De goedkoopste uren voor {klaar_om}, tot {b.tijd(nacht.eind)}.", nacht.eind)
    if klaar_om != KLAAR_NIET and nacht is None and _nacht(b, klaar_om)[0] <= b.nu:
        return Besluit(AAN, "nacht_onbekend", "Niet alle prijzen van vannacht zijn bekend, dus hij mag gewoon aan.")
    if klaar_om == KLAAR_NIET and lang_geen_groen(b):
        return Besluit(AAN, "vlak", "Er komt voorlopig geen goedkoop blok, dus hij mag gewoon aan.")
    komt = [(x.begin, "") for x in b.groen if x.begin > b.nu]
    if nacht and nacht.begin > b.nu:
        komt.append((nacht.begin, ""))
    if not komt:
        komt = [(x.begin, "waarschijnlijk ") for x in b.verwacht if x.begin > b.nu]
    if not komt:
        return Besluit(UIT, "wacht", "Wacht op goedkope stroom.")
    begin, misschien = min(komt)
    return Besluit(UIT, "wacht", f"Wacht op goedkope stroom, {misschien}vanaf {b.tijd(begin)}.", begin)


# ---- vaatwasser ----

NIET_KLAAR = {
    "remote_uit": "Ruim hem in, druk op Remote Start en doe de deur dicht.",
    "remote_opnieuw": "Remote Start stond al aan. Druk hem uit en weer aan als er een nieuwe vaat in zit.",
    "deur_open": "De deur staat nog open.",
    "onbekend": "De vaatwasser is nu niet bereikbaar.",
    # klaarzetten met de knop, Remote Start staat altijd aan
    "niet_klaargezet": "Zit de vaat erin, met een blokje? Druk dan op Zet klaar.",
    "doe_deur_dicht": "Klaargezet, maar de deur staat nog open.",
    "remote_moet_aan": "Klaargezet, maar Start op afstand staat uit. Zet dat aan op de vaatwasser.",
}


def vaatwasser(b: Beeld, niet_klaar: str | None = None, bezig: bool = False, niet_voor: datetime | None = None) -> Besluit:
    """Eén keer starten zodra er een groen blok is. Alleen als hij klaargezet is (niet_klaar = waarom nog niet), en
    een lopend programma laten we altijd met rust. Komt er geen groen blok, dan blijft hij wachten. niet_voor: de
    bewoner wil hem pas in een blok vanaf dan, of deze vaat helemaal niet vanzelf (datetime.max)."""
    if bezig:
        return Besluit(AAN, "bezig", "Hij is bezig.")
    if niet_klaar:
        return Besluit(UIT, niet_klaar, NIET_KLAAR[niet_klaar])
    if niet_voor and niet_voor.year == datetime.max.year:
        return Besluit(UIT, "overgeslagen", "Klaargezet, maar start deze keer niet vanzelf. Dat koos iemand op het scherm.")
    if b.prijs() is None:
        return Besluit(UIT, "geen_prijs", "Klaargezet, maar er zijn nu geen prijzen. Start hem zelf als je niet wilt wachten.")
    if niet_voor and b.nu < niet_voor:
        b = replace(b, groen=tuple(x for x in b.groen if x.begin >= niet_voor), verwacht=tuple(x for x in b.verwacht if x.begin >= niet_voor))
    elif besluit := _inkoop_onder_nul(b, AAN, ""):
        return besluit
    if (g := _loopt(b.groen, b.nu)) and g.eind - b.nu >= min(NOG_STARTEN, (g.eind - g.begin) / 2):
        return Besluit(AAN, "groen", f"Stroom is nu goedkoop, tot {b.tijd(g.eind)}.", g.eind)
    vast = [x.begin for x in b.groen if x.begin > b.nu]
    straks = vast or [x.begin for x in b.verwacht if x.begin > b.nu]
    if not straks:
        return Besluit(UIT, "wacht", "Klaargezet. Wacht op het volgende groene blok, dat is nog niet bekend.")
    return Besluit(UIT, "wacht", f"Klaargezet. Start {'' if vast else 'waarschijnlijk '}{b.om(min(straks))}, "
                                 "in het groene blok.", min(straks))


# ---- verwarming, airco, warm water ----

def is_verschil(waarden: Iterable[float]) -> bool:
    """Zijn dit graden erbij of eraf, zoals 0,5 en -1 bij een groep thermostaten, en geen temperaturen? Niemand stookt op
    10 graden of lager, dus aan de getallen zelf is dat te zien."""
    return all(abs(w) <= 10 for w in waarden)


def graden(waarde: float, doel: dict[str, float]) -> str:
    """58 °C, of bij een verschil +0,5 °C. doel = alle drie de waarden."""
    plus = "+" if waarde > 0 and is_verschil(doel.values()) else ""
    return f"{plus}{waarde:g} °C".replace(".", ",").replace("-", "−")


def is_hoog(b: Beeld, p: Prijs) -> bool:
    """Heet deze prijs "hoog" of "duur"? Zelfde grens als de vijf niveaus op Stroomprijzen (level in msh-common.js):
    vergeleken met het gemiddelde van alle bekende prijzen van vandaag en morgen."""
    vandaag = b.nu.astimezone(b.zone).date()
    bekend = [x.inkoop for x in b.prijzen if x.begin.astimezone(b.zone).date() >= vandaag]
    midden = sum(bekend) / len(bekend) if bekend else p.inkoop
    return (p.inkoop - midden) / max(abs(midden), 0.10) >= HOOG


def kan_afmaken(b: Beeld) -> bool:
    """De warmtepomp begon zelf aan het warme water. Is stroom nu bijna net zo goedkoop als in het volgende groene blok,
    dan is één keer doorwarmen beter dan nu stoppen en straks opnieuw beginnen. Over een jaar echte prijzen scheelt dat
    ongeveer 1 op de 10 starts, voor een paar euro. Altijd doorwarmen zou zo'n 35 euro kosten."""
    p, g = b.prijs(), min((x for x in b.groen if x.begin > b.nu), key=lambda x: x.begin, default=None)
    if p is None or g is None or g.begin - b.nu > AFMAKEN_VOOR or any(b.nu < x.begin < b.nu + AFMAKEN_DUURT for x in b.rood):
        return False
    if any(is_hoog(b, x) for x in b.prijzen if x.eind > b.nu and x.begin < b.nu + AFMAKEN_DUURT):
        return False
    straks = gemiddeld(b, g)
    return straks is not None and p.inkoop - straks <= AFMAKEN_DUURDER


def gemiddeld(b: Beeld, g: Blokje) -> float | None:
    """Gemiddelde inkoop in een blok, EUR/kWh."""
    p = [x.inkoop for x in b.prijzen if g.begin <= x.begin < g.eind]
    return sum(p) / len(p) if p else None


def mag_inhalen(b: Beeld, groen: float) -> bool:
    """Verwarming die moest wachten op het warme water: is stroom na het groene blok nog ongeveer zo goedkoop? groen =
    de gemiddelde prijs van dat blok. Over 15 maanden echte prijzen is zo ruim 80% van de gemiste tijd in te halen, voor
    gemiddeld 0,6 ct per kWh meer."""
    p = b.prijs()
    return p is not None and p.inkoop - groen <= AFMAKEN_DUURDER and not is_hoog(b, p) and not _loopt(b.rood, b.nu)


def warmte(b: Beeld, doel: dict[str, float] | None = None, afmaken: bool = False, *, wacht: bool = False,
           inhalen: datetime | None = None) -> Besluit:
    """doel = de temperatuur per stand als de bewoner die zelf invult (warm water). Zonder doel is het een
    thermostaat, die een beetje hoger of lager gaat dan de bewoner hem zette. afmaken: zie kan_afmaken.
    Verwarming op dezelfde warmtepomp als het warme water: wacht = die is nu met het water bezig, inhalen = tot wanneer
    de verwarming na het groene blok nog door mag (zie mag_inhalen)."""
    extra, minder = ("Een beetje extra.", "Een beetje minder.") if doel is None else (
        f"Doel {graden(doel[HOGER], doel)}.", f"Doel {graden(doel[LAGER], doel)}.")
    if b.prijs() is None:
        return Besluit(NORMAAL, "geen_prijs", "Er zijn nu geen prijzen, dus alles staat gewoon.")
    if besluit := _inkoop_onder_nul(b, HOGER, extra):
        return besluit
    if r := _loopt(b.rood, b.nu):
        return Besluit(LAGER, "rood", f"Stroom is nu duur, tot {b.tijd(r.eind)}. {minder}", r.eind)
    if g := _loopt(b.groen, b.nu):
        voor = "Het warme water gaat even voor. " if wacht else ""
        return Besluit(HOGER, "groen", f"Stroom is nu goedkoop, tot {b.tijd(g.eind)}. {voor}{extra}", g.eind)
    if inhalen:
        return Besluit(HOGER, "inhalen", f"Haalt in wat het warme water nodig had, hooguit tot {b.tijd(inhalen)}. {extra}", inhalen)
    if afmaken:
        return Besluit(HOGER, "afmaken", f"Was al aan het verwarmen en stroom is bijna net zo goedkoop als straks bij groen. "
                                         f"Daarom in één keer door. {extra}")
    straks = sorted([(x.begin, HOGER) for x in b.groen if x.begin > b.nu]
                    + [(x.begin, LAGER) for x in b.rood if x.begin > b.nu])
    nu = "Staat gewoon." if doel is None else f"Gewoon {graden(doel[NORMAAL], doel)}."
    if not straks:
        return Besluit(NORMAAL, "gewoon", nu)
    begin, stand = straks[0]
    dan = f"een beetje {'extra' if stand == HOGER else 'minder'}" if doel is None else f"naar {graden(doel[stand], doel)}"
    om = b.om(begin)
    return Besluit(NORMAAL, "gewoon", f"{nu} {om[0].upper()}{om[1:]} {dan}.", begin)


# ---- thuisbatterij ----

def batterij(b: Beeld) -> Besluit:
    """Alleen laden uit het net als dat geld oplevert. De rest van de tijd regelt de batterij zichzelf."""
    if b.prijs() is None:
        return Besluit(NORMAAL, "geen_prijs", "Er zijn nu geen prijzen, de batterij regelt zichzelf.")
    return _inkoop_onder_nul(b, LADEN, "De batterij laadt uit het net.") or Besluit(
        NORMAAL, "gewoon", "De batterij regelt zichzelf.")


# ---- zonnepanelen ----

UITZETTEN, BEGRENZEN = "uitzetten", "begrenzen"


@dataclass(frozen=True)
class VoorIngreep:
    """Hoe het was toen de panelen beperkt werden. Daarna is de opwek niet meer te meten."""

    sinds: datetime
    zon: float
    laden: float                                       # W die de batterij toen opnam


def zonnepanelen(b: Beeld, manier: str, beperkt: VoorIngreep | None = None) -> Besluit:
    """Panelen beperken als verkopen geld kost en de batterij het niet kan opslaan.

    Wat de batterij opslaat gaat niet naar het net, dus de verkoop op de meter zegt precies wat er te veel is.
    - begrenzen: de omvormer mag niet meer verkopen. Je huis en de batterij houden hun zon.
    - uitzetten: alles uit, ook de zon voor je huis. Dat loont pas als verkopen meer kost dan die eigen zon
      oplevert; vaak is dat niet zo, en dan laten we de panelen aan.
    """
    p = b.prijs()
    if p is None:
        return Besluit(NORMAAL, "geen_prijs", "Er zijn nu geen prijzen, de panelen staan gewoon aan.")
    if p.verkoop >= 0:
        straks = next((x for x in b.prijzen if x.begin > b.nu and x.verkoop < 0), None)
        return Besluit(NORMAAL, "gewoon", "De panelen staan gewoon aan." + (
            f" Vanaf {b.tijd(straks.begin)} kost verkopen geld." if straks else ""), straks.begin if straks else None)
    if besluit := _inkoop_onder_nul(b, BEPERKT, "Eigen zon is nu duurder dan stroom van het net."):
        return besluit
    tot = _onder_nul_tot(b, "verkoop")
    if b.net is None or (b.zon is None and beperkt is None):
        return Besluit(NORMAAL, "geen_meting", "Verkopen kost geld, maar er is geen meting van zon of net.")
    accu = b.batterij or 0.0
    vol = b.laadniveau is None or b.laadniveau >= BATTERIJ_VOL
    if beperkt is None:
        zon, over, laadt = b.zon or 0.0, max(0.0, -b.net), max(0.0, -accu)
    else:
        huis = max(0.0, (b.zon or 0.0) + b.net + accu)
        zon, laadt = beperkt.zon, 0.0 if vol else beperkt.laden
        over = max(0.0, zon - huis - laadt)
    tekst_tot = f"Verkopen kost geld, tot {b.tijd(tot)}."
    if manier == BEGRENZEN:
        if beperkt is not None:
            if vol or b.nu - beperkt.sinds < OPNIEUW_METEN:
                return Besluit(BEPERKT, "verkoop_negatief", f"{tekst_tot} We verkopen even niets.", tot)
            return Besluit(NORMAAL, "meten", f"{tekst_tot} Even kijken of de batterij het weer op kan slaan.", tot)
        if over > EXPORT_MIN:
            return Besluit(BEPERKT, "verkoop_negatief", f"{tekst_tot} We verkopen even niets.", tot, PANELEN_NA)
        return Besluit(NORMAAL, "past", f"{tekst_tot} Je huis{'' if laadt < 50 else ' en batterij'} "
                                        f"{'gebruikt' if laadt < 50 else 'gebruiken'} alle zon zelf.", tot)
    kosten, opbrengst = over * -p.verkoop, max(0.0, zon - over) * p.inkoop
    if over > EXPORT_MIN and kosten > opbrengst * (1 if beperkt is None else PANELEN_TERUG):
        return Besluit(BEPERKT, "verkoop_negatief", f"{tekst_tot} Dat is meer dan je eigen zon oplevert.", tot, PANELEN_NA)
    if over <= EXPORT_MIN:
        return Besluit(NORMAAL, "past", f"{tekst_tot} Er gaat bijna niets naar het net.", tot,
                       PANELEN_NA if beperkt else timedelta())
    return Besluit(NORMAAL, "loont", f"{tekst_tot} Je eigen zon levert meer op, dus de panelen blijven aan.", tot,
                   PANELEN_NA if beperkt else timedelta())


# ---- seintje op de telefoon ----

def seintje(b: Beeld) -> Besluit:
    if b.prijs() is None:
        return Besluit(UIT, "geen_prijs", "Er zijn nu geen prijzen.")
    if besluit := _inkoop_onder_nul(b, AAN, ""):
        return besluit
    if g := _loopt(b.groen, b.nu):
        return Besluit(AAN, "groen", f"Stroom is nu goedkoop, tot {b.tijd(g.eind)}.", g.eind)
    g = next((x for x in sorted(b.groen, key=lambda x: x.begin) if x.begin > b.nu), None)
    return Besluit(UIT, "wacht", f"Volgende goedkope blok: {b.tijd(g.begin)}." if g else "Nog geen goedkoop blok bekend.",
                   g.begin if g else None)


@dataclass(frozen=True)
class Bericht:
    sleutel: str                                       # elk blok geeft maar één bericht
    titel: str
    tekst: str


def bericht(b: Beeld) -> Bericht | None:
    """Bericht dat nu verstuurd mag worden. Overdag bij het begin van een groen blok; voor een blok in de nacht de
    avond ervoor om 20:00, zodat je de vaatwasser kunt klaarzetten. Nooit tussen 22:00 en 07:00."""
    lokaal = b.nu.astimezone(b.zone)
    if not SEINTJE_VAN <= lokaal.time() < SEINTJE_TOT:
        return None
    was = "Goed moment voor de was, de droger of de vaatwasser."
    p = b.prijs()
    if p is not None and p.inkoop < 0:
        return Bericht(f"nul-{lokaal.date()}", "Stroom gebruiken levert nu geld op",
                       f"Tot {b.tijd(_onder_nul_tot(b, 'inkoop'))}. {was}")
    if (g := _loopt(b.groen, b.nu)) and g.eind - b.nu >= timedelta(hours=1):
        return Bericht(g.begin.isoformat(), "Stroom is nu goedkoop", f"Tot {b.tijd(g.eind)}. {was}")
    if lokaal.time() >= SEINTJE_AVOND:
        ochtend = datetime.combine(lokaal.date() + timedelta(days=1), SEINTJE_VAN, b.zone)
        for g in sorted(b.groen, key=lambda x: x.begin):
            if b.nu < g.begin < ochtend:
                return Bericht(g.begin.isoformat(), "Vannacht is stroom goedkoop",
                               f"Van {g.begin.astimezone(b.zone):%H:%M} tot {g.eind.astimezone(b.zone):%H:%M}. "
                               "Zet de was of vaatwasser op uitgesteld starten.")
    return None


# ---- vooruitkijken ----

def verloop(b: Beeld, soort: str, wanneer: str = BEHALVE_ROOD, uren: int = 3, klaar_om: str = KLAAR_NIET,
            doel: dict[str, float] | None = None, inhalen: datetime | None = None) -> list[tuple[datetime, datetime, str, str]]:
    """Wat het apparaat gaat doen zolang de prijzen bekend zijn: (begin, eind, stand, reden). Precies dezelfde
    regels als nu, dus de tijdlijn op het dashboard klopt altijd. Eigen zon is niet te voorspellen en telt niet mee.
    inhalen: tot wanneer de verwarming nu aan het inhalen is, zie warmte."""
    uit: list[tuple[datetime, datetime, str, str]] = []
    straks = [p for p in b.prijzen if p.eind > b.nu]
    grenzen = sorted({max(p.begin, b.nu) for p in straks} | {p.eind for p in straks} | {
        t for x in (*b.groen, *b.rood) for t in (x.begin, x.eind) if straks and b.nu < t < straks[-1].eind} | ({inhalen} if inhalen and straks else set()))
    for van, tot in zip(grenzen, grenzen[1:]):
        dan = replace(b, nu=van)
        if soort in VERBRUIKERS:
            d = verbruiker(dan, wanneer, uren, klaar_om)
        elif soort == VAATWASSER:
            d = vaatwasser(dan)
        elif soort == WARMTE:
            d = warmte(dan, doel, inhalen=inhalen if inhalen and van < inhalen else None)
        elif soort == BATTERIJ:
            d = batterij(dan)
        elif soort == SEINTJE:
            d = seintje(dan)
        else:                                          # zonnepanelen: alleen te zeggen wanneer het misschien nodig is
            p = dan.prijs()
            d = Besluit(BEPERKT, "misschien", "") if p and p.verkoop < 0 else Besluit(NORMAAL, "gewoon", "")
        if uit and uit[-1][1] == van and uit[-1][2:] == (d.stand, d.reden):
            uit[-1] = (uit[-1][0], tot, d.stand, d.reden)
        else:
            uit.append((van, tot, d.stand, d.reden))
    return uit
