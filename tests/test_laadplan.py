"""Hoeveel laadt de thuisbatterij uit het net? Alleen het rekenwerk (laadplan.py)."""
from datetime import datetime, timedelta, timezone
import random

import pytest

from custom_components.mijnslimhuis import laadplan as L

NU = datetime(2026, 12, 7, tzinfo=timezone.utc)
ACCU = L.Accu(10, 2.5, 2.5, 0.8, 10, 100)


def _uren(inkoop, verbruik=1.0, zon=0.0, marge=0.1):
    lijst = lambda x: x if isinstance(x, list) else [x] * len(inkoop)  # noqa: E731
    return [L.Uur(NU + timedelta(hours=i), NU + timedelta(hours=i + 1), p, p - marge, v, z)
            for i, (p, v, z) in enumerate(zip(inkoop, lijst(verbruik), lijst(zon)))]


def _klopt(plan, a, begin):
    voorraad = a.voorraad(begin)
    for s in plan.stappen:
        assert s.huis <= s.uur.tekort + 1e-6                          # nooit meer dan het huis vraagt: nooit aan het net
        assert s.huis <= a.ontladen * s.uur.duur + 1e-6 and s.net + s.zon <= a.laden * s.uur.duur + 1e-6
        assert s.zon <= s.uur.over + 1e-6 and min(s.net, s.zon, s.huis) >= -1e-6
        voorraad += (s.net + s.zon) * a.rendement - s.huis
        assert voorraad == pytest.approx(s.voorraad, abs=1e-5) and -1e-6 <= voorraad <= a.ruimte + 1e-6


def test_charges_only_what_the_house_uses_later():
    plan = L.maak(_uren([0.10] * 4 + [0.30] * 4), ACCU, 10)
    _klopt(plan, ACCU, 10)
    assert plan.loont and plan.uit_net == pytest.approx(4 / 0.8)      # vier dure uren van 1 kWh, plus het laadverlies
    assert [s.wat for s in plan.stappen][-4:] == [L.HUIS] * 4


def test_what_is_already_in_it_counts():
    assert L.maak(_uren([0.10] * 4 + [0.30] * 4), ACCU, 100).uit_net == pytest.approx(0, abs=1e-6)


def test_a_small_difference_is_not_worth_it():
    plan = L.maak(_uren([0.20] * 4 + [0.25] * 4), ACCU, 10)           # 20 / 0,8 = 25, dan is er al niets meer te winnen
    assert not plan.loont and plan.uit_net == 0 and plan.voordeel == 0


def test_says_how_little_grid_charging_would_give():
    """Johan 1-1: laat zien waarom hij niet laadt. Net onder de grens: het bedrag; niets te verdienen: nul."""
    plan = L.maak(_uren([0.20] * 4 + [0.285] * 4, verbruik=0.6), ACCU, 10)
    assert not plan.loont and 0.01 < plan.gemist < L.MINSTENS
    assert L.maak(_uren([0.20] * 8), ACCU, 10).gemist == 0
    assert L.maak(_uren([0.10] * 4 + [0.40] * 4), ACCU, 10).gemist == 0


def test_leaves_room_for_the_sun():
    prijs = [0.20] * 4 + [0.22] * 4 + [0.40] * 6
    zon = [0.0] * 4 + [3.0] * 4 + [0.0] * 6
    met, zonder = L.maak(_uren(prijs, 1.0, zon, 0.2), ACCU, 10), L.maak(_uren(prijs, 1.0, 0.0, 0.2), ACCU, 10)
    _klopt(met, ACCU, 10)
    assert met.uit_net < zonder.uit_net and sum(s.zon for s in met.stappen) == pytest.approx(7.5, abs=0.6)


def test_sun_above_the_nominal_use_keeps_room_even_when_the_average_use_is_higher():
    from dataclasses import replace

    uren = _uren([0.10] * 6 + [0.18] * 6 + [0.35] * 12, 1.2, [0] * 7 + [0.3, 0.9, 1.0, 0.6] + [0] * 13)
    vol, ruim = L.maak(uren, ACCU, 10), L.maak([replace(u, nominaal=0.5) for u in uren], ACCU, 10)
    _klopt(ruim, ACCU, 10)
    over = 0.4 + 0.5 + 0.1
    assert max(s.voorraad for s in vol.stappen[:6]) == pytest.approx(ACCU.ruimte)
    # wat hij voor de zon aan het huis levert maakt al een deel van de ruimte
    ervoor = sum(s.huis for s in ruim.stappen[6:8])
    assert max(s.voorraad for s in ruim.stappen[:6]) == pytest.approx(ACCU.ruimte - over * 0.8 + ervoor) and 0.4 < ervoor < 0.501
    assert sum(s.zon for s in ruim.stappen) == pytest.approx(over)
    # zon bewaren betekent niet dat het huis intussen de batterij leeg mag trekken
    assert [ruim.stappen[i].wat for i in (8, 9, 10)] == [L.BEWAREN] * 3
    # wat verkoop opbrengt telt niet mee, en betaalt het net ons om te laden dan mag hij vol
    assert L.maak([replace(u, nominaal=0.5, verkoop=0.17) for u in uren], ACCU, 10).uit_net == pytest.approx(ruim.uit_net)
    assert L.plafond([replace(uren[0], inkoop=-0.01), *uren[1:]], ACCU, [0] * 24) == ACCU.ruimte


def test_saves_the_battery_for_the_most_expensive_hours():
    plan = L.maak(_uren([0.25] * 4 + [0.45] * 4), ACCU, 45)           # er zit ongeveer 3,5 kWh in, te weinig voor alles
    _klopt(plan, ACCU, 45)
    assert plan.loont and sum(s.huis for s in plan.stappen[:4]) == pytest.approx(0, abs=1e-6)


def test_respects_the_limits_and_never_sells():
    kans = random.Random(5)
    for _ in range(200):
        n = kans.randint(1, 30)
        a = L.Accu(kans.uniform(2, 15), kans.uniform(0.5, 4), kans.uniform(0.5, 4), kans.uniform(0.6, 1), kans.choice([0, 10, 20]), kans.choice([90, 100]))
        begin = kans.uniform(0, 100)
        uren = _uren([kans.uniform(-0.1, 0.5) for _ in range(n)], [kans.uniform(0, 3) for _ in range(n)],
                     [max(0.0, kans.uniform(-3, 4)) for _ in range(n)], 0.05)
        plan = L.maak(uren, a, begin)
        _klopt(plan, a, begin)
        assert plan.voordeel >= 0


def test_nothing_known():
    assert L.maak([], ACCU, 50) == L.Plan((), 0.0, False)
