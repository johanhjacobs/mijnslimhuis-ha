"""Gas in het dashboard Kosten: gasprijs per ingangsdatum, belasting, netbeheer en het verbruik uit de statistiek."""
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol

from custom_components.mijnslimhuis.contracten import Overig, controleer_gas
from custom_components.mijnslimhuis.kosten import KWH_PER_M3, met_gas, per_dag, vaste_kosten
from custom_components.mijnslimhuis.netbeheer import GASVERBRUIK, NAMEN, Tarieven
from custom_components.mijnslimhuis.tarieven import parse_catalog

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from .test_kosten import _client, _ws
from .test_kwartieren import _eigen_map, _enable_custom_integrations, _start, bronnen  # noqa: F401

NL = ZoneInfo("Europe/Amsterdam")
GAS = {"vanaf": "2026-12-27", "naam": "Voorbeeld", "prijs": 0.5, "vast_maand": 6.2}


def _ts(*moment):
    return int(datetime(*moment, tzinfo=NL).timestamp())


def _dagen(van, tot, gas, uren, overig=None):
    overig = overig or Overig()
    return met_gas(per_dag([], [], overig, van, tot, NL, _ts(2026, 1, 1), _ts(2028, 1, 1)), uren, controleer_gas(gas), overig, NL)


def test_gas_price_tax_and_fixed_costs_follow_the_date():
    uren = {_ts(2026, 12, 30, 8): 9.0, _ts(2026, 12, 31, 23): 2.0, _ts(2027, 1, 1, 0): 1.0, _ts(2027, 1, 1, 7): 1.0}
    a, b, c = _dagen(date(2026, 12, 30), date(2027, 1, 2), [{**GAS, "vanaf": "2026-12-31"}], uren)
    assert (a["gas"], a["gas_zonder"], a["gas_eur"], a["vast_eur"]) == (9, 9, 0, 0)      # vóór de eerste gasprijs
    assert b["gas_eur"] == pytest.approx(2 * (0.5 + 0.72680)) and b["gas_zonder"] == 0
    assert c["gas_eur"] == pytest.approx(2 * (0.5 + 0.74569))
    assert b["vast_eur"] == pytest.approx((6.2 + 266.36 / 12) / 31) and c["vast_eur"] == pytest.approx((6.2 + 314.19 / 12) / 31)


def test_the_tax_reduction_is_counted_once():
    d = date(2027, 1, 5)
    c = {"vast_maand": 5}
    [met] = _dagen(d, d + timedelta(days=1), [GAS], {})
    assert vaste_kosten(c, Overig(), d) + met["vast_eur"] == pytest.approx((5 - 628.69 / 12 + 6.2 + 314.19 / 12) / 31)


def test_grid_operator_follows_electricity_unless_chosen():
    dag, liander = date(2027, 1, 5), Overig([{"vanaf": "2026-01-01", "netbeheerder": "liander", "aansluiting": "3x25"}])
    [g], [stedin] = controleer_gas([GAS]), controleer_gas([{**GAS, "netbeheerder": "stedin", "verbruik": "0-500"}])
    assert liander.gas_netbeheer(g, dag) * 12 == pytest.approx(296.35)
    assert liander.gas_netbeheer(stedin, dag) * 12 == pytest.approx(254.46)
    assert Overig().gas_netbeheer(g, dag) * 12 == pytest.approx(314.19)
    t = Tarieven()
    for i in NAMEN:                                                          # meer verbruik kost altijd meer
        for d in ("2026-01-01", "2027-01-01"):
            bedragen = [t.gas_per_datum(i, v)[d] for v in GASVERBRUIK]
            assert bedragen == sorted(bedragen)


@pytest.mark.parametrize("fout", [[{**GAS, "prijs": None}], [{"vanaf": "2027-01-01"}], [GAS, GAS], [{**GAS, "prijs": 55.4}],
                                  [{**GAS, "verbruik": "veel"}], [{**GAS, "netbeheerder": "niemand"}]])
def test_wrong_gas_prices_are_refused(fout):
    with pytest.raises(vol.Invalid):
        controleer_gas(fout)


def test_new_amounts_from_the_site():
    c = parse_catalog({"energiebelasting_gas": {"2028": 0.8, "x": 1, "2029": "fout"},
                       "netbeheer_gas": {"2028-01-01": {"enexis": {"500-4000": 400, "3x25": 1}, "niemand": {"500-4000": 1}}}})
    assert c.gas_tax == {2028: 0.8} and c.gas_netbeheer == {"2028-01-01": {"enexis": {"500-4000": 400}}}
    assert parse_catalog({"energiebelasting_gas": [1]}).gas_tax == {}
    t = Tarieven(gas=c.gas_netbeheer)
    assert t.gas_maand("enexis", "500-4000", date(2028, 2, 1)) * 12 == 400
    assert t.gas_maand("enexis", "0-500", date(2028, 2, 1)) * 12 == pytest.approx(208.11)


async def _meter(hass, eid, eenheid, per_uur, soort):
    """Een nieuwe gasmeter: het eerste uur is de hele meterstand, daarna per_uur."""
    begin, som, rijen = datetime(2026, 12, 26, 22, tzinfo=NL), 0.0, []
    for i in range(12):
        som += 40 * per_uur if i == 0 else per_uur
        rijen.append({"start": begin + timedelta(hours=i), "state": som, "sum": som})
    async_import_statistics(hass, {"source": "recorder", "statistic_id": eid, "name": None, "unit_of_measurement": eenheid,
                                   "unit_class": soort, "has_sum": True, "mean_type": StatisticMeanType.NONE}, rijen)
    await async_wait_recording_done(hass)


@pytest.mark.parametrize(("eenheid", "soort", "per_uur"), [("m³", "volume", 0.5), ("kWh", "energy", 0.5 * KWH_PER_M3)])
async def test_family_fills_in_the_gas_price(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client, eenheid, soort, per_uur):
    e, _ = await _start(hass, freezer, aioclient_mock)
    await _meter(hass, "sensor.gasmeter", eenheid, per_uur, soort)
    c = await _client(hass, hass_ws_client, "system-users")
    dag = {"type": "kosten/dag", "dag": "2026-12-27"}
    with patch("custom_components.mijnslimhuis.kosten.async_energy_sources",
               AsyncMock(return_value=[{"type": "gas", "stat_energy_from": "sensor.gasmeter"}])):
        d = (await _ws(c, **dag))["result"]
        assert (d["gas"], d["gasmeter"], d["gasuren"], d["dag"]["gas"]) == (False, True, [], 0)    # eerst een gasprijs
        r = await _ws(c, type="gas/bewaar", gas=[GAS])
        assert r["success"] and r["result"]["gas"][0]["verbruik"] == "500-4000"
        d = (await _ws(c, **dag))["result"]
        assert d["gas"] and d["gas_vanaf"] == "2026-12-27" and len(d["gasuren"]) == 10              # 00:00 tot 10:00
        assert d["dag"]["gas"] == pytest.approx(5) and d["dag"]["gas_eur"] == pytest.approx(5 * 1.2268)
        assert sum(u["gas_eur"] for u in d["gasuren"]) == pytest.approx(d["dag"]["gas_eur"])
        [m] = (await _ws(c, type="kosten/periode", van="2026-12-01", tot="2027-01-01", per="maand"))["result"]["items"]
        assert m["gas_eur"] == pytest.approx(d["dag"]["gas_eur"])
        fout = await _ws(c, type="gas/bewaar", gas=[{**GAS, "prijs": None}])
        assert not fout["success"] and "gasprijs" in fout["error"]["message"]
        # na een herstart en na het opslaan van netbeheer staat het er nog
        assert (await _ws(c, type="netbeheer/bewaar", netbeheer=[{"vanaf": "2026-12-01", "netbeheerder": "liander"}]))["success"]
        assert await hass.config_entries.async_reload(e.entry_id)
        lees = (await _ws(c, type="contracten/lees"))["result"]
        assert lees["gas"][0]["prijs"] == 0.5 and lees["belasting"][-1]["gasbelasting"] == 0.74569


async def test_without_a_gas_meter_nothing_changes(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client):
    await _start(hass, freezer, aioclient_mock)
    c = await _client(hass, hass_ws_client)
    d = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert not d["gas"] and not d["gasmeter"] and d["dag"]["gas_eur"] == 0
