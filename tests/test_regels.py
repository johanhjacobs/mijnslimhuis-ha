"""Slimme regels, het rekendeel: elke regel apart, en alles op 15 maanden echte prijzen."""
from datetime import datetime, timedelta

import pytest

from custom_components.mijnslimhuis import regels as R
from custom_components.mijnslimhuis.regels import ALLEEN_GROEN, BEHALVE_ROOD, Beeld, Blokje, Prijs, VoorIngreep

from .test_blocks import DAGEN, ECHT, ZONE

UUR = timedelta(hours=1)
T0 = datetime(2026, 12, 14, tzinfo=ZONE)


def h(n: float) -> datetime:
    return T0 + timedelta(hours=n)


def blok(a: float, b: float) -> Blokje:
    return Blokje(h(a), h(b))


def beeld(uur: float, inkoop=0.25, verkoop=0.08, uren: int = 48, **k) -> Beeld:
    """inkoop en verkoop: getal, of functie van het uur."""
    f = lambda w, u: w(u) if callable(w) else w  # noqa: E731
    prijzen = tuple(Prijs(h(u), h(u + 1), f(inkoop, u), f(verkoop, u)) for u in range(uren))
    return Beeld(h(uur), ZONE, prijzen, **k)


# ---- verbruikers ----
@pytest.mark.parametrize(("wanneer", "uur", "stand", "reden"), [
    (BEHALVE_ROOD, 10, "aan", "gewoon"), (BEHALVE_ROOD, 13, "aan", "groen"), (BEHALVE_ROOD, 18, "uit", "rood"),
    (ALLEEN_GROEN, 10, "uit", "wacht"), (ALLEEN_GROEN, 13, "aan", "groen"), (ALLEEN_GROEN, 18, "uit", "rood"),
    (ALLEEN_GROEN, 15, "uit", "wacht"),                # het eind van een blok hoort er niet meer bij
])
def test_consumer(wanneer, uur, stand, reden):
    d = R.verbruiker(beeld(uur, groen=(blok(12, 15), blok(36, 39)), rood=(blok(17, 20),)), wanneer, 3)
    assert (d.stand, d.reden) == (stand, reden)


def test_consumer_texts_say_what_comes_next():
    b = dict(groen=(blok(27, 30),), rood=(blok(17, 20),))
    assert R.verbruiker(beeld(18, **b), BEHALVE_ROOD, 3).tekst == "Stroom is nu duur, tot 20:00."
    assert R.verbruiker(beeld(10, **b), BEHALVE_ROOD, 3).tekst == "Gewoon aan. Gaat om 17:00 uit, dan is stroom duur."
    assert R.verbruiker(beeld(10, **b), ALLEEN_GROEN, 3).tekst == "Er komt voorlopig geen goedkoop blok, dus hij mag gewoon aan."
    assert R.verbruiker(beeld(21, **b), ALLEEN_GROEN, 3).tekst == "Wacht op goedkope stroom, vanaf morgen 03:00."
    assert "24:00" in R.verbruiker(beeld(22, rood=(blok(21, 24),)), BEHALVE_ROOD, 3).tekst


def test_without_prices_everything_is_on():
    leeg = Beeld(h(10), ZONE)
    assert R.verbruiker(leeg, ALLEEN_GROEN, 3).stand == "aan"
    assert {R.warmte(leeg).stand, R.batterij(leeg).stand, R.zonnepanelen(leeg, R.UITZETTEN).stand} == {"normaal"}
    assert R.seintje(leeg).stand == "uit" and R.bericht(leeg) is None and R.verloop(leeg, R.BOILER) == []


def test_negative_buy_price_wins_from_red():
    b = beeld(12, inkoop=lambda u: -0.05 if 11 <= u < 14 else 0.2, verkoop=-0.2, rood=(blok(11, 14),))
    d = R.verbruiker(b, BEHALVE_ROOD, 3)
    assert (d.stand, d.reden, d.tot) == ("aan", "inkoop_negatief", h(14))
    assert R.warmte(b).stand == "hoger" and R.batterij(b).stand == "laden"
    assert R.zonnepanelen(b, R.UITZETTEN).stand == R.zonnepanelen(b, R.BEGRENZEN).stand == "beperkt"
    assert R.batterij(beeld(15)).stand == "normaal"


def test_own_sun_only_helps_devices_that_wait_and_never_in_red():
    b = beeld(10, groen=(blok(3, 6), blok(12, 15)), rood=(blok(17, 20),))
    assert R.verbruiker(b, ALLEEN_GROEN, 3, zon_over=True).reden == "zon"
    from dataclasses import replace
    assert R.verbruiker(replace(b, nu=h(18)), ALLEEN_GROEN, 3, zon_over=True).stand == "uit"


# ---- auto: 's ochtends klaar ----
def test_car_takes_the_cheapest_night_hours_when_green_is_by_day():
    b = beeld(19, inkoop=lambda u: 0.20 if 26 <= u < 30 else 0.30, groen=(blok(12, 16), blok(36, 40)), rood=(blok(17, 20),))
    d = R.verbruiker(b, ALLEEN_GROEN, 4, "07:00")
    assert (d.stand, d.reden) == ("uit", "rood")
    from dataclasses import replace
    d = R.verbruiker(replace(b, nu=h(22)), ALLEEN_GROEN, 4, "07:00")
    assert (d.stand, d.tekst) == ("uit", "Wacht op goedkope stroom, vanaf morgen 02:00.")
    d = R.verbruiker(replace(b, nu=h(27)), ALLEEN_GROEN, 4, "07:00")
    assert (d.stand, d.reden, d.tot) == ("aan", "nacht", h(30))
    assert R.verbruiker(replace(b, nu=h(31)), ALLEEN_GROEN, 4, "07:00").stand == "uit"


def test_car_uses_the_green_block_if_it_fits_and_avoids_red():
    groen = blok(24, 28)
    assert R.nachtblok(beeld(20, groen=(groen,)), "07:00", 4) == groen
    # goedkoopst is midden in rood: dan de beste uren erbuiten
    b = beeld(20, inkoop=lambda u: 0.1 if 28 <= u < 31 else 0.3 if u < 25 else 0.2, rood=(blok(28, 31),))
    assert R.nachtblok(b, "07:00", 3) == blok(25, 28)


def test_car_just_charges_when_tonights_prices_are_missing():
    d = R.verbruiker(beeld(20, uren=24), ALLEEN_GROEN, 4, "07:00")
    assert (d.stand, d.reden) == ("aan", "nacht_onbekend")
    assert R.verbruiker(beeld(12, uren=24), ALLEEN_GROEN, 4, "07:00").stand == "uit"          # overdag nog wachten


def test_not_waiting_forever_on_flat_days():
    b = dict(groen=(blok(0, 3),), uren=60)
    assert R.verbruiker(beeld(22.9, **b), ALLEEN_GROEN, 3).stand == "uit"
    assert R.verbruiker(beeld(23, **b), ALLEEN_GROEN, 3).reden == "vlak"
    straks = R.verbruiker(beeld(23, verwacht=(blok(34, 37),), **b), ALLEEN_GROEN, 3)
    assert straks.stand == "uit" and "waarschijnlijk vanaf morgen 10:00" in straks.tekst


# ---- verwarming ----
def test_heating():
    b = dict(groen=(blok(12, 14),), rood=(blok(17, 19),))
    assert [R.warmte(beeld(u, **b)).stand for u in (10, 12, 14, 17, 19)] == ["normaal", "hoger", "normaal", "lager", "normaal"]
    assert R.warmte(beeld(10, **b)).tekst == "Staat gewoon. Om 12:00 een beetje extra."


# ---- zonnepanelen ----
def test_panels_stay_on_while_the_battery_takes_it():
    b = beeld(13, verkoop=-0.05, net=20, batterij=-2500, zon=3000, laadniveau=60)
    d = R.zonnepanelen(b, R.BEGRENZEN)
    assert (d.stand, d.reden) == ("normaal", "past") and "Je huis en batterij gebruiken alle zon zelf" in d.tekst


def test_panels_limited_when_export_costs_money_and_battery_is_full():
    b = beeld(13, verkoop=-0.05, net=-2600, batterij=0, zon=3000, laadniveau=100)
    d = R.zonnepanelen(b, R.BEGRENZEN)
    assert (d.stand, d.tot) == ("beperkt", h(48)) and d.wacht == R.PANELEN_NA
    # helemaal uit loont alleen als de verkoop meer kost dan je eigen zon oplevert: 2600 x 5 ct tegen 400 x 25 ct
    assert R.zonnepanelen(b, R.UITZETTEN).stand == "beperkt"
    duurder = beeld(13, verkoop=-0.02, net=-2600, batterij=0, zon=3000, laadniveau=100)
    assert R.zonnepanelen(duurder, R.UITZETTEN).reden == "loont"
    assert R.zonnepanelen(duurder, R.BEGRENZEN).stand == "beperkt"


def test_panels_come_back():
    dicht = VoorIngreep(h(12), 3000, 0)
    vol = dict(verkoop=-0.05, net=0, batterij=0, zon=400)
    assert R.zonnepanelen(beeld(15, laadniveau=100, **vol), R.BEGRENZEN, dicht).stand == "beperkt"
    assert R.zonnepanelen(beeld(12.5, laadniveau=50, **vol), R.BEGRENZEN, dicht).stand == "beperkt"
    assert R.zonnepanelen(beeld(13, laadniveau=50, **vol), R.BEGRENZEN, dicht).reden == "meten"
    # zon uit, maar het huis gaat zelf veel gebruiken: weer aan
    veel = beeld(13, verkoop=-0.05, net=2800, batterij=0, zon=0, laadniveau=100)
    assert R.zonnepanelen(veel, R.UITZETTEN, dicht).stand == "normaal"
    assert R.zonnepanelen(beeld(13, verkoop=0.01, net=0), R.UITZETTEN, dicht).stand == "normaal"
    assert R.zonnepanelen(beeld(13, verkoop=-0.05), R.UITZETTEN).reden == "geen_meting"


# ---- seintje ----
def test_message_times():
    g = (blok(2, 5), blok(12, 15), blok(26, 29))
    assert R.bericht(beeld(3, groen=g)) is None                                       # nooit 's nachts
    m = R.bericht(beeld(12, groen=g))
    assert (m.titel, m.sleutel) == ("Stroom is nu goedkoop", h(12).isoformat()) and "Tot 15:00" in m.tekst
    assert R.bericht(beeld(14.5, groen=g)) is None                                    # te laat om nog aan te beginnen
    assert R.bericht(beeld(19, groen=g)) is None
    m = R.bericht(beeld(20, groen=g))
    assert m.titel == "Vannacht is stroom goedkoop" and "Van 02:00 tot 05:00" in m.tekst


# ---- tijdlijn ----
def test_timeline_matches_the_rules_and_has_no_holes():
    b = beeld(10.5, groen=(blok(12, 15),), rood=(blok(17, 20),), verkoop=lambda u: -0.01 if u == 13 else 0.05)
    v = R.verloop(b, R.BOILER)
    assert [(a, z, s) for a, z, s, _ in v[:4]] == [(h(10.5), h(12), "aan"), (h(12), h(15), "aan"), (h(15), h(17), "aan"), (h(17), h(20), "uit")]
    assert v[0][0] == b.nu and v[-1][1] == h(48) and all(x[1] == y[0] for x, y in zip(v, v[1:]))
    assert [(a, z) for a, z, s, _ in R.verloop(b, R.ZON) if s == "beperkt"] == [(h(13), h(14))]


# ---- 15 maanden echte prijzen ----
def _jaar(uren: int):
    """Elk uur het beeld zoals het toen was: blokken die toen gekozen waren, prijzen die toen bekend waren."""
    lijst = {k: [(datetime.fromisoformat(b), keus, datetime.fromisoformat(g)) for b, keus, g in
                 ECHT["blokken"]["golf"]["uur"][str(uren)][k]] for k in ("groen", "rood")}
    dagen = sorted(DAGEN)
    prijs = {}
    for d, q in DAGEN.items():
        waarden = list(q.items())
        prijs[d] = [Prijs(t := datetime.fromtimestamp(waarden[i][0] * 900, ZONE), t + UUR,
                          (m := sum(w for _, w in waarden[i:i + 4]) / 4 / 1e6) * 1.21 + 0.13, m) for i in range(0, len(waarden), 4)]
    for i in range(3, len(dagen) - 1):
        dag = prijs[dagen[i]][0].begin
        dichtbij = {k: [x for x in rij if -72 * UUR < x[0] - dag < 72 * UUR] for k, rij in lijst.items()}
        for p in prijs[dagen[i]]:
            na13 = p.begin.hour >= 13
            zicht = tuple(x for d in dagen[i - 1:i + (2 if na13 else 1)] for x in prijs[d])
            blokken = {k: tuple(Blokje(b, b + uren * UUR) for b, keus, g in rij
                                if keus == 1 and g <= p.begin and -48 * UUR < b - p.begin < 48 * UUR) for k, rij in dichtbij.items()}
            tweede = tuple(Blokje(b, b + uren * UUR) for b, keus, g in dichtbij["groen"] if keus == 2 and g <= p.begin)
            yield Beeld(p.begin, ZONE, zicht, blokken["groen"], blokken["rood"], tweede)


def _langste(standen: list[str], stand: str) -> int:
    beste = nu = 0
    for s in standen:
        nu = nu + 1 if s == stand else 0
        beste = max(beste, nu)
    return beste


def test_real_prices_boiler_never_off_longer_than_its_block():
    """Rood is nooit langer dan de bloklengte, en een boiler krijgt dus altijd het grootste deel van de dag stroom."""
    standen = [R.verbruiker(b, BEHALVE_ROOD, 3).stand for b in _jaar(3)]
    assert len(standen) > 10000 and _langste(standen, "uit") == 3
    assert max(standen[i:i + 24].count("uit") for i in range(len(standen) - 24)) <= 8


def test_real_prices_waiting_device_never_waits_longer_than_a_day_and_a_half():
    d = [R.verbruiker(b, ALLEEN_GROEN, 3) for b in _jaar(3)]
    assert _langste([x.stand for x in d], "uit") <= 36
    assert 0 < sum(x.reden == "vlak" for x in d) < len(d) * 0.05                       # vangnet, geen gewoonte


def test_real_prices_car_gets_its_hours_every_night():
    """Aangesloten van 18:00 tot 07:00: elke nacht minstens de gevraagde uren (of heel de nacht, als prijzen ontbreken)."""
    nachten: dict = {}
    keuzes: dict = {}
    for b in _jaar(4):
        if b.nu.hour >= 18 or b.nu.hour < 7:
            nacht = (b.nu + timedelta(hours=6)).date()
            nachten.setdefault(nacht, []).append(R.verbruiker(b, ALLEEN_GROEN, 4, "07:00").stand)
            keuzes.setdefault(nacht, set()).add(R.nachtblok(b, "07:00", 4))
    volle = [s for s in nachten.values() if len(s) >= 12]
    assert len(volle) > 400 and min(s.count("aan") for s in volle) >= 4
    assert all(len(k) == 1 for k in keuzes.values())                                  # verspringt 's nachts nooit


@pytest.mark.parametrize("uren", [1, 2, 3, 4])
def test_real_prices_hot_water_is_never_more_than_30_hours_apart(uren):
    """Zonder vangnet zat er soms 48 uur tussen twee groene blokken (30 november tot 2 december 2026)."""
    laatste, keren = Blokje(datetime(2020, 1, 1, tzinfo=ZONE), datetime(2020, 1, 1, tzinfo=ZONE)), []
    for b in _jaar(uren):
        d = R.warmte(b, DOEL, uren, laatste)
        assert not (d.stand == R.HOGER and any(r.loopt(b.nu) for r in b.rood)) or b.prijs().inkoop < 0
        nieuw = R.warm_geweest(d, b.nu, laatste)
        if nieuw != laatste:
            keren.append((nieuw.begin, d.reden))
            laatste = nieuw
    assert max(y[0] - x[0] for x, y in zip(keren, keren[1:])) <= 30 * UUR
    extra = [t for t, reden in keren if reden == "dagelijks"]
    assert len(extra) < len(keren) / 9                       # ongeveer eens in de twaalf dagen
    if uren == 3:
        assert datetime(2026, 11, 30, 22, tzinfo=ZONE) in extra


# ---- warm water: ongeveer elke dag naar de groene temperatuur ----
DOEL = {R.HOGER: 58, R.NORMAAL: 50, R.LAGER: 40}


def test_hot_water_takes_second_choice_then_cheapest_and_never_red():
    prijs = lambda u: 0.10 if u in (24, 25) else 0.15 if u in (28, 29) else 0.25  # noqa: E731
    laatste = blok(2, 4)                                     # dus opnieuw tussen 20:00 en 08:00
    kies = lambda **k: R.warm_blok(beeld(10, prijs, **k), 2, laatste)  # noqa: E731
    assert kies(groen=(blok(31, 33),)) is None               # vast groen op tijd: niets extra
    assert kies(tweede=(blok(22, 24),)) == blok(22, 24)
    assert kies() == blok(24, 26)
    assert kies(rood=(blok(24, 26),)) == blok(28, 30)
    assert kies(groen=(blok(33, 35),)) == blok(24, 26)       # te laat
    assert R.warm_blok(beeld(10, prijs, uren=24), 2, laatste) is None    # prijzen van morgen nog niet bekend
    b = beeld(24, prijs)
    d = R.warmte(b, DOEL, 2, laatste)
    assert (d.stand, d.reden, d.tot) == ("hoger", "dagelijks", h(26))
    assert R.warmte(beeld(23, prijs), DOEL, 2, laatste).tekst == "Gewoon 50 °C. Om 24:00 naar 58 °C."
    assert R.warmte(b).reden == "gewoon"                     # een thermostaat doet hier niet aan mee
    v = R.verloop(beeld(10, prijs), R.WARMTE, uren=2, doel=DOEL, laatste=laatste)
    assert [(a, z) for a, z, s, _ in v if s == "hoger"][0] == (h(24), h(26))


def test_hot_water_that_is_too_late_starts_soon_but_waits_for_green_and_red():
    laatste = blok(-90, -88)
    assert R.warm_blok(beeld(10), 2, laatste) == blok(10, 12)
    assert R.warm_blok(beeld(10, groen=(blok(18, 20),)), 2, laatste) is None
    assert R.warm_blok(beeld(10, rood=(blok(11, 14),)), 2, laatste) == blok(14, 16)
