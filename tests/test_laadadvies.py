"""Advies voor de thuisbatterij in een draaiende Home Assistant: het kijkt mee en stuurt niets aan."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.mijnslimhuis import laadadvies as A

from .test_slimme_regels import BOILER, huis  # noqa: F401 - fixture

BRONNEN = [
    {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.in"}], "flow_to": [{"stat_energy_to": "sensor.uit"}]},
    {"type": "solar", "stat_energy_from": "sensor.zon"},
    {"type": "battery", "stat_energy_from": "sensor.accu_uit", "stat_energy_to": "sensor.accu_in", "stat_rate": "sensor.accu_w",
     "soc": "sensor.accu_soc", "cap": 10},
]
PER_UUR = {"sensor.in": 1.0, "sensor.uit": 0.2, "sensor.zon": 0.3, "sensor.accu_uit": 0.2, "sensor.accu_in": 0.1}   # huis: 1,2


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_db_url, enable_custom_integrations):
    """Zoals in conftest, maar de database van de recorder moet er vóór Home Assistant zijn."""


@pytest.fixture
def bronnen():
    with patch("custom_components.mijnslimhuis.battery.async_energy_sources", AsyncMock(return_value=BRONNEN)), \
            patch("custom_components.mijnslimhuis.laadadvies.async_energy_sources", AsyncMock(return_value=BRONNEN)):
        yield


def _geschiedenis(hass, dagen):
    eind = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    n = dagen * 24
    for eid, kwh in PER_UUR.items():
        async_import_statistics(hass, {
            "has_mean": False, "mean_type": StatisticMeanType.NONE, "has_sum": True, "name": None, "source": "recorder", "statistic_id": eid,
            "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": eind - timedelta(hours=n - i), "sum": i * kwh, "state": i * kwh} for i in range(n)])


def _soc(hass, waarde):
    hass.states.async_set("sensor.accu_soc", str(waarde), {"unit_of_measurement": "%", "state_class": "measurement"})


async def test_advice_with_real_prices_and_statistics(recorder_mock, bronnen, huis):  # noqa: F811
    h = huis.hass
    _soc(h, 10)
    _geschiedenis(h, 9)
    await async_wait_recording_done(h)
    opdrachten = []
    h.bus.async_listen(EVENT_CALL_SERVICE, lambda e: opdrachten.append(e.data["domain"]))
    await huis.start(BOILER, aan=False)
    await h.async_block_till_done(wait_background_tasks=True)
    adviseur = huis.entry.runtime_data.laadadvies
    assert len(adviseur._verbruik) == 24
    assert all(v == pytest.approx(1.2) for v in adviseur._verbruik.values())
    assert adviseur._zon[3] == pytest.approx(0.3)                      # geen zonverwachting: de zon van de laatste week

    st = h.states.get(huis.eid("sensor", "msh_battery_advice"))
    assert st.state in A.STANDEN and st.state != A.ONBEKEND
    assert st.attributes["laadniveau"] == 10 and st.attributes["verbruik"] > 30      # tot en met morgen
    assert dt_util.parse_datetime(st.attributes["tot"]) == dt_util.parse_datetime("2026-12-09T00:00:00+01:00")

    # een kleinere batterij en een hogere ondergrens veranderen het plan meteen
    await huis.dienst("number", "set_value", "msh_number_battery_capacity", value=5)
    assert huis.entry.options["battery_capacity"] == 5 and adviseur.accu().capaciteit == 5
    await huis.dienst("number", "set_value", "msh_number_battery_capacity", value=0)
    assert adviseur.accu().capaciteit == 10

    # de Zon-drempel van Systeem is wat het huis gewoonlijk gebruikt: zon daarboven telt als over
    assert adviseur.uren(dt_util.utcnow())[-1].nominaal == 1.0 and st.attributes["zonuren"] == []
    await huis.dienst("number", "set_value", "msh_number_solar_threshold", value=200)
    st = h.states.get(huis.eid("sensor", "msh_battery_advice"))
    assert adviseur.uren(dt_util.utcnow())[-1].nominaal == 0.2
    assert st.attributes["zon_drempel"] == 200 and st.attributes["zonuren"] and st.attributes["zon_accu"] > 0
    assert "input_select" not in opdrachten and set(opdrachten) <= {"number", "nordpool"}

    # optie uit: geen advies en geen instellingen meer
    await huis.dienst("switch", "turn_off", "msh_switch_smart_rules")
    await h.async_block_till_done(wait_background_tasks=True)
    assert huis.entry.runtime_data.laadadvies is None
    assert huis.eid("sensor", "msh_battery_advice") is None and huis.eid("number", "msh_number_battery_min") is None


async def test_says_what_is_missing(recorder_mock, bronnen, huis):  # noqa: F811
    h = huis.hass
    _soc(h, "unavailable")
    _geschiedenis(h, 1)
    await async_wait_recording_done(h)
    await huis.start(BOILER, aan=False)
    st = lambda: h.states.get(huis.eid("sensor", "msh_battery_advice"))  # noqa: E731
    assert st().state == A.ONBEKEND and "laadniveau" in st().attributes["tekst"]
    _soc(h, 50)
    huis.entry.runtime_data.laadadvies.reken()
    await h.async_block_till_done()
    assert st().state == A.ONBEKEND and "te weinig geschiedenis" in st().attributes["tekst"]


async def test_no_advice_without_a_battery(huis):  # noqa: F811
    await huis.start(BOILER, aan=False)
    assert huis.entry.runtime_data.laadadvies is None and huis.eid("sensor", "msh_battery_advice") is None


def test_meters_from_the_old_and_the_new_grid_format():
    nieuw = [{"type": "grid", "stat_energy_from": "sensor.in", "stat_energy_to": "sensor.uit"}, *BRONNEN[1:], {"type": "gas", "stat_energy_from": "sensor.gas"}]
    assert A.meters(BRONNEN) == A.meters(nieuw) == (
        {"sensor.in": 1, "sensor.uit": -1, "sensor.zon": 1, "sensor.accu_uit": 1, "sensor.accu_in": -1}, {"sensor.zon"})


def test_expensive_is_above_the_average_of_today_and_only_when_selling_pays(freezer):
    from types import SimpleNamespace as N

    dag = dt_util.start_of_local_day()
    slots = [N(start=dag + timedelta(hours=u), end=dag + timedelta(hours=u + 1), market=0.4 if u >= 17 else 0.2) for u in range(24)]
    prijzen = N(day=lambda _d: slots, buy=lambda s: s.market, sell=lambda s: s.market - 0.1)
    adviseur = A.LaadAdviseur.__new__(A.LaadAdviseur)
    adviseur.prices = prijzen
    freezer.move_to(dag + timedelta(hours=18, minutes=30))
    assert adviseur.duur()
    prijzen.sell = lambda s: -0.01
    assert not adviseur.duur()
    prijzen.sell = lambda s: 0.1
    freezer.move_to(dag + timedelta(hours=12, minutes=30))
    assert not adviseur.duur()
    slots.clear()
    assert not adviseur.duur()
