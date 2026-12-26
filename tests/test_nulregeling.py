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
        self.tegen = 0

    def loop(self, seconden, vraag, mag=N.NOM, doel=100, mee=None):
        begin = len(self.net)
        for _ in range(seconden):
            self.nu += 1
            for t in self.t:
                d = self.zet[t.id]
                if (d > 0 and self.soc[t.id] <= t.onder) or (d < 0 and self.soc[t.id] >= t.boven):
                    d = 0
                self.w[t.id] += max(-self.helling, min(self.helling, d - self.w[t.id]))
                self.soc[t.id] -= self.w[t.id] / 3.6e6 / t.inhoud * 100
            self.net.append((vraag(self.nu) if callable(vraag) else vraag) - sum(self.w.values()))
            if self.nu % 4 == 0 and len(self.net) > self.vertraging:
                zie = {i: N.Meting(self.soc[i], w) for i, w in self.w.items() if mee is None or i in mee}
                self.zet |= self.r.stap(self.nu, self.net[-1 - self.vertraging], zie, mag, doel, self.vertraging)
                assert not (min(self.zet.values()) < 0 < max(self.zet.values()))     # nooit tegen elkaar in
        return self.net[begin:]


@pytest.mark.parametrize("vertraging", [0, 5, 20])
@pytest.mark.parametrize("helling", [60, 1000])
def test_keeps_the_meter_near_zero_even_with_a_slow_meter(vertraging, helling):
    p = Proef(GROOT, KLEIN, helling=helling, vertraging=vertraging)
    p.loop(200, 900)
    assert all(20 <= x <= 80 for x in p.loop(100, 900)) and p.w["klein"] == 0        # de grote doet het
    p.loop(400, -1500)
    assert all(-60 <= x <= 0 for x in p.loop(100, -1500))


def test_the_small_one_takes_short_changes_and_the_big_one_does_not_turn():
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500)                                                 # zon: de grote laadt
    assert p.w["groot"] < -1300 and p.w["klein"] == 0
    p.loop(120, 700)                                                   # wolk: de kleine springt bij
    assert p.w["groot"] == 0 and p.w["klein"] == pytest.approx(650, abs=30) and p.r.hoofdrichting == -1
    p.loop(120, -1500)
    assert p.w["groot"] < -1300 and p.w["klein"] == 0


def test_the_big_one_turns_when_it_lasts():
    p = Proef(GROOT, KLEIN)
    p.loop(300, -1500)
    p.loop(400, 2000)                                                  # te veel voor de kleine alleen
    assert p.r.hoofdrichting == 1 and p.w["groot"] > 1800
    p = Proef(GROOT, N.Toestel("klein", 3, 1000, 800, 60, 100))       # de kleine is leeg
    p.loop(300, -1500)
    p.loop(200, 500)
    assert p.w["groot"] == pytest.approx(450, abs=30)


def test_together_when_one_is_not_enough_and_alone_when_the_other_is_empty():
    p = Proef(GROOT, KLEIN)
    p.loop(300, 3000)
    assert p.w["groot"] == 2400 and p.w["klein"] == pytest.approx(550, abs=40)
    p = Proef(GROOT, KLEIN)
    p.soc["groot"] = 20
    p.loop(300, 600)
    assert p.w["groot"] == 0 and p.w["klein"] == pytest.approx(550, abs=30)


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
