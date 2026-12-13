"""Dashboards Start en Systeem."""
import json

from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.helpers.json import json_bytes
from homeassistant.setup import async_setup_component

from custom_components.mijnslimhuis.dashboards import URL_START, URL_SYSTEEM, build_start, build_systeem

from .conftest import setup


def _all(cards, key):
    return [c for c in cards if c.get("type") == key]


def test_start_skips_missing_entities_and_never_crashes():
    cfg = build_start(lambda d, u: None)
    assert cfg["views"][0]["sections"][0]["cards"] == []
    only_power = build_start(lambda d, u: "sensor.x" if u == "msh_net_power" else None)
    assert [c["type"] for c in only_power["views"][0]["sections"][0]["cards"]] == ["gauge"]


def test_start_uses_energy_custom_graph_only_when_available():
    ids = {"msh_solar_energy": "sensor.z", "msh_net_import": "sensor.i", "msh_net_export": "sensor.e"}
    def graph(cards):
        return next(c for c in cards if c["type"] in ("custom:energy-custom-graph-card", "statistics-graph"))

    cards = build_start(lambda d, u: ids.get(u), custom_graph=True)["views"][0]["sections"][0]["cards"]
    cards = [graph(cards)]
    assert cards[0]["type"] == "custom:energy-custom-graph-card"
    assert cards[0]["series"][0]["calculation"]["terms"][1] == {
        "statistic_id": "sensor.e", "operation": "subtract", "stat_type": "change"}
    cards = [graph(build_start(lambda d, u: ids.get(u), custom_graph=False)["views"][0]["sections"][0]["cards"])]
    assert cards[0]["type"] == "statistics-graph"
    # zonder een van de drie bronnen valt hij ook met de kaart terug op de ingebouwde grafiek
    partial = {k: v for k, v in ids.items() if k != "msh_net_export"}
    cards = [graph(build_start(lambda d, u: partial.get(u), custom_graph=True)["views"][0]["sections"][0]["cards"])]
    assert cards[0]["type"] == "statistics-graph"


async def test_custom_graph_detected_from_lovelace_resources(hass):
    from custom_components.mijnslimhuis.dashboards import _has_custom_graph

    assert await async_setup_component(hass, "lovelace", {})
    assert not await _has_custom_graph(hass)
    res = hass.data[LOVELACE_DATA].resources
    await res.async_load()
    res.loaded = True
    await res.async_create_item({"res_type": "module", "url": "/local/community/energy-custom-graph/energycustomgraph.js?v=1"})
    assert await _has_custom_graph(hass)


def test_systeem_admin_fields_hidden_for_other_users():
    ids = {"msh_switch_remote_access": "switch.a", "msh_switch_show_admin_fields": "switch.b",
           "msh_temp_access_until": "sensor.u", "msh_button_temp_access_start": "button.s",
           "msh_button_temp_access_stop": "button.t", "msh_updates_available": "sensor.up"}
    cfg = build_systeem(lambda d, u: ids.get(u), "abc123")
    cards = cfg["views"][0]["sections"][0]["cards"]
    tile = next(c for c in cards if c.get("entity") == "switch.a")
    assert tile["visibility"] == [{"condition": "or", "conditions": [
        {"condition": "user", "users": ["abc123"]},
        {"condition": "state", "entity": "switch.b", "state": "on"}]}]
    json.dumps(cfg)   # moet serialiseerbaar zijn


def test_systeem_without_known_admin_shows_nothing_to_others():
    cfg = build_systeem(lambda d, u: "switch.a" if u == "msh_switch_remote_access" else None, None)
    tile = next(c for c in cfg["views"][0]["sections"][0]["cards"] if c.get("entity") == "switch.a")
    assert tile["visibility"][0]["users"] == ["-"]


async def test_dashboards_are_registered_served_and_removed(hass, entry, admin):
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    boards = hass.data[LOVELACE_DATA].dashboards
    assert URL_START in boards and URL_SYSTEEM in boards
    start = await boards[URL_START].async_load(False)
    assert start["views"][0]["sections"][0]["cards"][0]["type"] == "gauge"
    systeem = await boards[URL_SYSTEEM].async_load(True)
    names = json.dumps(systeem)
    assert "switch.mijn_slim_huis_beheer_op_afstand_toestaan" in names or "switch." in names
    info = await boards[URL_SYSTEEM].async_get_info()
    assert info["mode"] == "yaml"
    assert json.loads(json_bytes(await boards[URL_START].async_json(False)))["title"] == "Start"

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert URL_START not in boards and URL_SYSTEEM not in boards


async def test_custom_graph_detected_from_resource_storage_when_api_fails(hass):
    from unittest.mock import patch

    from homeassistant.helpers.storage import Store

    from custom_components.mijnslimhuis.dashboards import _has_custom_graph

    await Store(hass, 1, "lovelace_resources").async_save(
        {"items": [{"id": "x", "type": "module",
                    "url": "/local/community/energy-custom-graph/energycustomgraph.js?v=1.3.1"}]})
    # geen lovelace geladen: de API-weg faalt, de opslag moet het dan overnemen
    assert await _has_custom_graph(hass) is True
    with patch("homeassistant.helpers.storage.Store.async_load", return_value={"items": []}):
        assert await _has_custom_graph(hass) is False


def _price_cards(prices):
    cards = build_start(lambda d, u: None, prices=prices)["views"][0]["sections"][0]["cards"]
    return [c for c in cards if c["type"] == "custom:apexcharts-card"]


def test_all_in_price_chart_is_dutch_with_threshold_colours():
    (c,) = _price_cards({"all_in": "sensor.avg_all_in", "now": "sensor.cur_all_in", "market": "sensor.m"})
    assert c["header"] == {"show": True, "title": "Stroomprijs", "show_states": True, "colorize_states": True}
    assert c["graph_span"] == "30h" and c["span"] == {"start": "hour", "offset": "-2h"}
    assert c["now"] == {"show": True, "label": "Nu"} and "experimental" not in c
    now, price = c["series"]
    assert now["name"] == "Nu" and now["transform"] == "return x * 100;" and now["show"] == {"in_chart": False, "in_header": True}
    assert price["name"] == "Prijs" and price["type"] == "column" and price["unit"] == " ct/kWh"
    assert "entity.attributes.all_in_prices" in price["data_generator"] and "* 100" in price["data_generator"]
    ranges = c["apex_config"]["plotOptions"]["bar"]["colors"]["ranges"]
    assert [r["from"] for r in ranges] == [-1000, 30, 35, 38]                    # vaste terugval
    assert ranges[0]["to"] == 29.999 and ranges[-1]["to"] == 100000
    # zonder huidige prijs geen kopreeks, wel de grafiek
    (c2,) = _price_cards({"all_in": "sensor.avg_all_in", "now": None, "market": None})
    assert [s["name"] for s in c2["series"]] == ["Prijs"]


def test_price_chart_falls_back_to_the_market_price_and_is_absent_without_prices():
    (c,) = _price_cards({"all_in": None, "now": None, "market": "sensor.m"})
    assert c["header"]["title"] == "Stroomprijs" and c["series"][0]["name"] == "Marktprijs"
    assert _price_cards({"all_in": None, "now": None, "market": None}) == []
    assert _price_cards(None) == []


async def test_price_entities_are_found_by_attributes(hass):
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.mijnslimhuis.dashboards import _has_resource, _price_entities

    reg = er.async_get(hass)
    cfg = MockConfigEntry(domain="nl_day_ahead_prices")
    cfg.add_to_hass(hass)
    good = [{"time": "2026-12-11T00:00:00+01:00", "price": 0.1}]
    for oid, attrs in (
        ("enerprice_nl_day_ahead_prices_average_all_in_price_today", {"all_in_prices": good}),
        ("zz_all_in_other", {"all_in_prices": good}),
        ("enerprice_nl_day_ahead_prices_current_all_in_price", {}),
        ("nl_day_ahead_prices_average_price_today", {"prices": good}),
        ("leeg", {"prices": []}),
    ):
        reg.async_get_or_create("sensor", "nl_day_ahead_prices", oid, suggested_object_id=oid, config_entry=cfg)
        hass.states.async_set(f"sensor.{oid}", "0.1", attrs)
    reg.async_get_or_create("sensor", "entsoe", "x", suggested_object_id="entsoe_avg")    # andere integratie
    hass.states.async_set("sensor.entsoe_avg", "0.1", {"prices": good, "all_in_prices": good})
    assert _price_entities(hass) == {
        "all_in": "sensor.enerprice_nl_day_ahead_prices_average_all_in_price_today",
        "now": "sensor.enerprice_nl_day_ahead_prices_current_all_in_price",
        "market": "sensor.nl_day_ahead_prices_average_price_today",
    }
    assert await _has_resource(hass, "apexchartscard") is False


def test_price_levels_follow_the_prices_shown():
    from custom_components.mijnslimhuis.dashboards import PRICE_COLOURS, price_levels

    cheap_day = [10 + i * 0.5 for i in range(30)]               # 10 .. 24,5 ct
    expensive_day = [x + 20 for x in cheap_day]                 # zelfde vorm, 20 ct duurder
    a, b = price_levels(cheap_day), price_levels(expensive_day)
    assert [c for _, c in a] == list(PRICE_COLOURS)
    assert a[0][0] < -100 and all(round(vb - va, 1) == 20 for (va, _), (vb, _) in zip(a[1:], b[1:]))
    values = sorted(cheap_day)
    for (cut, _), share in zip(a[1:], (0.2, 0.5, 0.8)):          # grens ligt op 20 / 50 / 80 procent
        assert abs(sum(v < cut for v in values) / len(values) - share) < 0.05
    assert price_levels([5.0] * 30)[0][1] == PRICE_COLOURS[0] and len(price_levels([5.0] * 30)) == 1
    assert price_levels([1.0, 2.0])[1][0] == 30                  # te weinig prijzen: vaste terugval
    negatives = price_levels([-5 + i for i in range(30)])
    assert negatives[0][0] < -100 and negatives[1][0] > negatives[0][0]


async def test_window_values_only_use_the_shown_window(hass):
    from datetime import datetime, timedelta, timezone

    from custom_components.mijnslimhuis.dashboards import _window_values

    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    rows = [{"time": (now + timedelta(hours=h)).isoformat(), "price": 0.2 + h / 100} for h in (-5, -2, 0, 28, 29)]
    rows.append({"time": "kapot", "price": "x"})
    hass.states.async_set("sensor.ai", "0.2", {"all_in_prices": rows})
    assert _window_values(hass, "sensor.ai", now) == [18.0, 20.0, 48.0]        # alleen -2 u .. +28 u, in ct
    assert _window_values(hass, "sensor.weg", now) == [] and _window_values(hass, None, now) == []


def test_systeem_has_dynamic_price_section_for_everyone():
    ids = {"msh_switch_dynamic_price": "switch.dyn", "msh_select_price_supplier": "select.lev",
           "msh_select_price_start_chart": "select.graf", "msh_number_price_markup": "number.op",
           "msh_number_price_vat": "number.btw", "msh_switch_price_vat_sell": "switch.btwt",
           "msh_button_tariffs_refresh": "button.ophalen", "msh_button_tariffs_fill": "button.invullen"}
    cfg = build_systeem(lambda d, u: ids.get(u), "abc123")
    cards = cfg["views"][0]["sections"][1]["cards"]
    last = cfg["views"][0]["sections"][-1]["cards"]
    assert any(c.get("heading") == "Computer" for c in last)          # updates en computer als laatste
    fill = next(c for c in cards if c.get("entity") == "button.invullen")
    assert "overschreven" in fill["tap_action"]["confirmation"]["text"]
    assert fill["visibility"] == [{"condition": "state", "entity": "switch.dyn", "state": "on"}]
    tile = next(c for c in cards if c.get("entity") == "switch.dyn")
    assert "visibility" not in tile and tile["features"] == [{"type": "toggle"}]
    sel = next(c for c in cards if c.get("entity") == "select.lev")
    assert sel["features"] == [{"type": "select-options"}]
    assert sel["visibility"] == [{"condition": "state", "entity": "switch.dyn", "state": "on"}]
    nums = next(c for c in cards if c["type"] == "entities")      # intypen, geen 200 keer +/-
    assert nums["visibility"] == [{"condition": "state", "entity": "switch.dyn", "state": "on"}]   # altijd invulbaar
    assert [x["entity"] for x in nums["entities"]] == ["number.op", "number.btw"]
    assert not any("Configureren" in c.get("content", "") for c in cards)
    assert "button.ophalen" not in json.dumps(cfg)               # ophaalknop alleen voor beheer
    assert len(build_systeem(lambda d, u: None, None)["views"][0]["sections"]) == 2
    json.dumps(cfg)


def test_sell_line_is_purple_on_a_white_band_and_not_extended():
    from custom_components.mijnslimhuis.dashboards import SELL_COLOUR, _price_card
    card = _price_card({"all_in": "sensor.in", "now": "sensor.in", "sell": "sensor.uit"})
    lines = [s for s in card["series"] if s.get("type") == "line"]
    # beide paars (hover-punt paars met witte rand); de band wordt via stroke.colors wit getekend
    assert [(s["color"], s["stroke_width"]) for s in lines] == [(SELL_COLOUR, 6), (SELL_COLOUR, 2)]
    assert card["apex_config"]["stroke"]["colors"] == ["#488fc2", "var(--card-background-color, #ffffff)", SELL_COLOUR]
    assert card["apex_config"]["markers"] == {"strokeColors": "var(--card-background-color, #ffffff)", "strokeWidth": 2}
    # inkoop heeft een vaste oranje kleur (stip in de tooltip), ook als "Inkoop nu"
    assert sorted(s["color"] for s in card["series"] if s["entity"] == "sensor.in") == ["#488fc2", "#488fc2"]
    assert all(s["extend_to"] is False and s["curve"] == "straight" for s in lines)
    in_chart = [s for s in card["series"] if s.get("show", {}).get("in_chart", True)]
    assert in_chart.index(lines[0]) == 1 and card["apex_config"]["tooltip"]["enabledOnSeries"] == [0, 2]
    buy_only = _price_card({"all_in": "sensor.in", "now": "sensor.in"})
    assert "enabledOnSeries" not in buy_only["apex_config"]["tooltip"]


def test_bars_touch_with_a_border_in_their_own_colour_and_square_top():
    from custom_components.mijnslimhuis.dashboards import _price_card
    card = _price_card({"all_in": "sensor.in", "now": None})
    bar = card["apex_config"]["plotOptions"]["bar"]
    assert bar["columnWidth"] == "100%" and bar["borderRadius"] == 0          # recht, ook bij kwartieren
    assert bar["colors"]["ranges"]                    # rand en vulling per prijs in dezelfde kleur
    col = next(x for x in card["series"] if x.get("type") == "column")
    assert col["stroke_width"] == 1.5 and col["opacity"] == 0.8 and "color_threshold" not in col


def test_price_chart_axes_cover_buy_and_sell_and_stop_at_the_last_known_price(hass):
    from datetime import datetime, timedelta, timezone

    from custom_components.mijnslimhuis.dashboards import SELL_COLOUR, _price_card, chart_view
    now = datetime(2026, 12, 13, 11, 20, tzinfo=timezone.utc)
    day = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)
    hass.states.async_set("sensor.in", "0.3", {"all_in_prices": [
        {"time": (day + timedelta(minutes=15 * i)).isoformat(), "price": 0.25 + i / 1000} for i in range(96)]})
    hass.states.async_set("sensor.uit", "0.1", {"all_in_prices": [
        {"time": (day + timedelta(minutes=15 * i)).isoformat(), "price": 0.095 + i / 1000} for i in range(96)]})
    view = chart_view(hass, {"all_in": "sensor.in", "sell": "sensor.uit"}, now)
    # venster vanaf 09:00: verkoop 9,5+3,6 = 13,1 ct laagste, inkoop 25+9,5 = 34,5 ct hoogste
    assert view["ymin"] == 11 and view["ymax"] == 37
    assert view["span_h"] == 15                       # 09:00 tot 24:00, morgen nog onbekend
    card = _price_card({"all_in": "sensor.in", "now": "sensor.in", "sell": "sensor.uit", **view})
    assert card["yaxis"][0]["min"] == "~11" and card["yaxis"][0]["max"] == "~37" and card["graph_span"] == "15h"
    assert card["apex_config"]["xaxis"]["axisTicks"]["show"] is True
    start = _price_card({"all_in": "sensor.in", "now": "sensor.in", "sell": "sensor.uit", "span_h": 15})
    assert start["yaxis"][0]["min"] == "|-2|" and start["yaxis"][0]["max"] == "|+2|"   # Start: uit de data zelf
    assert card["apex_config"]["markers"]["strokeColors"] == "var(--card-background-color, #ffffff)"
    assert "filter" in card["series"][-1]["data_generator"]
    assert chart_view(hass, {"all_in": "sensor.niets"}, now) == {}


async def test_prices_summary_renders_ct_with_comma_and_hour_blocks(hass):
    from homeassistant.helpers.template import Template

    from custom_components.mijnslimhuis.dashboards import _summary_md
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    hass.states.async_set("sensor.in", "0.327", {
        "laagste_vandaag": 0.256, "gemiddelde_vandaag": 0.317, "hoogste_vandaag": 0.372,
        "goedkoopste_uur_vandaag": "2026-12-13T03:00:00+00:00", "duurste_uur_vandaag": "2026-12-13T18:00:00+00:00",
        "laagste_morgen": None, "morgen_bekend": False})
    hass.states.async_set("sensor.uit", "0.14", {"hoogste_vandaag": 0.2, "duurste_uur_vandaag": "2026-12-13T18:00:00+00:00"})
    out = Template(_summary_md("sensor.in", "sensor.uit"), hass).async_render(parse_result=False)
    assert "### Vandaag\n| | Inkoop | Verkoop |" in out
    assert "| Nu | 32,7 ct | 14,0 ct |" in out and "| Laagste | 25,6 ct | – |" in out
    assert "| Goedkoopste uur | 04:00–05:00 | – |" in out and "| Duurste uur | 19:00–20:00 | 19:00–20:00 |" in out
    assert "### Morgen" in out and "komen rond 13:00" in out and out.count("| Laagste") == 1
    hass.states.async_set("sensor.in", "0.327", {"morgen_bekend": True, "laagste_morgen": 0.315})
    out = Template(_summary_md("sensor.in", None), hass).async_render(parse_result=False)
    assert out.count("| Laagste") == 2 and "| Laagste | 31,5 ct |" in out and "Verkoop" not in out
    assert "Terugleveren kost nu geld" not in out


async def test_negative_prices_get_a_zero_line_and_a_warning(hass):
    from homeassistant.helpers.template import Template

    from custom_components.mijnslimhuis.dashboards import _negative_cards, _price_card, _summary_md
    card = _price_card({"all_in": "sensor.in", "now": "sensor.in", "sell": "sensor.uit"})
    assert card["apex_config"]["annotations"]["yaxis"][0]["y"] == 0
    assert card["yaxis"][0]["apex_config"] == {"forceNiceScale": True}
    warn = _negative_cards("sensor.in", "sensor.uit")
    assert [c["conditions"][0] for c in warn] == [
        {"condition": "numeric_state", "entity": "sensor.uit", "below": 0},
        {"condition": "numeric_state", "entity": "sensor.in", "below": 0}]
    hass.states.async_set("sensor.in", "0.05", {})
    hass.states.async_set("sensor.uit", "-0.042", {})
    out = Template(_summary_md("sensor.in", "sensor.uit"), hass).async_render(parse_result=False)
    assert "Terugleveren kost nu geld." in out and "(-4,2 ct/kWh)" in out
    assert "Stroom gebruiken levert nu geld op" not in out
    assert Template(warn[0]["card"]["content"], hass).async_render(parse_result=False).startswith(
        "⚠️ **Terugleveren kost nu geld.** De verkoopprijs is negatief (-4,2 ct/kWh)")
