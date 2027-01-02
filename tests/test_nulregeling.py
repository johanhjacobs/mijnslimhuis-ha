"""Nul op de meter met twee batterijen in tegenfase (nulregeling.py), tegen nagebootste batterijen."""
import pytest

from custom_components.mijnslimhuis import nulregeling as N

GROOT, KLEIN = N.Toestel("groot", 10, 2400, 2400, 20, 100), N.Toestel("klein", 3, 1000, 800, 20, 100)


class Proef:
    """Een huis met batterijen die hun vermogen langzaam aanpassen, en een meter die achterloopt."""

    def __init__(self, *toestellen, soc=50, helling=60, vertraging=0):
        self.t, self.r = toestellen, N.NulRegeling(list(toestellen))
        self.soc = {t.id: soc for t in toestellen}
        self.w, self.zet = {t.id: 0.0 for t in toestellen}, {t.id: 0 for t in toestellen}
        self.helling, self.vertraging, self.nu, self.net = helling, vertraging, 0, []
        self.tegen, self.hoogst = 0, {}                                # W dat een batterij nu echt haalt

    def loop(self, seconden, vraag, mag=N.NOM, doel=100, mee=None, duur=False):
        begin = len(self.net)
        for _ in range(seconden):
            self.nu += 1
            for t in self.t:
                d = max(-self.hoogst.get(t.id, 9999), min(self.hoogst.get(t.id, 9999), self.zet[t.id]))
                if (d > 0 and self.soc[t.id] <= t.onder) or (d < 0 and self.soc[t.id] >= t.boven):
                    d = 0
                self.w[t.id] += max(-self.helling, min(self.helling, d - self.w[t.id]))
                self.soc[t.id] -= self.w[t.id] / 3.6e6 / t.inhoud * 100
            self.net.append((vraag(self.nu) if callable(vraag) else vraag) - sum(self.w.values()))
            if self.nu % 4 == 0 and len(self.net) > self.vertraging:
                zie = {i: N.Meting(self.soc[i], w) for i, w in self.w.items() if mee is None or i in mee}
                self.zet |= self.r.stap(self.nu, self.net[-1 - self.vertraging], zie, mag, doel, self.vertraging, duur)
                assert not (min(self.zet.values()) < 0 < max(self.zet.values()))     # nooit tegen elkaar in
        return self.net[begin:]


@pytest.mark.parametrize("vertraging", [0, 5, 20])
@pytest.mark.parametrize("helling", [60, 1000])
def test_keeps_the_meter_near_zero_even_with_a_slow_meter(vertraging, helling):
    p = Proef(GROOT, KLEIN, helling=helling, vertraging=vertraging)
    p.loop(200, 900)
    assert all(20 <= x <= 80 for x in p.loop(100, 900)) and p.w["klein"] == 0        # de grote doet het
    p.loop(400, -1500)
    assert all(-30 <= x <= 30 for x in p.loop(100, -1500))


def test_the_small_one_takes_short_changes_and_the_big_one_does_not_turn():
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500)                                                 # zon: de grote laadt
    assert p.w["groot"] < -1300 and p.w["klein"] == 0
    p.loop(180, 700)                                                   # wolk: de kleine springt bij
    assert p.w["groot"] == 0 and p.w["klein"] == pytest.approx(650, abs=30) and p.r.hoofdrichting == -1
    p.loop(180, -1500)
    assert p.w["groot"] < -1300 and p.w["klein"] == 0


@pytest.mark.parametrize("duur", [False, True])
def test_clouds_and_a_dryer_do_not_make_them_start_and_stop(duur):
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500, duur=duur)
    stil = []
    for _ in range(10):                                                # steeds 80 s vraag tussen de zon door
        for watt in (600, -1500):
            for _ in range(80):
                p.loop(1, watt, duur=duur)
                stil.append(p.w["groot"] == 0)
    assert not any(stil) and p.w["klein"] == 0 and p.r.hoofdrichting == -1
    p.loop(400, 0, duur=duur)                                          # niets te doen: dan stopt hij wel
    assert not any(p.w.values())


def test_the_big_one_turns_when_it_lasts():
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500)
    p.loop(400, 2000)                                                  # te veel voor de kleine alleen
    assert p.r.hoofdrichting == 1 and p.w["groot"] > 1800
    p = Proef(GROOT, N.Toestel("klein", 3, 1000, 800, 60, 100))       # de kleine is leeg
    p.loop(300, -1500)
    p.loop(300, 500)
    assert p.w["groot"] == pytest.approx(450, abs=30)


def test_together_when_one_is_not_enough_and_alone_when_the_other_is_empty():
    p = Proef(GROOT, KLEIN)
    p.loop(300, 3000)
    assert p.w["groot"] == 2400 and p.w["klein"] == pytest.approx(550, abs=40)
    p = Proef(GROOT, KLEIN)
    p.soc["groot"] = 20
    p.loop(300, 600)
    assert p.w["groot"] == 0 and p.w["klein"] == pytest.approx(550, abs=30)


@pytest.mark.parametrize("duur", [False, True])
def test_the_other_helps_when_one_delivers_less_than_asked(duur):
    p = Proef(GROOT, KLEIN)
    p.loop(200, 2300, duur=duur)
    p.hoogst = {"groot": 1800}                                         # hij wordt warm
    p.loop(150, 2300, duur=duur)
    assert max(p.loop(60, 2300, duur=duur)) <= 80 and p.w["klein"] == pytest.approx(475, abs=60) and p.zet["groot"] > 2000
    p.hoogst = {}                                                      # en kan weer alles
    p.loop(150, 2300, duur=duur)
    assert p.w["groot"] > 2200 and p.w["klein"] == 0 and max(p.loop(60, 2300, duur=duur)) <= 80
    p.loop(400, -3000, duur=duur)                                      # laden heeft er geen last van
    assert p.w["groot"] == -2400 and p.w["klein"] == pytest.approx(-600, abs=60)


def test_hold_gives_nothing_but_still_stores_sun():
    p = Proef(GROOT, KLEIN)
    p.loop(200, 900)
    p.loop(100, 900, N.BEWAREN)
    assert not any(p.w.values())
    p.loop(300, -1500, N.BEWAREN)
    assert p.w["groot"] < -1300


def test_charging_from_the_grid_stops_at_the_target_and_below_the_fuse():
    p = Proef(GROOT, KLEIN)
    assert max(p.loop(200, 500, N.LADEN)) <= N.NET_MAX and p.w == {"groot": -2400, "klein": -1000}
    assert max(p.loop(200, 3000, N.LADEN)[60:]) <= N.NET_MAX + 1
    p.soc = {"groot": 80, "klein": 80}
    p.loop(100, 500, N.LADEN, doel=80)
    assert not any(p.w.values())


def test_spare_sun_always_goes_in_even_when_grid_charging_is_done():
    p = Proef(GROOT, KLEIN, soc=80)
    p.loop(200, 600, N.LADEN, doel=80)
    assert p.w == {"groot": 0, "klein": 0}                             # zover als gevraagd, en niets voor het huis
    assert all(-30 <= x <= 30 for x in p.loop(300, -1500, N.LADEN, doel=80)[200:]) and p.soc["groot"] > 80
    p.loop(300, 600, N.LADEN, doel=80)
    assert p.w == {"groot": 0, "klein": 0}                             # de zon is weg: niet uit het net verder laden
    p = Proef(GROOT, KLEIN, soc=20)                                    # leeg: zon die over is gaat er ook in
    assert all(-30 <= x <= 30 for x in p.loop(300, -1500)[200:])


def test_charging_on_sun_stops_quickly_when_power_is_expensive():
    """Johan 2-1: de batterij laadde tot een minuut door uit het net als er tijdens de zon iets aanging. In goedkope uren
    mag dat, daar gaat zo min mogelijk zon naar het net (test_cheap_sun)."""
    duur = True
    p = Proef(GROOT, KLEIN, helling=300)
    p.loop(300, -1800, N.BEWAREN, duur=duur)
    assert p.w["groot"] < -1600
    koken = p.loop(120, 1500, N.BEWAREN, duur=duur)
    assert all(x <= 1600 for x in koken[25:])                          # eerst 1500 van het huis plus 1800 laden
    p.loop(120, -1800, N.BEWAREN, duur=duur)
    assert p.w["groot"] < -1600                                        # daarna gaat de zon er weer in
    # steeds aan en uit, zoals een inductieplaat: uit het net gaat er bijna niets in
    net = p.loop(600, lambda s: 1500 if s % 30 < 15 else -1800, N.BEWAREN, duur=duur)
    assert sum(max(0, x - 1500) for x in net) / 600 < 600


def test_never_below_the_lower_limit_and_no_flutter_around_it():
    p = Proef(GROOT)
    p.soc["groot"] = 20.05
    p.loop(400, 1500)
    assert p.w["groot"] == 0 and p.soc["groot"] > 19.9
    p.soc["groot"] = 21
    p.loop(100, 1500)
    assert p.w["groot"] == 0


def test_a_battery_that_is_gone_is_seen_on_the_meter():
    p = Proef(GROOT, KLEIN)
    p.loop(200, 1000)
    p.loop(200, 1400, mee={"klein"})                                  # de grote loopt door op zijn laatste stand
    assert p.w["groot"] > 900 and p.net[-1] == pytest.approx(50, abs=30)


def test_pulses_of_a_hob_do_not_push_battery_power_to_the_grid():
    p = Proef(GROOT, KLEIN)
    p.loop(300, 300)
    net = p.loop(1200, lambda s: 300 + 1800 * (s % 16 < 8))
    assert sum(max(0, -x) for x in net) / 3.6e6 < 0.02 and p.r.hoofdrichting == 1


def _terug(net):
    return sum(max(0, -x) for x in net) / 3600                         # Wh


def _piek(lang, elke=300):
    return lambda s: 300 + 2000 * (s % elke < lang)


@pytest.mark.parametrize("lang", [10, 30, 45])
def test_a_short_peak_is_ignored(lang):
    p = Proef(GROOT, KLEIN)
    p.loop(300, 300)
    net = p.loop(3600, _piek(lang))
    assert _terug(net) < 5 and p.w["groot"] == pytest.approx(250, abs=30)


def test_when_power_is_expensive_it_follows_what_lasts_but_not_a_flash():
    p, q = Proef(GROOT, KLEIN), Proef(GROOT, KLEIN)
    p.loop(300, 300, duur=True)
    assert _terug(p.loop(3600, _piek(10), duur=True)) < 40              # te kort om te volgen
    p, q = Proef(GROOT, KLEIN), Proef(GROOT, KLEIN)
    duur, gewoon = p.loop(3600, _piek(120, 1200), duur=True), q.loop(3600, _piek(120, 1200))
    assert sum(max(0, x) for x in duur) < 0.6 * sum(max(0, x) for x in gewoon) and _terug(gewoon) < _terug(duur) < 120


def test_expensive_goes_down_quickly_but_ignores_a_short_dip():
    p = Proef(GROOT, KLEIN, helling=1000)
    p.loop(300, 2000, duur=True)
    assert _terug(p.loop(60, 500, duur=True)) < 5                      # na een paar seconden al omlaag
    p.loop(300, 2000, duur=True)
    p.loop(3, 1000, duur=True)
    assert p.w["groot"] > 1900
    p.loop(30, 2000, duur=True)
    assert min(p.net[-30:]) > -30 and max(p.net[-30:]) < 50


@pytest.mark.parametrize("duur", [False, True])
@pytest.mark.parametrize("anders", [80, -80])
def test_close_to_the_target_it_moves_half_the_way(duur, anders):
    p = Proef(GROOT, KLEIN, helling=1000)
    p.loop(300, 900, duur=duur)
    was, stappen = p.zet["groot"], []
    for _ in range(40):
        p.loop(4, 900 + anders, duur=duur)
        stappen.append(p.zet["groot"] - was)
        was = p.zet["groot"]
    stappen = [abs(s) for s in stappen if s]
    assert stappen[0] == pytest.approx(40, abs=13) and stappen[1] == pytest.approx(stappen[0] / 2, abs=2)
    assert abs(p.net[-1] - (0 if duur else 50)) <= 25


@pytest.mark.parametrize(("aan", "uit"), [(11, 9), (6, 4), (25, 8), (15, 15)])
def test_a_hob_or_microwave_that_pulses_gives_almost_nothing_to_the_grid(aan, uit):
    p = Proef(GROOT, KLEIN, helling=1000)
    p.loop(300, 300, duur=True)
    p.loop(180, lambda s: 300 + 1500 * (s % (aan + uit) < aan), duur=True)
    kook = p.loop(1800, lambda s: 300 + 1500 * (s % (aan + uit) < aan), duur=True)
    assert _terug(kook) < 5 and 200 < p.w["groot"] < 350                # blijft het gewone verbruik wel leveren


def test_expensive_never_becomes_selling():
    p = Proef(GROOT, KLEIN)
    p.loop(300, 300, duur=True)
    kook = p.loop(3 * 3600, lambda s: 300 + 1800 * (s % 20 < 11), duur=True)
    assert _terug(kook) < N.TERUG_MAX + 3 * N.TERUG_PER_UUR + 100


def test_cheap_sun_goes_into_the_battery_and_not_to_the_grid():
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500)
    assert _terug(p.loop(3600, lambda s: -1500 + 2000 * (s % 300 < 30))) < 15


def test_a_small_battery_does_not_flutter_when_the_house_leaves_little_room():
    p, zetten, was = Proef(GROOT, KLEIN), [], N.NulRegeling.stap

    def stap(self, *a):
        uit = was(self, *a)
        zetten.append(uit["klein"])
        return uit

    p.r.stap = stap.__get__(p.r)
    net = p.loop(3600, lambda s: 2450 + 150 * (s % 40 < 12) - 400 * (s % 900 < 400), N.LADEN)
    keer = sum((a == 0) != (b == 0) for a, b in zip(zetten, zetten[1:]))
    assert keer <= 9 and sum(x > N.NET_MAX + 50 for x in net) < 200


def test_a_limit_per_phase_only_looks_at_the_phase_of_the_battery():
    r = N.NulRegeling([GROOT, KLEIN])
    van = {"groot": "L3", "klein": "L2"}

    def stap(nu, l1, l2, l3, w=(0, 0)):
        metingen = {"groot": N.Meting(50, w[0]), "klein": N.Meting(50, w[1])}
        return r.stap(nu, l1 + l2 + l3, metingen, N.LADEN, fasen=N.Fasen({"L1": l1, "L2": l2, "L3": l3}, van, 5000))

    assert stap(0, 4500, 200, 300) == {"groot": -2400, "klein": -1000}      # een drukke L1 remt niet
    assert stap(4, 4500, 1200, 2700, (-2400, -1000)) == {"groot": -2400, "klein": -1000}
    assert stap(8, 0, 1200, 5900, (-2400, -1000)) == {"groot": -1500, "klein": -1000}   # het huis vraagt 3500 W op L3
