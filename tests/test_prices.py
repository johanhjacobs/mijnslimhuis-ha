"""Dynamische stroomprijs: Nord Pool (NL) met opslag en btw."""
from datetime import date, datetime, timedelta, timezone

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.prices import API_URL, end_price, parse

from .conftest import setup

TZ = timezone(timedelta(hours=1))      # december: CET


def _payload(day: date, base: float) -> dict:
    """96 kwartieren, prijs in EUR/MWh oplopend vanaf base."""
    start = datetime(day.year, day.month, day.day, tzinfo=TZ)
    return {
        "deliveryDateCET": day.isoformat(), "currency": "EUR", "deliveryAreas": ["NL"],
        "multiAreaEntries": [
            {
                "deliveryStart": (start + timedelta(minutes=15 * i)).astimezone(timezone.utc).isoformat(),
                "deliveryEnd": (start + timedelta(minutes=15 * (i + 1))).astimezone(timezone.utc).isoformat(),
                "entryPerArea": {"NL": base + i},
            }
            for i in range(96)
        ],
    }


def _mock(aioclient_mock, day: date, payload: dict | None) -> None:
    params = {"date": day.isoformat(), "market": "DayAhead", "deliveryArea": "NL", "currency": "EUR"}
    if payload is None:
        aioclient_mock.get(API_URL, params=params, status=204)
    else:
        aioclient_mock.get(API_URL, params=params, json=payload)


def test_end_price_is_market_plus_markup_plus_vat():
    assert end_price(0.10, 0.11, 21) == round(0.21 * 1.21, 5)
    assert end_price(-0.02, 0.11, 21) == round(0.09 * 1.21, 5)      # negatieve marktprijs
    assert end_price(0.10, 0.0, 0) == 0.10


def test_parse_converts_mwh_to_kwh_and_skips_broken_rows():
    p = _payload(date(2026, 12, 13), 80.0)
    p["multiAreaEntries"].append({"deliveryStart": "x"})
    p["multiAreaEntries"].append({"deliveryStart": "2026-12-13T00:00:00Z", "deliveryEnd": "2026-12-13T00:15:00Z",
                                  "entryPerArea": {"BE": 1.0}})
    slots = parse(p)
    assert len(slots) == 96 and slots[0].market == 0.08 and slots[1].market == 0.081
    assert parse(None) == [] and parse({}) == []


def _eid(hass) -> str:
    from homeassistant.helpers import entity_registry as er
    return er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "msh_dynamic_price") or "sensor.geen"


def _entry(hass, **options) -> MockConfigEntry:
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options=options)
    e.add_to_hass(hass)
    return e


async def test_price_sensor_shows_end_price_today_and_tomorrow(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T13:20:00+01:00")      # na 13:00: morgen is al bekend
    _mock(aioclient_mock, date(2026, 12, 13), _payload(date(2026, 12, 13), 80.0))
    _mock(aioclient_mock, date(2026, 12, 14), _payload(date(2026, 12, 14), 50.0))
    entry = _entry(hass, dynamic_price=True, price_markup=0.1, price_vat=21)
    await setup(hass, entry)

    st = hass.states.get(_eid(hass))
    assert st is not None
    # 13:15-13:30 is kwartier 53: 80 + 53 = 133 EUR/MWh
    assert float(st.state) == end_price(0.133, 0.1, 21)
    a = st.attributes
    assert a["marktprijs"] == 0.133 and a["opslag"] == 0.1 and a["btw"] == 21
    assert len(a["vandaag"]) == 96 and len(a["morgen"]) == 96 and a["morgen_bekend"] is True
    assert a["vandaag"][0]["prijs"] == end_price(0.08, 0.1, 21) and set(a["vandaag"][0]) == {"start", "eind", "prijs"}
    assert len(a["all_in_prices"]) == 192 and set(a["all_in_prices"][0]) == {"time", "price"}
    assert a["laagste_vandaag"] == end_price(0.08, 0.1, 21) and a["hoogste_vandaag"] == end_price(0.175, 0.1, 21)
    assert st.attributes["unit_of_measurement"] == "EUR/kWh"

    # volgend kwartier: nieuwe prijs, zonder opnieuw op te halen
    calls = aioclient_mock.call_count
    freezer.move_to("2026-12-13T13:30:01+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get(_eid(hass)).state) == end_price(0.134, 0.1, 21)
    assert aioclient_mock.call_count == calls


async def test_tomorrow_is_fetched_only_in_the_afternoon_and_retried(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-13T09:00:00+01:00")
    _mock(aioclient_mock, date(2026, 12, 13), _payload(date(2026, 12, 13), 80.0))
    _mock(aioclient_mock, date(2026, 12, 14), None)          # nog niet gepubliceerd
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    assert aioclient_mock.call_count == 1                    # alleen vandaag
    a = hass.states.get(_eid(hass)).attributes
    assert a["morgen"] == [] and a["morgen_bekend"] is False
    assert a["opslag"] == 0.11 and a["btw"] == 21.0          # standaardwaarden

    freezer.move_to("2026-12-13T12:31:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 2                    # morgen geprobeerd, 204
    assert hass.states.get(_eid(hass)).attributes["morgen"] == []


async def test_nord_pool_down_does_not_stop_the_integration(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(API_URL, status=500)
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    assert hass.states.get(_eid(hass)).state == "unavailable"
    assert entry.state.value == "loaded"


async def test_price_sensor_off_by_default_and_removed_when_switched_off(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-13T09:00:00+01:00")
    _mock(aioclient_mock, date(2026, 12, 13), _payload(date(2026, 12, 13), 80.0))
    entry = _entry(hass)
    await setup(hass, entry)
    assert hass.states.get(_eid(hass)) is None
    assert aioclient_mock.call_count == 0                    # niets opgehaald als het uit staat

    hass.config_entries.async_update_entry(entry, options={"dynamic_price": True})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass)) is not None

    hass.config_entries.async_update_entry(entry, options={"dynamic_price": False})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    from homeassistant.helpers import entity_registry as er
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "msh_dynamic_price") is None


async def test_options_flow_sets_dynamic_price_markup_and_vat(hass, entry, admin):
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    keys = {str(k) for k in result["data_schema"].schema}
    assert {"dynamic_price", "price_markup", "price_vat"} <= keys
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={"dynamic_price": False, "price_markup": 0.1234, "price_vat": 9}
    )
    assert result["type"] == "create_entry"
    assert entry.options["price_markup"] == 0.1234 and entry.options["price_vat"] == 9


async def test_start_chart_prefers_own_price_over_enerprice(hass):
    from homeassistant.helpers import entity_registry as er

    from custom_components.mijnslimhuis.dashboards import _chart_prices

    reg = er.async_get(hass)
    other = MockConfigEntry(domain="nl_day_ahead_prices")
    other.add_to_hass(hass)
    good = [{"time": "2026-12-13T00:00:00+01:00", "price": 0.1}]
    reg.async_get_or_create("sensor", "nl_day_ahead_prices", "a", suggested_object_id="average_all_in_price_today",
                            config_entry=other)
    hass.states.async_set("sensor.average_all_in_price_today", "0.1", {"all_in_prices": good})
    assert _chart_prices(hass)["all_in"] == "sensor.average_all_in_price_today"
    reg.async_get_or_create("sensor", DOMAIN, "msh_dynamic_price", suggested_object_id="msh_stroomprijs")
    assert _chart_prices(hass) == {"all_in": "sensor.msh_stroomprijs", "now": "sensor.msh_stroomprijs", "market": None}
