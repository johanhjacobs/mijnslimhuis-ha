"""Dynamische stroomprijzen: beursprijs uit Nord Pool, opslag en btw van mijnslimhuis.nl of de klant."""
from datetime import date, datetime, timedelta, timezone

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.tarieven import Tariffs, buy_price, parse_catalog, resolve, sell_price

from .conftest import setup

TZ = timezone(timedelta(hours=1))      # december: CET

CATALOG = {
    "versie": 1, "bijgewerkt": "2026-12-13",
    "energiebelasting": {"2026": 0.11085, "2027": 0.1},
    "standaard": {"inkoopopslag": 0.025, "terugleveropslag": -0.01, "btw": 21, "btw_teruglevering": True},
    "leveranciers": [
        {"id": "groen", "naam": "Groen Stroom", "inkoopopslag": 0.018, "terugleveropslag": -0.02,
         "btw_teruglevering": False, "geldig_vanaf": "2026-01-01"},
        {"id": "groen", "naam": "Groen Stroom", "inkoopopslag": 0.03, "terugleveropslag": -0.03,
         "btw_teruglevering": False, "geldig_vanaf": "2027-01-01"},
        {"id": "kapot", "naam": "Zonder opslag"},
        "geen dict",
    ],
}


def _rows(day: date, base: float) -> list[dict]:
    """96 kwartieren zoals nordpool.get_prices_for_date ze geeft: EUR/MWh, oplopend vanaf base."""
    start = datetime(day.year, day.month, day.day, tzinfo=TZ)
    return [
        {"start": (start + timedelta(minutes=15 * i)).isoformat(),
         "end": (start + timedelta(minutes=15 * (i + 1))).isoformat(), "price": base + i}
        for i in range(96)
    ]


def _nordpool(hass, prices: dict[str, list] | None) -> list[str]:
    """Nep-Nord Pool: een geladen config entry en de actie get_prices_for_date."""
    np = MockConfigEntry(domain="nordpool", data={"areas": ["NL"], "currency": "EUR"})
    np.add_to_hass(hass)
    np.mock_state(hass, ConfigEntryState.LOADED)
    asked: list[str] = []

    async def get_prices(call):
        asked.append(call.data["date"])
        assert call.data["areas"] == ["NL"] and call.data["currency"] == "EUR"
        assert call.data["config_entry"] == np.entry_id
        return {"NL": (prices or {}).get(call.data["date"], [])}

    hass.services.async_register("nordpool", "get_prices_for_date", get_prices,
                                 supports_response=SupportsResponse.ONLY)
    return asked


def _entry(hass, **options) -> MockConfigEntry:
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options=options)
    e.add_to_hass(hass)
    return e


def _state(hass, uid: str):
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, uid)
    return hass.states.get(eid) if eid else None


# ---- rekenen en het bestand van mijnslimhuis.nl ----
def test_buy_and_sell_formula():
    # beursprijs zonder btw, btw-percentage erover; opslagen en energiebelasting al incl. btw
    t = Tariffs(markup_buy=0.02, markup_sell=-0.01, energy_tax=0.11085, vat=21, vat_sell=True, supplier=None)
    assert buy_price(0.10, t) == round(0.10 * 1.21 + 0.02 + 0.11085, 5)
    assert sell_price(0.10, t) == round(0.10 * 1.21 - 0.01, 5)
    no_vat = Tariffs(0.02, -0.01, 0.11085, 21, False, None)
    assert sell_price(0.10, no_vat) == 0.09
    assert sell_price(-0.05, no_vat) == -0.06                    # negatieve beursprijs: je betaalt
    assert buy_price(0.10, Tariffs(0.02, 0, 0.11085, 9, False, None)) == round(0.10 * 1.09 + 0.02 + 0.11085, 5)


def test_catalog_is_parsed_leniently_and_picks_the_valid_tariff():
    cat = parse_catalog(CATALOG)
    assert cat.choices() == {"groen": "Groen Stroom"}             # kapotte regels overgeslagen
    assert cat.supplier("groen", date(2026, 12, 31)).inkoopopslag == 0.018
    assert cat.supplier("groen", date(2027, 1, 1)).inkoopopslag == 0.03     # wijziging per 1 januari
    assert cat.energy_tax_for(date(2026, 6, 1)) == 0.11085 and cat.energy_tax_for(date(2028, 1, 1)) == 0.1
    assert parse_catalog(None).energy_tax_for(date(2026, 1, 1)) == 0.11085   # ingebouwde terugval
    assert parse_catalog({"energiebelasting": {"x": "y"}, "leveranciers": "nee"}).suppliers == []


def test_resolve_supplier_own_values_and_defaults():
    cat = parse_catalog(CATALOG)
    day = date(2026, 12, 13)
    own = resolve({}, cat, day)                                    # niets ingevuld: standaard van de website
    assert (own.markup_buy, own.markup_sell, own.vat, own.vat_sell, own.supplier) == (0.025, -0.01, 21, True, None)
    mine = resolve({"price_markup": 0.04, "price_markup_sell": 0.0, "price_vat": 9, "price_vat_sell": False}, cat, day)
    assert (mine.markup_buy, mine.markup_sell, mine.vat, mine.vat_sell) == (0.04, 0.0, 9, False)
    sup = resolve({"price_supplier": "groen"}, cat, day)              # niets ingevuld: van de leverancier
    assert (sup.markup_buy, sup.markup_sell, sup.vat_sell, sup.supplier) == (0.018, -0.02, False, "Groen Stroom")
    edited = resolve({"price_supplier": "groen", "price_markup": 0.5}, cat, day)   # klant past aan: dat gaat voor
    assert (edited.markup_buy, edited.markup_sell, edited.supplier) == (0.5, -0.02, "Groen Stroom")
    gone = resolve({"price_supplier": "bestaat_niet", "price_markup": 0.04}, cat, day)
    assert gone.markup_buy == 0.04 and gone.supplier is None      # leverancier verdwenen: eigen waarden


# ---- in Home Assistant ----
async def test_sensors_show_buy_and_sell_today_and_tomorrow(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")                 # na 13:00: morgen is al bekend
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    asked = _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0),
                             "2026-12-14": _rows(date(2026, 12, 14), 50.0)})
    entry = _entry(hass, dynamic_price=True, price_supplier="groen", price_vat=21, price_resolution="kwartier")
    await setup(hass, entry)

    t = Tariffs(0.018, -0.02, 0.11085, 21, False, "Groen Stroom")
    buy, sell = _state(hass, "msh_dynamic_price"), _state(hass, "msh_dynamic_price_sell")
    # 13:15-13:30 is kwartier 53: 80 + 53 = 133 EUR/MWh
    assert float(buy.state) == buy_price(0.133, t) and float(sell.state) == sell_price(0.133, t)
    a = buy.attributes
    assert a["beursprijs"] == 0.133 and a["opslag"] == 0.018 and a["energiebelasting"] == 0.11085 and a["btw"] == 21
    assert a["leverancier"] == "Groen Stroom" and sell.attributes["btw"] == 0.0
    assert len(a["vandaag"]) == 96 and len(a["morgen"]) == 96 and a["morgen_bekend"] is True
    assert set(a["vandaag"][0]) == {"start", "eind", "prijs"} and len(a["all_in_prices"]) == 192
    assert a["laagste_vandaag"] == buy_price(0.08, t) and a["hoogste_vandaag"] == buy_price(0.175, t)
    assert a["goedkoopste_uur_vandaag"].startswith("2026-12-12T23:00") and a["duurste_uur_morgen"].startswith("2026-12-14T22:00")
    assert buy.attributes["unit_of_measurement"] == "EUR/kWh"
    assert sorted(asked) == ["2026-12-12", "2026-12-13", "2026-12-14"]   # gisteren één keer

    # volgend kwartier: nieuwe prijs, zonder opnieuw te vragen
    freezer.move_to("2026-12-13T13:30:01+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(_state(hass, "msh_dynamic_price").state) == buy_price(0.134, t)
    assert len(asked) == 3


async def test_tomorrow_is_asked_only_in_the_afternoon(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, status=404)            # website niet bereikbaar: ingebouwde waarden
    asked = _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    await setup(hass, _entry(hass, dynamic_price=True))
    assert asked == ["2026-12-13", "2026-12-12"]
    a = _state(hass, "msh_dynamic_price").attributes
    assert a["morgen"] == [] and a["morgen_bekend"] is False
    assert a["opslag"] == 0.02 and a["btw"] == 21.0 and a["leverancier"] == "zelf ingevuld"

    freezer.move_to("2026-12-13T12:31:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert asked == ["2026-12-13", "2026-12-12", "2026-12-14"]    # morgen gevraagd, nog leeg; gisteren niet opnieuw
    assert _state(hass, "msh_dynamic_price").attributes["morgen"] == []


async def test_without_nordpool_a_repair_and_the_rest_keeps_working(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert _state(hass, "msh_dynamic_price").state == "unavailable"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "nordpool_missing") is not None


async def test_switching_off_removes_sensors_and_nothing_is_asked(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    asked = _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass)
    await setup(hass, entry)
    assert _state(hass, "msh_dynamic_price") is None and asked == [] and aioclient_mock.call_count == 0

    hass.config_entries.async_update_entry(entry, options={"dynamic_price": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, "msh_dynamic_price") is not None and _state(hass, "msh_dynamic_price_sell") is not None

    hass.config_entries.async_update_entry(entry, options={"dynamic_price": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    assert reg.async_get_entity_id("sensor", DOMAIN, "msh_dynamic_price") is None
    assert reg.async_get_entity_id("sensor", DOMAIN, "msh_dynamic_price_sell") is None


async def test_options_flow_has_a_price_step_with_suppliers_from_the_website(hass, entry, admin, aioclient_mock):
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "price_markup" not in {str(k) for k in result["data_schema"].schema}
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input={"dynamic_price": True})
    assert result["step_id"] == "prices"
    schema = {str(k): v for k, v in result["data_schema"].schema.items()}
    assert {"price_start_chart", "price_supplier", "price_markup", "price_markup_sell", "price_vat", "price_vat_sell"} <= set(schema)
    assert [o["value"] for o in schema["price_supplier"].config["options"]] == ["eigen", "groen"]
    defaults = {str(k): k.default() for k in result["data_schema"].schema}
    assert defaults["price_markup"] == 0.025 and defaults["price_start_chart"] == "beide"   # standaard van de website
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"price_supplier": "groen", "price_start_chart": "verkoop", "price_vat": 9}
    )
    assert result["type"] == "create_entry"
    assert entry.options["dynamic_price"] is True and entry.options["price_supplier"] == "groen"
    assert entry.options["price_start_chart"] == "verkoop" and entry.options["price_vat"] == 9


async def test_options_flow_without_dynamic_price_has_one_step(hass, entry, admin):
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input={"dynamic_price": False})
    assert result["type"] == "create_entry" and entry.options["dynamic_price"] is False


# ---- dashboards ----
def test_start_chart_buy_sell_or_both():
    from custom_components.mijnslimhuis.dashboards import build_start, chart_prices

    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit"}
    r = lambda d, u: ids.get(u)  # noqa: E731

    def card(mode):
        cards = build_start(lambda d, u: None, prices=chart_prices(r, mode))["views"][0]["sections"][0]["cards"]
        (c,) = [c for c in cards if c["type"] == "custom:apexcharts-card"]
        return c

    both = card("beide")
    assert [s["name"] for s in both["series"]] == ["Inkoop nu", "Verkoop nu", "Inkoop", "Verkoop (rand)", "Verkoop"]
    assert both["series"][3]["entity"] == "sensor.uit" and both["series"][3]["type"] == "line"
    assert both["yaxis"][0]["min"] == "|-2|"                      # uit de data: verkoop kan negatief zijn
    buy = card("inkoop")
    assert [s["entity"] for s in buy["series"]] == ["sensor.in", "sensor.in"] and buy["header"]["title"] == "Stroomprijs"
    sell = card("verkoop")
    assert sell["header"]["title"] == "Stroomprijs verkoop" and {s["entity"] for s in sell["series"]} == {"sensor.uit"}
    # alleen verkoop: paarse waarde en paarse lijn op witte band, geen gekleurde inkoopbalken
    assert [(s["name"], s.get("type"), s.get("color")) for s in sell["series"]] == [
        ("Verkoop nu", None, "#a280db"), ("Verkoop (rand)", "line", "#a280db"), ("Verkoop", "line", "#a280db")]
    assert sell["apex_config"]["stroke"]["colors"] == ["var(--card-background-color, #ffffff)", "#a280db"]
    assert "color_threshold" not in str(sell) and sell["apex_config"]["tooltip"]["enabledOnSeries"] == [1]
    assert chart_prices(lambda d, u: None) is None


async def test_start_chart_prefers_own_price_over_enerprice(hass):
    from custom_components.mijnslimhuis.dashboards import _chart_prices

    reg = er.async_get(hass)
    other = MockConfigEntry(domain="nl_day_ahead_prices")
    other.add_to_hass(hass)
    good = [{"time": "2026-12-13T00:00:00+01:00", "price": 0.1}]
    reg.async_get_or_create("sensor", "nl_day_ahead_prices", "a", suggested_object_id="average_all_in_price_today",
                            config_entry=other)
    hass.states.async_set("sensor.average_all_in_price_today", "0.1", {"all_in_prices": good})
    assert _chart_prices(hass)["all_in"] == "sensor.average_all_in_price_today"
    reg.async_get_or_create("sensor", DOMAIN, "msh_dynamic_price", suggested_object_id="msh_in")
    assert _chart_prices(hass, "inkoop") == {"all_in": "sensor.msh_in", "now": "sensor.msh_in", "market": None}


def test_prices_dashboard():
    """Stroomprijzen is één eigen kaart (geen ApexCharts) met de entiteit-id's in de configuratie."""
    from custom_components.mijnslimhuis.dashboards import PRICES_CARD, build_prijzen

    ids = {"msh_dynamic_price": "sensor.in", "msh_dynamic_price_sell": "sensor.uit",
           "msh_solar_above": "binary_sensor.zon", "msh_switch_colourblind": "switch.cb",
           **{f"msh_block_{k}_{h}h": f"sensor.{k}_{h}" for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)}}
    cfg = build_prijzen(lambda d, u: ids.get(u))
    view = cfg["views"][0]
    assert cfg["title"] == "Stroomprijzen" and view["path"] == "stroomprijzen" and view["type"] == "panel"
    card, = view["cards"]
    assert card["type"] == f"custom:{PRICES_CARD}" and "apexcharts" not in str(cfg)
    assert card["buy"] == "sensor.in" and card["sell"] == "sensor.uit" and card["solar"] == "binary_sensor.zon"
    assert card["colourblind"] == "switch.cb" and card["link"] == "https://mijnslimhuis.nl/stroomtarieven"
    assert card["blocks"][0] == {"hours": 1, "cheap": "sensor.goedkoop_1", "dear": "sensor.duur_1"}
    assert [b["hours"] for b in card["blocks"]] == [1, 2, 3, 4, 6]
    off = build_prijzen(lambda d, u: None)["views"][0]
    assert "staan uit" in off["sections"][0]["cards"][0]["content"]


def test_prices_card_ships_with_the_integration():
    """De kaart en Lit zitten in frontend/ en de kaart laadt Lit relatief (geen CDN, geen HACS)."""
    from custom_components.mijnslimhuis.dashboards import CARDS_DIR, PRICES_CARD

    js = (CARDS_DIR / f"{PRICES_CARD}.js").read_text(encoding="utf-8")
    assert 'from "./lit.js"' in js and f'customElements.define("{PRICES_CARD}"' in js
    assert "http" not in js.split("import")[1].split(";")[0]
    assert "LitElement" in (CARDS_DIR / "lit.js").read_text(encoding="utf-8")


async def test_prices_card_is_loaded_in_the_frontend(hass):
    from homeassistant.setup import async_setup_component

    from custom_components.mijnslimhuis.dashboards import PRICES_CARD, _async_register_cards

    await async_setup_component(hass, "frontend", {})
    remove = await _async_register_cards(hass)
    urls = list(hass.data["frontend_extra_module_url"].urls)
    assert any(u.startswith(f"/mijnslimhuis_static/{PRICES_CARD}.js?v=") for u in urls)
    remove()
    assert not any(PRICES_CARD in u for u in hass.data["frontend_extra_module_url"].urls)



async def test_prices_dashboard_registered_only_when_switched_on(hass, admin, aioclient_mock, freezer):
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.setup import async_setup_component

    from custom_components.mijnslimhuis.dashboards import URL_PRIJZEN

    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    assert await async_setup_component(hass, "lovelace", {})
    entry = _entry(hass)
    await setup(hass, entry)
    assert URL_PRIJZEN not in hass.data[LOVELACE_DATA].dashboards
    hass.config_entries.async_update_entry(entry, options={"dynamic_price": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    board = hass.data[LOVELACE_DATA].dashboards[URL_PRIJZEN]
    cfg = await board.async_load(False)
    assert cfg["title"] == "Stroomprijzen"


def test_published_file_in_docs_parses():
    import json
    from pathlib import Path

    raw = json.loads((Path(__file__).parent.parent / "docs" / "stroomtarieven.json").read_text())
    cat = parse_catalog(raw)
    assert len(cat.choices()) == len(raw["leveranciers"]) >= 5 and cat.peildatum == date(2026, 12, 13)
    assert all(0 <= s.inkoopopslag < 0.05 and -0.05 < s.terugleveropslag < 0.05 for s in cat.suppliers)


def test_example_file_in_docs_parses():
    import json
    from pathlib import Path

    raw = json.loads((Path(__file__).parent.parent / "docs" / "stroomtarieven-voorbeeld.json").read_text())
    cat = parse_catalog(raw)
    assert cat.choices() == {"voorbeeld-energie": "Voorbeeld Energie"}
    assert cat.supplier("voorbeeld-energie", date(2027, 1, 1)).inkoopopslag == 0.0242


async def test_refresh_button_shows_the_peildatum_and_fetches_again(hass, admin, aioclient_mock, freezer):
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG | {"peildatum": "2026-12-10"})
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, dynamic_price=True, price_supplier="groen")
    await setup(hass, entry)
    st = hass.states.get("button.mijn_slim_huis_stroomtarieven_ophalen")
    assert st.attributes["friendly_name"].endswith("Dynamische prijzen ophalen bij mijnslimhuis.nl, peildatum 10-12-2026")
    assert aioclient_mock.call_count == 1

    # Mijn Slim Huis zet een nieuwe versie neer; de knop haalt hem meteen op (niet pas morgen)
    new = CATALOG | {"peildatum": "2026-12-13"}
    new["leveranciers"] = [dict(CATALOG["leveranciers"][0], inkoopopslag=0.05)]
    aioclient_mock.clear_requests()
    aioclient_mock.get(STROOMTARIEVEN_URL, json=new)
    await hass.services.async_call("button", "press", {"entity_id": st.entity_id}, blocking=True)
    await hass.async_block_till_done()
    st = hass.states.get("button.mijn_slim_huis_stroomtarieven_ophalen")
    assert st.attributes["friendly_name"].endswith("peildatum 13-12-2026") and st.attributes["peildatum"] == "2026-12-13"
    assert _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.05

    aioclient_mock.clear_requests()
    aioclient_mock.get(STROOMTARIEVEN_URL, status=500)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("button", "press", {"entity_id": st.entity_id}, blocking=True)
    assert _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.05     # bewaarde tarieven blijven

    hass.config_entries.async_update_entry(entry, options={"dynamic_price": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get_entity_id("button", DOMAIN, "msh_button_tariffs_refresh") is None


# ---- zelf aan/uit en kiezen op het dashboard Systeem ----
def _eid(hass, domain: str, uid: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, uid)


async def test_switch_on_dashboard_turns_dynamic_price_on_and_off(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass)
    await setup(hass, entry)
    switch = _eid(hass, "switch", "msh_switch_dynamic_price")
    assert hass.states.get(switch).state == "off"
    assert _eid(hass, "select", "msh_select_price_supplier") is None

    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["dynamic_price"] is True and entry.state is ConfigEntryState.LOADED
    assert hass.states.get(switch).state == "on" and _state(hass, "msh_dynamic_price") is not None
    assert _eid(hass, "select", "msh_select_price_supplier") and _eid(hass, "button", "msh_button_tariffs_refresh")

    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["dynamic_price"] is False and hass.states.get(switch).state == "off"
    assert _state(hass, "msh_dynamic_price") is None
    assert _eid(hass, "select", "msh_select_price_supplier") is None
    assert _eid(hass, "select", "msh_select_price_start_chart") is None


async def test_selects_change_supplier_and_start_chart(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    sup = _eid(hass, "select", "msh_select_price_supplier")
    chart = _eid(hass, "select", "msh_select_price_start_chart")
    st = hass.states.get(sup)
    assert st.state == "Eigen opslag" and st.attributes["options"] == ["Eigen opslag", "Groen Stroom"]
    assert hass.states.get(chart).state == "beide"

    await hass.services.async_call("select", "select_option", {"entity_id": sup, "option": "Groen Stroom"}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["price_supplier"] == "groen" and hass.states.get(sup).state == "Groen Stroom"
    buy = _state(hass, "msh_dynamic_price")
    assert buy.attributes["leverancier"] == "Groen Stroom" and buy.attributes["opslag"] == 0.018

    await hass.services.async_call("select", "select_option", {"entity_id": chart, "option": "verkoop"}, blocking=True)
    assert entry.options["price_start_chart"] == "verkoop" and entry.options["dynamic_price"] is True


async def test_hourly_resolution_averages_quarters_and_follows_the_supplier(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    catalog = {**CATALOG, "standaard": {**CATALOG["standaard"], "resolutie": "uur"}}
    catalog["leveranciers"] = [{**CATALOG["leveranciers"][0], "resolutie": "kwartier"}]
    aioclient_mock.get(STROOMTARIEVEN_URL, json=catalog)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, dynamic_price=True)            # eigen opslag: standaard = per uur
    await setup(hass, entry)
    own = Tariffs(0.025, -0.01, 0.11085, 21, True, None)
    buy = _state(hass, "msh_dynamic_price")
    # 13:00-14:00 = kwartieren 52..55: gemiddeld 80 + 53,5 = 133,5 EUR/MWh
    assert buy.attributes["beursprijs"] == 0.1335 and float(buy.state) == buy_price(0.1335, own)
    assert len(buy.attributes["vandaag"]) == 24 and buy.attributes["afrekening"] == "per uur"

    res = er.async_get(hass).async_get_entity_id("select", DOMAIN, "msh_select_price_resolution")
    assert hass.states.get(res).state == "uur"          # geen "zoals de leverancier" meer: vastgelegd
    assert entry.options["price_resolution"] == "uur" and "leverancier" not in hass.states.get(res).attributes["options"]
    sup = er.async_get(hass).async_get_entity_id("select", DOMAIN, "msh_select_price_supplier")
    await hass.services.async_call("select", "select_option", {"entity_id": sup, "option": "Groen Stroom"}, blocking=True)
    await hass.async_block_till_done()
    assert len(_state(hass, "msh_dynamic_price").attributes["vandaag"]) == 96   # Groen rekent per kwartier

    await hass.services.async_call("select", "select_option", {"entity_id": res, "option": "uur"}, blocking=True)
    await hass.async_block_till_done()
    buy = _state(hass, "msh_dynamic_price")
    assert len(buy.attributes["vandaag"]) == 24 and buy.attributes["beursprijs"] == 0.1335


async def test_own_markup_and_vat_can_be_set_on_the_dashboard(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, dynamic_price=True, price_resolution="kwartier")
    await setup(hass, entry)
    markup = _eid(hass, "number", "msh_number_price_markup")
    sell = _eid(hass, "number", "msh_number_price_markup_sell")
    vat = _eid(hass, "number", "msh_number_price_vat")
    vat_sell = _eid(hass, "switch", "msh_switch_price_vat_sell")
    # nog niets ingevuld: de standaard van de website, getoond in ct/kWh
    assert float(hass.states.get(markup).state) == 2.5 and float(hass.states.get(sell).state) == -1.0
    assert float(hass.states.get(vat).state) == 21 and hass.states.get(vat_sell).state == "on"

    for eid, value in ((markup, 3.1), (sell, -0.5), (vat, 9)):
        await hass.services.async_call("number", "set_value", {"entity_id": eid, "value": value}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": vat_sell}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.031 and entry.options["price_markup_sell"] == -0.005
    assert entry.options["price_vat"] == 9 and entry.options["price_vat_sell"] is False
    t = Tariffs(0.031, -0.005, 0.11085, 9, False, None)
    buy, sold = _state(hass, "msh_dynamic_price"), _state(hass, "msh_dynamic_price_sell")
    assert float(buy.state) == buy_price(0.133, t) and float(sold.state) == sell_price(0.133, t)

    hass.config_entries.async_update_entry(entry, options={**entry.options, "dynamic_price": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _eid(hass, "number", "msh_number_price_markup") is None and _eid(hass, "switch", "msh_switch_price_vat_sell") is None


async def test_supplier_fills_markups_customer_edits_and_button_fetches_again(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    # oude installatie: leverancier gekozen, opslagen nog niet overgenomen -> bij het starten één keer invullen
    entry = _entry(hass, dynamic_price=True, price_supplier="groen", price_markup=0.02)
    await setup(hass, entry)
    assert entry.options["price_markup"] == 0.018 and entry.options["price_filled"] is True
    markup = _eid(hass, "number", "msh_number_price_markup")
    assert float(hass.states.get(markup).state) == 1.8

    await hass.services.async_call("number", "set_value", {"entity_id": markup, "value": 2.4}, blocking=True)
    await hass.async_block_till_done()
    buy = _state(hass, "msh_dynamic_price")
    assert entry.options["price_markup"] == 0.024 and buy.attributes["opslag"] == 0.024
    assert buy.attributes["leverancier"] == "Groen Stroom"

    # herstarten houdt de aanpassing
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.024

    # knop: opnieuw ophalen en de opslagen van de leverancier invullen
    await hass.services.async_call("button", "press", {"entity_id": "button.mijn_slim_huis_stroomtarieven_ophalen"},
                                   blocking=True)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.018 and _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.018


async def test_switching_supplier_back_restores_what_the_customer_filled_in(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    sup = _eid(hass, "select", "msh_select_price_supplier")
    markup = _eid(hass, "number", "msh_number_price_markup")

    async def pick(option):
        await hass.services.async_call("select", "select_option", {"entity_id": sup, "option": option}, blocking=True)
        await hass.async_block_till_done()

    async def set_markup(ct):
        await hass.services.async_call("number", "set_value", {"entity_id": markup, "value": ct}, blocking=True)
        await hass.async_block_till_done()

    await set_markup(3.3)                         # eigen opslag
    await pick("Groen Stroom")                    # nog nooit gekozen: waarden van de website
    assert float(hass.states.get(markup).state) == 1.8
    await set_markup(1.9)                         # aangepast voor Groen
    await pick("Eigen opslag")                    # terug: eigen getal komt terug
    assert float(hass.states.get(markup).state) == 3.3
    await pick("Groen Stroom")                    # en Groen houdt de aanpassing
    assert float(hass.states.get(markup).state) == 1.9
    assert _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.019


async def test_new_tariffs_from_the_website_follow_unless_the_customer_edited(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0), "2026-12-14": _rows(date(2026, 12, 14), 80.0)})
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    sup = _eid(hass, "select", "msh_select_price_supplier")
    await hass.services.async_call("select", "select_option", {"entity_id": sup, "option": "Groen Stroom"}, blocking=True)
    sell = _eid(hass, "number", "msh_number_price_markup_sell")
    await hass.services.async_call("number", "set_value", {"entity_id": sell, "value": -1.5}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.018 and entry.options["price_markup_sell"] == -0.015

    # kwartaalupdate op de website: Groen wordt duurder
    new = {**CATALOG, "leveranciers": [{**CATALOG["leveranciers"][0], "inkoopopslag": 0.021, "terugleveropslag": -0.025}]}
    aioclient_mock.clear_requests()
    aioclient_mock.get(STROOMTARIEVEN_URL, json=new)
    freezer.move_to("2026-12-14T09:00:00+01:00")              # volgende dag: dagelijkse ronde
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.021             # niet aangepast door de klant: volgt
    assert entry.options["price_markup_sell"] == -0.015       # wel aangepast: blijft staan

    reg = er.async_get(hass)
    btn = reg.async_get(reg.async_get_entity_id("button", DOMAIN, "msh_button_tariffs_refresh"))
    assert btn.entity_category == "config"                     # alleen voor beheer

    # klantknop: alles weer volgens mijnslimhuis.nl, ook wat de klant zelf had aangepast
    fill = reg.async_get_entity_id("button", DOMAIN, "msh_button_tariffs_fill")
    assert reg.async_get(fill).entity_category is None
    hass.config_entries.async_update_entry(entry, options={**entry.options, "price_vat": 9.0,
                                                          "price_vat_sell": False, "price_resolution": "kwartier"})
    await hass.services.async_call("button", "press", {"entity_id": fill}, blocking=True)
    await hass.async_block_till_done()
    assert entry.options["price_markup"] == 0.021 and entry.options["price_markup_sell"] == -0.025
    assert entry.options["price_vat"] == 21.0 and entry.options["price_resolution"] == "uur"   # zoals Groen afrekent
    assert entry.options["price_vat_sell"] is CATALOG["leveranciers"][0].get("btw_teruglevering", True)
    await hass.services.async_call("select", "select_option", {"entity_id": sup, "option": "Eigen opslag"}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("button", "press", {"entity_id": fill}, blocking=True)


async def test_after_midnight_the_last_hours_of_yesterday_stay(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T00:30:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, {"2026-12-12": _rows(date(2026, 12, 12), 60.0), "2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    await setup(hass, _entry(hass, dynamic_price=True, price_resolution="kwartier"))
    prices = _state(hass, "msh_dynamic_price").attributes["all_in_prices"]
    assert prices[0]["time"].startswith("2026-12-12T17:00") and len(prices) == 24 + 96   # 18:00 lokaal en verder

