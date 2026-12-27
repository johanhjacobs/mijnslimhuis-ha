"""Inkoop en verkoop per kwartier bewaren, met een echte recorder."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import States, StatesMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.db_schema import StatisticsMeta, StatisticsShortTerm
from homeassistant.components.recorder.util import session_scope
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done, do_adhoc_statistics

from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.kwartieren import KWARTIER, MAX_KWH, STIL, Opslag, verdeel, vul_aan

from .conftest import setup
from .test_prices import CATALOG, _nordpool, _state

NU = datetime(2026, 12, 27, 9, 47, tzinfo=timezone.utc)
MIDDERNACHT = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)      # 27-12 00:00 in Nederland
GRENS = datetime(2026, 12, 27, 9, 45, tzinfo=timezone.utc)
P1 = ("sensor.electricity_meter_energieverbruik_tarief_1", "sensor.electricity_meter_energieverbruik_tarief_2",
      "sensor.electricity_meter_energieproductie_tarief_1", "sensor.electricity_meter_energieproductie_tarief_2")
VERMOGEN = "sensor.electricity_meter_energieverbruik"
DYNAMISCH = {"dynamic_price": True, "price_supplier": "groen", "price_resolution": "kwartier"}


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_db_url, enable_custom_integrations):
    """Zoals in conftest, maar de database van de recorder moet er vóór Home Assistant zijn."""


@pytest.fixture(autouse=True)
def _eigen_map(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)


@pytest.fixture(autouse=True)
def bronnen():
    """Energie: één batterij, geen zonnepanelen."""
    lijst = [{"type": "battery", "stat_energy_from": "sensor.accu_uit", "stat_energy_to": "sensor.accu_in"}]
    with patch("custom_components.mijnslimhuis.kwartieren.async_energy_sources", AsyncMock(return_value=lijst)):
        yield


# ---- rekenen ----
def test_gaps_are_spread_and_marked_and_jumps_are_left_out():
    assert verdeel({0: (1.0, 5.0), 900: (1.2, 5.0), 1800: (1.2, 5.3)}) == {
        0: (pytest.approx(0.2), False), 900: (pytest.approx(0.3), False)}
    gat = verdeel({0: (1.0,), 2700: (1.6,)})
    assert gat == {t: (pytest.approx(0.2), True) for t in (0, 900, 1800)}
    assert verdeel({0: (1.0,), 900: (1.0 + MAX_KWH + 1,), 1800: (MAX_KWH + 2.1,)}) == {900: (pytest.approx(0.1), False)}
    assert verdeel({0: (5.0,), 900: (4.0,)}) == {}
    assert verdeel({0: (5.0,)}) == {} and verdeel({}) == {}


def test_what_is_saved_stays(tmp_path):
    o = Opslag(str(tmp_path / "nieuw" / "k.db"))
    prijs = {"beursprijs": 0.1, "inkoopprijs": 0.25, "verkoopprijs": 0.12, "leverancier": "A", "afrekening": "kwartier"}
    o.bewaar_prijzen({900: prijs})                                   # prijs van het lopende kwartier
    assert o.lees(0, 9000) == [] and o.overzicht()["aantal"] == 0
    o.bewaar_kwh({"inkoop": {900: (0.3, True)}})
    o.bewaar_kwh({"inkoop": {900: (9.0, False)}, "verkoop": {900: (0.0, False)}})
    o.bewaar_prijzen({900: {**prijs, "inkoopprijs": 9.0}})
    [r] = o.lees(0, 9000)
    assert (r["inkoop"], r["verkoop"], r["inkoopprijs"], r["geschat"]) == (0.3, 0.0, 0.25, "inkoop")
    assert o.laatste(["inkoop", "zon"]) == {"inkoop": 900, "zon": None}


def test_one_silent_inverter_does_not_hold_up_the_other():
    dag = STIL // KWARTIER
    grenzen = {i * KWARTIER for i in range(dag + 3)}
    tot = max(grenzen)
    assert vul_aan({}, grenzen, tot) == dict.fromkeys(grenzen, 0.0)                  # al dagen weg
    assert vul_aan({}, {0, 900}, 900) == {}                                          # net weg: nog even wachten
    assert vul_aan({0: 5.0}, grenzen, tot) == dict.fromkeys(grenzen, 5.0)            # viel in deze periode uit
    laat = {tot - 900: 7.0, tot: 7.5}
    assert vul_aan(laat, grenzen, tot) == {**dict.fromkeys(grenzen, 7.0), **laat}    # nieuw, of weer terug
    nacht = {0: 5.0, 900: 5.1}
    assert vul_aan(nacht, {0, 900, 1800, 2700}, 2700) == nacht                       # 's nachts stil: afwachten


async def test_solar_is_saved_when_one_inverter_is_gone(recorder_mock, hass, admin, aioclient_mock, freezer, bronnen):
    zon = [{"type": "solar", "stat_energy_from": i} for i in ("sensor.accu_uit", "sensor.accu_in")]
    # accu_in heeft wel een statistiek, maar geen enkele recente stand
    def wis():
        with session_scope(hass=hass) as s:
            i = s.query(StatisticsMeta).filter_by(statistic_id="sensor.accu_in").one().id
            s.query(StatisticsShortTerm).filter_by(metadata_id=i).delete()

    with patch("custom_components.mijnslimhuis.kwartieren.async_energy_sources", AsyncMock(return_value=[])):
        e, _ = await _start(hass, freezer, aioclient_mock, van=GRENS - timedelta(days=3))
    await get_instance(hass).async_add_executor_job(wis)
    with patch("custom_components.mijnslimhuis.kwartieren.async_energy_sources", AsyncMock(return_value=zon)):
        await e.runtime_data.kwartieren.async_bijwerken()
    rijen = (await _vraag(hass))["kwartieren"]
    assert len(rijen) == 43 and all(r["zon"] == pytest.approx(0.03) and "zon" not in r["geschat"] for r in rijen)


# ---- in Home Assistant ----
def _prijzen(*dagen):
    return {d: [{"start": (b := datetime.fromisoformat(f"{d}T00:00:00+01:00") + timedelta(minutes=15 * i)).isoformat(),
                 "end": (b + timedelta(minutes=15)).isoformat(), "price": 100 + i} for i in range(96)] for d in dagen}


async def _geschiedenis(hass, van, tot, uit=()):
    """Meterstanden per 5 minuten: 0,1 kWh inkoop op tarief 1 en 0,05 op tarief 2, 0,02 verkoop.
    uit: periodes waarin Home Assistant uit stond. De statistiek houdt dan de oude stand, zoals HA dat zelf doet."""
    n = int((tot - van) / timedelta(minutes=5))
    dood = [any(a <= van + timedelta(minutes=5 * i) < b for a, b in uit) for i in range(n)]

    def schrijf():
        with session_scope(hass=hass) as s:
            meta = s.query(StatesMeta).filter_by(entity_id=VERMOGEN).one()
            for i in range(n):
                if not dood[i]:
                    ts = (van + timedelta(minutes=5 * i + 4)).timestamp()
                    s.add(States(metadata_id=meta.metadata_id, state="500", last_updated_ts=ts, last_changed_ts=None))

    for eid, stap in zip((*P1, "sensor.accu_uit", "sensor.accu_in"), (0.1, 0.05, 0.02, 0.0, 0.01, 0.0), strict=True):
        rijen, stand = [], 0.0
        for i in range(n):
            stand = stand if dood[i] else (i + 1) * stap
            rijen.append({"start": van + timedelta(minutes=5 * i), "state": stand, "sum": stand})
        meta = {"has_mean": False, "mean_type": StatisticMeanType.NONE, "has_sum": True, "name": None, "source": "recorder",
                "statistic_id": eid, "unit_of_measurement": "kWh", "unit_class": "energy"}
        # de gewone import controleert op hele uren; rechtstreeks naar de 5-minutentabel
        get_instance(hass).async_import_statistics(meta, rijen, StatisticsShortTerm)
    await async_wait_recording_done(hass)
    await get_instance(hass).async_add_executor_job(schrijf)


async def _start(hass, freezer, aioclient_mock, uit=(), van=MIDDERNACHT, prijzen=None, **opties):
    freezer.move_to(NU)
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    for eid in (*P1, VERMOGEN, "sensor.electricity_meter_energieproductie"):
        hass.states.async_set(eid, "1", {"unit_of_measurement": "kWh"})
    await _geschiedenis(hass, van, GRENS, uit)
    vraag = _nordpool(hass, _prijzen("2026-12-26", "2026-12-27") if prijzen is None else prijzen)
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options=opties)
    e.add_to_hass(hass)
    await setup(hass, e)
    await hass.async_block_till_done(wait_background_tasks=True)
    return e, vraag


async def _vraag(hass, van="2026-12-27 00:00:00", **extra):
    return await hass.services.async_call(DOMAIN, "kwartieren", {"van": van, **extra}, blocking=True, return_response=True)


async def test_history_is_filled_in_with_prices(recorder_mock, hass, admin, aioclient_mock, freezer):
    e, _ = await _start(hass, freezer, aioclient_mock, **DYNAMISCH)
    a = await _vraag(hass)
    # het allereerste kwartier heeft geen beginstand; 00:15 tot 10:45 = 42 kwartieren
    assert a["totaal"]["kwartieren"] == 42 and a["totaal"]["ontbreekt"] == 1
    assert a["totaal"]["geschat"] == a["totaal"]["zonder_prijs"] == 0
    r = a["kwartieren"][0]
    assert r["start"] == "2026-12-27T00:15:00+01:00"
    assert r["inkoop"] == pytest.approx(0.45) and r["verkoop"] == pytest.approx(0.06)      # beide tarieven opgeteld
    assert r["batterij_uit"] == pytest.approx(0.03) and r["batterij_in"] == 0 and r["zon"] is None
    assert r["beursprijs"] == pytest.approx(0.101)
    assert r["inkoopprijs"] == pytest.approx(0.101 * 1.21 + 0.018 + 0.11085)
    assert r["verkoopprijs"] == pytest.approx(0.101 - 0.02)
    assert (r["leverancier"], r["afrekening"]) == ("Groen Stroom", "kwartier")
    assert a["totaal"]["inkoop_euro"] == pytest.approx(sum(x["inkoop"] * x["inkoopprijs"] for x in a["kwartieren"]), abs=0.006)
    st = _state(hass, "msh_quarters_saved")
    assert dt_util.parse_datetime(st.state) == GRENS and st.attributes["kwartieren"] == 42

    # nog een ronde: niets dubbel, niets veranderd
    await e.runtime_data.kwartieren.async_bijwerken()
    assert await _vraag(hass) == a


async def test_hourly_supplier_gets_the_hour_price(recorder_mock, hass, admin, aioclient_mock, freezer):
    await _start(hass, freezer, aioclient_mock, **{**DYNAMISCH, "price_resolution": "uur"})
    r = (await _vraag(hass, "2026-12-27 01:00:00"))["kwartieren"]
    assert [x["beursprijs"] for x in r[:2]] == [pytest.approx(0.104), pytest.approx(0.105)]     # de kale kwartierprijs blijft
    assert len({x["inkoopprijs"] for x in r[:4]}) == 1 and r[0]["inkoopprijs"] == pytest.approx(0.1055 * 1.21 + 0.018 + 0.11085, abs=1e-5)


async def test_downtime_is_spread_over_the_missed_quarters(recorder_mock, hass, admin, aioclient_mock, freezer):
    uur = MIDDERNACHT + timedelta(hours=2)
    await _start(hass, freezer, aioclient_mock, uit=[(uur + timedelta(minutes=5), uur + timedelta(minutes=50))], **DYNAMISCH)
    a = await _vraag(hass)
    geschat = [r["start"][11:16] for r in a["kwartieren"] if "inkoop" in r["geschat"]]
    assert geschat == ["02:00", "02:15", "02:30", "02:45"]
    assert all(r["inkoop"] == pytest.approx(0.45) for r in a["kwartieren"])          # niet alles in het kwartier erna
    assert a["totaal"]["kwartieren"] == 42


async def test_without_dynamic_contract_only_the_market_price(recorder_mock, hass, admin, aioclient_mock, freezer):
    e, vraag = await _start(hass, freezer, aioclient_mock)
    assert e.runtime_data.prices is None
    a = await _vraag(hass)
    r = a["kwartieren"][0]
    assert r["inkoop"] == pytest.approx(0.45) and r["beursprijs"] == pytest.approx(0.101)
    assert r["inkoopprijs"] is None and r["verkoopprijs"] is None and r["leverancier"] is None
    assert a["totaal"]["zonder_prijs"] == 42 and a["totaal"]["inkoop_euro"] == 0
    assert vraag == ["2026-12-27"]                                                   # één keer per dag vragen


async def test_missing_prices_are_filled_in_later(
        recorder_mock, hass, admin, aioclient_mock, freezer):
    prijzen: dict = {}
    e, _ = await _start(hass, freezer, aioclient_mock, prijzen=prijzen)
    assert _state(hass, "msh_quarters_saved").attributes["zonder_prijs"] == 42
    prijzen.update(_prijzen("2026-12-27"))
    await e.runtime_data.kwartieren.async_bijwerken()
    assert _state(hass, "msh_quarters_saved").attributes["zonder_prijs"] == 0


async def test_periods_are_checked(recorder_mock, hass, admin, aioclient_mock, freezer):
    await _start(hass, freezer, aioclient_mock)
    for van, extra in (("2026-10-01 00:00:00", {}), ("2027-01-01 00:00:00", {}),
                       ("2026-12-27 05:00:00", {"tot": "2026-12-27 04:00:00"})):
        with pytest.raises(ServiceValidationError):
            await _vraag(hass, van, **extra)
    een = await _vraag(hass, "2026-12-27 05:00:00", tot="2026-12-27 05:15:00")
    assert [r["start"] for r in een["kwartieren"]] == ["2026-12-27T05:00:00+01:00"] and KWARTIER == 900


async def test_with_the_statistics_home_assistant_makes_itself(recorder_mock, hass, admin, aioclient_mock, freezer):
    """Elke minuut een meterstand, met een meterwissel (tarief 1 begint opnieuw) en 25 minuten zonder Home Assistant."""
    begin = datetime(2026, 11, 10, 8, 55, tzinfo=timezone.utc)
    freezer.move_to(begin)
    assert await async_setup_component(hass, "sensor", {})
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    _nordpool(hass, _prijzen("2026-11-10"))
    energie = {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"}
    minuut, nul = 0, 1000.0
    while minuut < 95:                                       # 09:55 tot 11:30, Nederlandse tijd
        nu = begin + timedelta(minutes=minuut)
        if minuut % 5 == 0 and minuut:
            freezer.move_to(nu)
            await async_wait_recording_done(hass)
            do_adhoc_statistics(hass, start=nu - timedelta(minutes=5))
            await async_wait_recording_done(hass)
        freezer.move_to(nu + timedelta(seconds=30))
        if minuut == 28:
            nul = -0.01 * minuut                             # nieuwe meter, begint op 0
        if not 52 <= minuut < 77:
            for eid, stand in zip(P1, (nul + 0.01 * minuut, 500.0, 0.0, 300.0), strict=True):
                hass.states.async_set(eid, str(round(stand, 3)), energie)
            hass.states.async_set(VERMOGEN, str(600 + minuut), {"unit_of_measurement": "W", "device_class": "power",
                                                                "state_class": "measurement"})
            hass.states.async_set("sensor.electricity_meter_energieproductie", "0", {"unit_of_measurement": "W"})
        minuut += 1
    freezer.move_to(begin + timedelta(minutes=95))
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=begin + timedelta(minutes=90))
    await async_wait_recording_done(hass)
    freezer.move_to(begin + timedelta(minutes=96))
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={})
    e.add_to_hass(hass)
    await setup(hass, e)
    await hass.async_block_till_done(wait_background_tasks=True)
    rijen = await hass.async_add_executor_job(e.runtime_data.kwartieren.opslag.lees, 0, 2**40)
    per_tijd = {(r["start"] - int(begin.timestamp())) // 60: (r["inkoop"], r["geschat"]) for r in rijen}
    # 10:00 tot 11:30; in 10:15-10:30 zit de meterwissel, 10:45-11:15 is de storing
    assert list(per_tijd) == [5, 20, 35, 50, 65, 80]
    assert per_tijd[5] == (pytest.approx(0.15), "") and per_tijd[35] == (pytest.approx(0.15), "")
    assert per_tijd[20] == (pytest.approx(0.14), "")         # één minuut kwijt bij de wissel
    assert per_tijd[50] == per_tijd[65] == (pytest.approx(0.15), "inkoop verkoop")
    assert per_tijd[80] == (pytest.approx(0.15), "")
    assert all(r["beursprijs"] is not None and r["verkoop"] == 0 for r in rijen)
