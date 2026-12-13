"""Goedkoopste en duurste aaneengesloten uren: berekening, vastzetten van een lopend blok, entiteiten en kaart."""
from datetime import date, datetime, timedelta, timezone

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.prices import CHEAP, EXPENSIVE, PriceCoordinator, best_block

from .conftest import setup
from .test_prices import CATALOG, _entry, _nordpool, _rows

UTC = timezone.utc
T0 = datetime(2026, 12, 13, 0, 0, tzinfo=UTC)


def _points(prices: list[float], minutes: int = 60) -> list[tuple[datetime, datetime, float]]:
    d = timedelta(minutes=minutes)
    return [(T0 + i * d, T0 + (i + 1) * d, p) for i, p in enumerate(prices)]


def _h(n: float) -> datetime:
    return T0 + timedelta(hours=n)


def test_best_block_is_contiguous_and_earliest_on_a_tie():
    pts = _points([5, 1, 9, 1, 1, 9, 3, 3])
    b = best_block(pts, 2, True, _h(0))
    assert (b.start, b.end, b.average) == (_h(3), _h(5), 1.0)            # niet 1 + 1 uit elkaar
    assert best_block(pts, 1, True, _h(0)).start == _h(1)                 # gelijk: het vroegste
    assert best_block(pts, 1, False, _h(0)).start == _h(2)
    assert best_block(pts, 9, True, _h(0)) is None                        # langer dan wat bekend is


def test_best_block_may_be_running_but_not_over_and_not_before_the_previous():
    pts = _points([1, 1, 5, 5, 2, 2])
    assert best_block(pts, 2, True, _h(1.5)).start == _h(0)               # loopt nog: mag
    assert best_block(pts, 2, True, _h(2)).start == _h(4)                 # voorbij: niet meer
    assert best_block(pts, 2, True, _h(1.5), not_before=_h(1)).start == _h(4)


def test_best_block_with_quarters_and_a_gap():
    pts = _points([4] * 4 + [1] * 4 + [4] * 4, minutes=15)
    assert best_block(pts, 1, True, _h(0)).start == _h(1)
    gap = [p for p in _points([1] * 8) if p[0] != _h(2)]
    assert best_block(gap, 2, True, _h(0)).start == _h(0)
    assert best_block(gap, 3, True, _h(0)).start == _h(3)


class _Coordinator:
    """Alleen wat PriceCoordinator.block nodig heeft."""

    block = PriceCoordinator.block

    def __init__(self, prices):
        self.prices = prices
        self.data = {date(2026, 12, 13): None}
        self._blocks, self._after = {}, {}

    def day(self, _d):
        return [type("S", (), {"start": s, "end": e, "p": p})() for s, e, p in _points(self.prices)]

    def buy(self, slot):
        return slot.p


def test_running_block_stays_until_it_ends_then_the_next_starts_after_it():
    c = _Coordinator([3, 1, 1, 5, 5, 5, 2, 2])
    assert c.block(CHEAP, 2, _h(0.5)).start == _h(1)                      # nog niet begonnen
    assert c.block(CHEAP, 2, _h(1.5)).start == _h(1)                      # loopt
    c.prices = [3, 1, 1, 5, 5, 5, 0, 0]                                   # goedkoper verderop: blijft staan
    assert c.block(CHEAP, 2, _h(2.5)).start == _h(1)
    nxt = c.block(CHEAP, 2, _h(3))                                        # afgelopen: pas daarna verder
    assert (nxt.start, nxt.end) == (_h(6), _h(8))
    c.prices = [3, 1, 1, 0, 0, 0, 9, 9]                                   # niet terug naar een blok dat al liep
    assert c.block(CHEAP, 2, _h(3.5)).start >= _h(3)
    assert c.block(EXPENSIVE, 1, _h(0)).start == _h(6)


async def test_block_sensors_and_binary_sensors(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0), "2026-12-14": _rows(date(2026, 12, 14), 50.0)})
    await setup(hass, _entry(hass, dynamic_price=True, price_supplier="groen", price_vat=21,
                             price_resolution="kwartier"))
    reg = er.async_get(hass)

    def get(domain, uid):
        return hass.states.get(reg.async_get_entity_id(domain, DOMAIN, uid))

    cheap3 = get("sensor", "msh_block_goedkoop_3h")
    assert cheap3.state.startswith("2026-12-13T23:00:00")                 # morgen 00:00 lokaal
    assert cheap3.attributes["eind"].startswith("2026-12-14T02:00") and cheap3.attributes["uren"] == 3
    assert get("sensor", "msh_block_duur_1h").state.startswith("2026-12-13T22:00:00")   # vandaag 23:00
    assert get("binary_sensor", "msh_block_goedkoop_3h_active").state == "off"
    assert get("binary_sensor", "msh_prices_tomorrow_known").state == "on"
    for h in (1, 2, 3, 4, 6):
        assert get("sensor", f"msh_block_duur_{h}h") and get("binary_sensor", f"msh_block_goedkoop_{h}h_active")

    freezer.move_to("2026-12-14T00:30:01+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert get("binary_sensor", "msh_block_goedkoop_3h_active").state == "on"
    assert get("binary_sensor", "msh_block_duur_1h_active").state == "off"


def test_blocks_card():
    from custom_components.mijnslimhuis.dashboards import build_prijzen

    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit",
           **{f"msh_block_{k}_{h}h": f"sensor.{k}_{h}" for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)}}
    right = build_prijzen(lambda d, u: ids.get(u), apex=True,
                          view={"blocks_back_h": 3, "blocks_span_h": 35})["views"][0]["sections"][1]["cards"]
    card = next(c for c in right if c.get("header", {}).get("title") == "Goedkoopste en duurste uren")
    assert card["span"] == {"start": "hour", "offset": "-3h"} and card["graph_span"] == "35h"
    assert len(card["series"]) == 10 and {s["type"] for s in card["series"]} == {"rangeArea"}
    assert card["series"][0]["name"] == "Goedkoopste 1 uur" and card["series"][1]["name"] == "Duurste 1 uur"
    assert "[t, [4.65, 5.35]]" in card["series"][0]["data_generator"]   # 1 uur bovenaan
    assert "5: '1 uur'" in card["yaxis"][0]["apex_config"]["labels"]["formatter"]
    assert "ct" not in card["apex_config"]["tooltip"]["custom"]          # geen bedragen
    titles = [c.get("header", {}).get("title") for c in right]
    assert titles.index("Goedkoopste en duurste uren") == titles.index("Morgen") + 1


def test_red_never_overlaps_green_and_none_without_room():
    c = _Coordinator([1, 9, 9, 9])
    green, red = c.block(CHEAP, 2, _h(0)), c.block(EXPENSIVE, 2, _h(0))
    assert (green.start, red.start) == (_h(0), _h(2))                     # zonder regel: rood 01:00-03:00
    c = _Coordinator([5, 5, 5, 5])                                        # vlak: niet allebei het vroegste blok
    assert c.block(CHEAP, 2, _h(0)).start == _h(0) and c.block(EXPENSIVE, 2, _h(0)).start == _h(2)
    c = _Coordinator([1, 2, 3])
    assert c.block(CHEAP, 2, _h(0)) and c.block(EXPENSIVE, 2, _h(0)) is None   # geen ruimte: geen rood
    c = _Coordinator([5, 9, 9, 1, 1, 1])
    assert c.block(EXPENSIVE, 2, _h(1.5)).start == _h(1)                  # rood loopt al
    c.prices = [1, 1, 1, 1, 1, 1]
    green = c.block(CHEAP, 2, _h(2))                                      # groen niet in het lopende rood
    assert green.start >= _h(3)


def test_tomorrow_chart_only_when_known():
    from custom_components.mijnslimhuis.dashboards import build_prijzen

    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit",
           "msh_prices_tomorrow_known": "binary_sensor.morgen"}
    right = build_prijzen(lambda d, u: ids.get(u), apex=True)["views"][0]["sections"][1]["cards"]
    tomorrow = next(c for c in right if c.get("header", {}).get("title") == "Morgen")
    note = next(c for c in right if "komen rond 13:00" in c.get("content", ""))
    assert tomorrow["visibility"] == [{"condition": "state", "entity": "binary_sensor.morgen", "state": "on"}]
    assert note["visibility"][0]["state_not"] == "on"


def test_now_in_block_card():
    from custom_components.mijnslimhuis.dashboards import build_prijzen

    ids = {"msh_dynamic_price": "sensor.in", **{f"msh_block_{k}_{h}h_active": f"binary_sensor.{k}_{h}"
                                                  for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)}}
    left = build_prijzen(lambda d, u: ids.get(u), apex=True)["views"][0]["sections"][0]["cards"]
    card = left[0]["content"]
    assert card.startswith("### Nu in blok") and "| | 1 uur | 2 uur | 3 uur | 4 uur | 6 uur |" in card
    assert "is_state('binary_sensor.duur_6', 'on')" in card and "mdi:circle-outline" in card
