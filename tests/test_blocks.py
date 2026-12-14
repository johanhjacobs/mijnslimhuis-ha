"""Goedkoopste en duurste aaneengesloten uren: berekening, vastzetten van een lopend blok, entiteiten en kaart."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.prices import CHEAP, EXPENSIVE, Block, PriceCoordinator, best_block

from .conftest import setup
from .test_prices import CATALOG, _entry, _nordpool, _rows

UTC = timezone.utc
T0 = datetime(2026, 12, 13, 0, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))   # middernacht lokaal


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
    """Alleen wat PriceCoordinator.blocks nodig heeft (zonder opslag)."""

    blocks = PriceCoordinator.blocks
    block = PriceCoordinator.block
    _load_blocks = PriceCoordinator._load_blocks
    _blocks_to_save = PriceCoordinator._blocks_to_save

    def __init__(self, prices):
        self.prices = prices
        self.data = {date(2026, 12, 13): None}
        self._blocks, self._after, self._planned = {}, {}, {}

    def day(self, _d):
        return [type("S", (), {"start": s, "end": e, "p": p})() for s, e, p in _points(self.prices)]

    def buy(self, slot):
        return slot.p


def _starts(c, kind, hours, now):
    return [b.start for b in c.blocks(kind, hours, now)]


def test_blocks_are_planned_when_new_prices_arrive_and_start_before_13():
    p = [5] * 24
    p[2], p[5], p[20], p[10], p[12] = 1, 2, 0, 9, 8
    c = _Coordinator(p)
    # alleen vandaag bekend: geen grens, heel vandaag (20:00 is het goedkoopst); één blok per kleur
    assert _starts(c, CHEAP, 1, _h(0)) == [_h(20)]
    assert _starts(c, EXPENSIVE, 1, _h(0)) == [_h(10)]
    c.prices[3] = -1                                                      # geen nieuwe dag: alles ligt vast
    assert _starts(c, CHEAP, 1, _h(1)) == [_h(20)]
    c.prices = c.prices + [5] * 24                                        # 13:00: morgen binnen, opnieuw plannen
    c.prices[26], c.prices[40] = -2, -9
    assert _starts(c, CHEAP, 1, _h(7)) == [_h(26)]                        # begin vóór 13:00 morgen (16:00 niet)
    assert _starts(c, EXPENSIVE, 1, _h(7)) == [_h(10)]
    assert _starts(c, CHEAP, 1, _h(26.5)) == [_h(26)]                     # ligt vast
    assert _starts(c, CHEAP, 1, _h(27)) == [_h(40)]                       # klaar, morgen onbekend: heel vandaag
    c = _Coordinator(p)
    assert _starts(c, EXPENSIVE, 1, _h(10.5))[0] == _h(10)
    c.prices = p + [9] * 24                                               # nieuwe prijzen: lopend blok blijft
    assert _starts(c, EXPENSIVE, 1, _h(10.5))[0] == _h(10)


def test_block_is_the_real_best_before_the_limit():
    import random
    rnd = random.Random(7)
    for _ in range(200):
        p = [round(rnd.uniform(-5, 30), 1) for _ in range(48)]
        c = _Coordinator(p)
        for h in (1, 2, 3, 4, 6):
            g, r = c.blocks(CHEAP, h, _h(0.5)), c.blocks(EXPENSIVE, h, _h(0.5))
            pts = _points(c.prices)
            # groen: het echte optimum dat vóór 13:00 morgen begint; rood nooit in groen
            assert g[0].average == best_block(pts, h, True, _h(0.5), before=_h(37)).average
            assert all(b.start < _h(37) for b in g + r)
            assert not any(a.start < b.end and b.start < a.end for a in g for b in r)


def test_new_block_only_with_twelve_hours_of_prices_ahead():
    c = _Coordinator([3, 1, 1, 5] + [4] * 8)                              # 12 uur bekend
    assert c.block(CHEAP, 2, _h(0)).start == _h(1)
    c = _Coordinator([3, 1, 1, 5] + [4] * 8)
    assert c.block(CHEAP, 2, _h(0.5)) is None                             # 11,5 uur vooruit: nog niets kiezen
    c = _Coordinator([4] * 12)
    c._blocks[(CHEAP, 2)] = [Block(_h(0), _h(2), 4.0)]
    assert c.blocks(CHEAP, 2, _h(1)) == [Block(_h(0), _h(2), 4.0)]        # vastgelegd blijft, geen nieuw volgend
    assert c.blocks(CHEAP, 2, _h(2)) == []


async def test_blocks_survive_a_restart():
    c = _Coordinator([3, 1, 1, 5] + [4] * 8)
    first = c.blocks(CHEAP, 2, _h(0))
    saved = c._blocks_to_save()

    class _Store:
        async def async_load(self):
            return saved

        def async_delay_save(self, *_):
            pass

    d = _Coordinator([0] * 12)                                            # na de herstart andere prijzen
    d._store = _Store()
    await d._load_blocks()
    assert d.blocks(CHEAP, 2, _h(0)) == first
    saved.pop("planned")                                                  # ouder opslagformaat (0.21.6b6)
    saved["known"] = {}
    d = _Coordinator([0] * 12)
    d._store = _Store()
    await d._load_blocks()
    assert d.blocks(CHEAP, 2, _h(0)) == first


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
    assert [s["name"] for s in card["series"][:2]] == ["Goedkoopste 1 uur", "Duurste 1 uur"]
    assert not any("volgende" in s["data_generator"] for s in card["series"])   # één groen en één rood per regel
    assert "[t, [4.65, 5.35]]" in card["series"][0]["data_generator"]   # 1 uur bovenaan
    assert "5: '1 uur'" in card["yaxis"][0]["apex_config"]["labels"]["formatter"]
    assert "ct" not in card["apex_config"]["tooltip"]["custom"]          # geen bedragen
    titles = [c.get("header", {}).get("title") for c in right]
    assert titles.index("Goedkoopste en duurste uren") == titles.index("Morgen") + 1


def test_red_never_overlaps_green_and_none_without_room():
    c = _Coordinator([1, 9, 9, 9] + [6] * 8)
    green, red = c.block(CHEAP, 2, _h(0)), c.block(EXPENSIVE, 2, _h(0))
    assert (green.start, red.start) == (_h(0), _h(2))                     # zonder regel: rood 01:00-03:00
    c = _Coordinator([5] * 12)                                            # vlak: niet allebei het vroegste blok
    assert c.block(CHEAP, 2, _h(0)).start == _h(0) and c.block(EXPENSIVE, 2, _h(0)).start == _h(2)
    c = _Coordinator([1] * 12)
    assert c.blocks(CHEAP, 6, _h(0)) == [Block(_h(0), _h(6), 1.0)]
    assert c.blocks(EXPENSIVE, 6, _h(0)) == [Block(_h(6), _h(12), 1.0)]
    c.prices = [1] * 16                                                   # nieuwe prijzen: groen 2 niet in rood 1
    g, r = c.blocks(CHEAP, 6, _h(0)), c.blocks(EXPENSIVE, 6, _h(0))
    assert not any(a.start < b.end and b.start < a.end for a in g for b in r)
    c = _Coordinator([1] * 16)
    c._blocks[(EXPENSIVE, 2)] = [Block(_h(1), _h(3), 9.0)]                # rood loopt al
    assert c.block(CHEAP, 2, _h(2)).start >= _h(3)                        # groen niet in het lopende rood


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


def test_colourblind_colours_everywhere():
    import json as _json
    from custom_components.mijnslimhuis.dashboards import (
        COLOURBLIND_COLOURS, PRICE_COLOURS, build_prijzen, build_systeem, colourblind, price_levels)

    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit",
           **{f"msh_block_{k}_{h}h": f"sensor.{k}_{h}" for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)},
           **{f"msh_block_{k}_{h}h_active": f"binary_sensor.{k}_{h}" for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)}}
    board = build_prijzen(lambda d, u: ids.get(u), apex=True, levels=price_levels(list(range(24))))
    before, after = _json.dumps(board).lower(), _json.dumps(colourblind(board)).lower()
    assert all(c in before for c in PRICE_COLOURS)
    assert not any(c in after for c in PRICE_COLOURS) and all(c in after for c in COLOURBLIND_COLOURS)
    assert '"label": "nu", "color": "#cc79a7"' in after                 # Nu-lijn niet blauw
    systeem = build_systeem(lambda d, u: {"msh_switch_colourblind": "switch.cb", "msh_switch_dynamic_price": "switch.dyn"}.get(u),
                            "admin")
    tile = next(c for s in systeem["views"][0]["sections"] for c in s["cards"] if c.get("entity") == "switch.cb")
    assert {"condition": "user", "users": ["admin"]} in _json.loads(_json.dumps(tile["visibility"]))[1]["conditions"]


def test_reset_forgets_everything():
    c = _Coordinator([3, 1, 1, 5] + [4] * 8)
    c.async_update_listeners = lambda: None
    c.reset_blocks = PriceCoordinator.reset_blocks.__get__(c)
    assert c.block(CHEAP, 2, _h(0)).start == _h(1)
    c.prices = [0, 0] + [4] * 10
    assert c.block(CHEAP, 2, _h(0)).start == _h(1)                        # vast
    c.reset_blocks()
    assert c.block(CHEAP, 2, _h(0)).start == _h(0)                        # opnieuw gekozen


def test_solar_periods_above_threshold_and_row_on_the_card():
    from custom_components.mijnslimhuis.dashboards import _blocks_card
    from custom_components.mijnslimhuis.solar_forecast import periods_above

    w = {_h(i): (_h(i + 1), v) for i, v in enumerate([0, 500, 1200, 2500, 900, 1500])}
    # lijn door de midden van de periodes, snijpunten precies (zelfde lijn als in de prijsgrafieken)
    m = timedelta(minutes=1)
    assert [(round((a - T0) / m, 2), round((b - T0) / m, 2)) for a, b in periods_above(w, 1000)] == [
        (132.86, 266.25), (280.0, 340.0)]
    ids = {**{f"msh_block_{k}_{h}h": f"sensor.{k}_{h}" for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)},
           "msh_solar_above": "binary_sensor.zon"}
    card = _blocks_card(lambda d, u: ids.get(u))
    assert card["series"][0]["name"] == "Zon" and "periodes || [])[0]" in card["series"][0]["data_generator"]
    fmt = card["yaxis"][0]["apex_config"]["labels"]["formatter"]
    assert card["yaxis"][0]["max"] == 7 and "1: 'Zon'" in fmt and "6: '1 uur'" in fmt     # zon onderaan


async def test_solcast_detailed_forecast(hass):
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.mijnslimhuis.solar_forecast import forecast_watts, periods_above

    MockConfigEntry(domain="solcast_solar").add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "solcast_solar", "today", suggested_object_id="solcast_today")
    hass.states.async_set("sensor.solcast_today", "12", {"detailedForecast": [
        {"period_start": "2026-12-15T11:00:00+01:00", "pv_estimate": 0.8},
        {"period_start": "2026-12-15T11:30:00+01:00", "pv_estimate": 1.4},
        {"period_start": "2026-12-15T12:00:00+01:00", "pv_estimate": 1.1},
        {"period_start": "2026-12-15T12:30:00+01:00", "pv_estimate": 0.6}]})
    (start, end), = periods_above(forecast_watts(hass), 1000)
    assert (start.hour, start.minute, end.hour, end.minute) == (11, 25, 12, 21)          # half uur, kW -> W


def test_solar_band_on_price_charts_has_room_above_the_prices():
    from custom_components.mijnslimhuis.dashboards import build_prijzen, solar_room

    assert solar_room(0, 40, 0) == (0, 0.0)                         # geen zon: geen ruimte
    assert solar_room(0, 40, 500) == (10, 0.02)                     # hoogste verwachting vult de strook
    assert solar_room(-20, 60, 4000) == (20, 0.005)                 # kwart van de prijshoogte
    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit",
           "msh_solar_above": "binary_sensor.zon", "msh_solar_today": "sensor.zv",
           "msh_forecast_today_remaining": "sensor.zr", "msh_forecast_tomorrow": "sensor.zm"}
    view = {"ymin": 0, "ymax": 40, "solar_max_w": 5000}
    cards = str(build_prijzen(lambda d, u: ids.get(u), True, view=view))
    assert cards.count("'name': 'Zon ', 'type': 'area'") == 2              # vandaag en morgen
    assert "'max': '~50'" in cards and "v > 40 + 0.01" in cards
    # omgekeerde zon-as: 5000 W precies op de bovenkant van de prijzen (40 van 50 ct)
    assert "{'id': 'zon', 'show': False, 'min': 0, 'max': 25000, 'apex_config': {'reversed': True}}" in cards
    assert "seriesIndex === 3" in cards and "' kW'" in cards                          # vermogen in de tooltip
    assert "' W ≈ '" in cards and "states['sensor.zm']" in cards                   # kWh-totalen
    plain = str(build_prijzen(lambda d, u: ids.get(u), True, view={**view, "solar_max_w": 0}))
    assert "'name': 'Zon'" not in plain and "'max': '~40'" in plain
