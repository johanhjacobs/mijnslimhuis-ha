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


def test_price_chart_is_dutch_and_only_with_a_price_entity():
    cards = build_start(lambda d, u: None, price_entity="sensor.nl_day_ahead_prices_average_price_today")[
        "views"][0]["sections"][0]["cards"]
    c = next(c for c in cards if c["type"] == "custom:apexcharts-card")
    assert c["now"] == {"show": True, "label": "Nu"}
    assert c["header"]["title"] == "Stroomprijs (EUR/kWh)"
    s = c["series"][0]
    assert s["name"] == "Marktprijs" and s["type"] == "column" and s["float_precision"] == 4
    assert s["entity"] == "sensor.nl_day_ahead_prices_average_price_today"
    assert "entity.attributes.prices.map" in s["data_generator"] and "new Date(entry.time)" in s["data_generator"]
    assert c["graph_span"] == "48h" and c["span"] == {"start": "day"} and c["yaxis"] == [{"decimals": 3}]
    assert not any(c["type"] == "custom:apexcharts-card" for c in
                   build_start(lambda d, u: None)["views"][0]["sections"][0]["cards"])


async def test_price_entity_is_found_by_the_prices_attribute(hass):
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.mijnslimhuis.dashboards import _has_resource, _price_entity

    reg = er.async_get(hass)
    cfg = MockConfigEntry(domain="nl_day_ahead_prices")
    cfg.add_to_hass(hass)
    good = [{"time": "2026-12-11T00:00:00+01:00", "price": 0.1}]
    for name, attrs in (("sensor.other_price", {"prices": []}), ("sensor.zz_market", {"prices": good}),
                        ("sensor.nl_day_ahead_prices_average_price_today", {"prices": good}),
                        ("sensor.no_prices", {})):
        reg.async_get_or_create("sensor", "nl_day_ahead_prices", name, suggested_object_id=name[7:], config_entry=cfg)
        hass.states.async_set(name, "0.1", attrs)
    # een sensor van een andere integratie met hetzelfde attribuut telt niet
    reg.async_get_or_create("sensor", "entsoe", "x", suggested_object_id="entsoe_avg")
    hass.states.async_set("sensor.entsoe_avg", "0.1", {"prices": good})
    assert _price_entity(hass) == "sensor.nl_day_ahead_prices_average_price_today"
    assert await _has_resource(hass, "apexchartscard") is False
