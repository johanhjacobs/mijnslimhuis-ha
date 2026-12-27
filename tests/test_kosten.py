"""Kosten per kwartier, dag en maand, en de contracten die de bewoner invult."""
from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol

from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.dashboards import URL_KOSTEN, URL_SYSTEEM, build_systeem
from custom_components.mijnslimhuis.kosten import (
    KWARTIER, contract_op, controleer, dal_volgens_klok, per_dag, per_maand, reken, vaste_kosten)
from custom_components.mijnslimhuis.kwartieren import Opslag
from custom_components.mijnslimhuis.tarieven import Tariffs, buy_price, sell_price

from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from .test_prices import CATALOG
from .test_kwartieren import DYNAMISCH, _eigen_map, _enable_custom_integrations, _start, bronnen  # noqa: F401

NL = ZoneInfo("Europe/Amsterdam")
VAST = {"vanaf": "2027-01-01", "soort": "vast", "inkoop": 0.30, "verkoop": 0.06, "verkoopkosten": 0.01}
DAL = {**VAST, "inkoop_dal": 0.20, "verkoop_dal": 0.05}
DYN = {"vanaf": "2027-02-01", "soort": "dynamisch"}


def _ts(*moment):
    return int(datetime(*moment, tzinfo=NL).timestamp())


def _rij(start, inkoop=1.0, verkoop=0.0, prijs=None, **extra):
    return {"start": start, "inkoop": inkoop, "verkoop": verkoop, "inkoop_dal": None, "verkoop_dal": None,
            "inkoopprijs": prijs, "verkoopprijs": prijs, "geschat": "", **extra}


def _een(r, *lijst):
    moment = datetime.fromtimestamp(r["start"], NL)
    c = controleer(list(lijst))
    return reken(r, contract_op(c, moment.date()), not c, moment)


# ---- rekenen ----
def test_fixed_price_with_feed_in_costs():
    k = _een(_rij(_ts(2027, 1, 5, 12), 2.0, 3.0, prijs=9.0), VAST)       # de bewaarde dynamische prijs telt dan niet
    assert k["inkoop_eur"] == pytest.approx(0.60) and k["verkoop_eur"] == pytest.approx(0.15)


def test_low_tariff_follows_the_meter_and_else_the_clock():
    avond = _ts(2027, 1, 5, 21, 30)                                      # dinsdag; in Brabant is dit al dal
    k = _een(_rij(avond, inkoop_dal=1.0), DAL)
    assert k["inkoopprijs"] == pytest.approx(0.20) and not k["klok"]
    k = _een(_rij(avond), DAL)
    assert k["inkoopprijs"] == pytest.approx(0.30) and k["klok"]
    assert _een(_rij(avond, inkoop_dal=0.5), DAL)["inkoopprijs"] == pytest.approx(0.25)
    assert not _een(_rij(avond), VAST)["klok"]                           # enkeltarief: doet er niet toe
    k = _een(_rij(avond, 0.0, 1.0, verkoop_dal=1.0), DAL)
    assert k["verkoop_eur"] == pytest.approx(0.04)
    assert [dal_volgens_klok(datetime(2027, 1, d, u)) for d, u in ((5, 6), (5, 7), (5, 22), (5, 23), (9, 12))] == [
        True, False, False, True, True]


def test_the_contract_of_that_day_counts():
    lijst = (DYN, VAST)                                                  # volgorde van invullen maakt niet uit
    assert _een(_rij(_ts(2027, 1, 31, 23, 45), prijs=0.1), *lijst)["inkoopprijs"] == 0.30
    assert _een(_rij(_ts(2027, 2, 1), prijs=0.1), *lijst)["inkoopprijs"] == 0.1
    assert not _een(_rij(_ts(2026, 12, 31), prijs=0.1), *lijst)["bekend"]          # voor het eerste contract
    assert not _een(_rij(_ts(2027, 2, 1)), *lijst)["bekend"]                       # dynamisch zonder prijs
    assert _een(_rij(_ts(2026, 12, 31), prijs=0.1))["inkoopprijs"] == 0.1          # nog niets ingevuld


def test_fixed_costs_add_up_to_the_month_and_the_year():
    c = controleer([{**VAST, "vast_maand": 7, "netbeheer_maand": 40, "vermindering_maand": 30}])[0]
    feb = [vaste_kosten(c, date(2027, 2, d)) for d in range(1, 29)]
    assert sum(feb) == pytest.approx(17)
    jaar = [vaste_kosten(c, date(2027, 1, 1) + timedelta(days=i)) for i in range(365)]
    assert sum(jaar) == pytest.approx(12 * 17)
    assert vaste_kosten(None, date(2027, 1, 1)) == 0
    # bewaard door beta.39 of beta.40, toen nog per jaar
    [oud] = controleer([{**VAST, "vermindering_jaar": 628.69}])
    assert oud["vermindering_maand"] == 52.39 and "vermindering_jaar" not in oud
    assert controleer([{**VAST, "vermindering_jaar": None}])[0]["vermindering_maand"] is None


@pytest.mark.parametrize(("dag", "aantal"), [(date(2027, 3, 28), 92), (date(2027, 3, 29), 96), (date(2027, 10, 31), 100)])
def test_days_when_the_clock_changes(dag, aantal):
    a = _ts(dag.year, dag.month, dag.day)
    rijen = [_rij(a + i * KWARTIER) for i in range(-4, aantal + 4)]
    [d] = per_dag(rijen, controleer([VAST]), dag, dag + timedelta(days=1), NL, a - 3600, a + 10 * 86400)
    assert (d["kwartieren"], d["ontbreekt"]) == (aantal, 0) and d["inkoop_eur"] == pytest.approx(aantal * 0.30)


def test_what_is_missing_or_estimated_is_counted():
    a = _ts(2027, 1, 5)
    rijen = [_rij(a + i * KWARTIER, geschat="inkoop verkoop" if i == 20 else "") for i in range(8, 40) if i not in (10, 11)]
    dagen = per_dag(rijen, controleer([DYN]), date(2027, 1, 1), date(2027, 2, 1), NL, rijen[0]["start"], a + 40 * KWARTIER)
    [d] = dagen                                                          # dagen zonder gegevens komen er niet in
    assert (d["begin"], d["kwartieren"], d["ontbreekt"], d["geschat"], d["zonder_tarief"]) == ("2027-01-05", 30, 2, 1, 30)
    assert (d["inkoop"], d["inkoop_zonder"], d["voor_contract"]) == (30, 30, 30)       # DYN begint pas in februari
    # een hele dag weg telt wel, met zijn vaste kosten
    c = controleer([{**VAST, "vast_maand": 31}])
    dagen = per_dag([_rij(a), _rij(a + 2 * 86400)], c, date(2027, 1, 1), date(2027, 2, 1), NL, a, a + 2 * 86400 + KWARTIER)
    assert [x["ontbreekt"] for x in dagen] == [95, 96, 0] and dagen[1]["vast_eur"] == pytest.approx(1)
    [m] = per_maand(dagen)
    assert (m["begin"], m["ontbreekt"], m["kwartieren"]) == ("2027-01-01", 191, 2) and m["vast_eur"] == pytest.approx(3)
    assert per_dag([], c, date(2027, 1, 1), date(2027, 2, 1), NL, None, a) == []


@pytest.mark.parametrize("fout", [
    [VAST, VAST], [{**VAST, "inkoop": None}], [{**VAST, "vanaf": "1-1-2027"}], [{**VAST, "inkoop": 26.8}],
    [{**VAST, "soort": "anders"}], [{**VAST, "onbekend": 1}], [{**VAST, "inkoop": float("nan")}]])
def test_wrong_contracts_are_refused(fout):
    with pytest.raises(vol.Invalid):
        controleer(fout)


def test_older_file_gets_the_new_columns(tmp_path):
    import sqlite3
    pad = str(tmp_path / "k.db")
    with sqlite3.connect(pad) as db:                                     # zoals 0.23.32-beta.38 hem maakt
        db.execute("CREATE TABLE kwartier (start INTEGER PRIMARY KEY, inkoop REAL, verkoop REAL, zon REAL, batterij_uit REAL, "
                   "batterij_in REAL, beursprijs REAL, inkoopprijs REAL, verkoopprijs REAL, leverancier TEXT, afrekening TEXT, "
                   "geschat TEXT NOT NULL DEFAULT '')")
        db.execute("INSERT INTO kwartier (start, inkoop, verkoop) VALUES (900, 0.5, 0)")
    o = Opslag(pad)
    assert o.lees(0, 9000)[0]["inkoop"] == 0.5 and o.laatste(["inkoop_dal"]) == {"inkoop_dal": None}
    o.bewaar_kwh({"inkoop_dal": {900: (0.4, False)}})
    [r] = o.lees(0, 9000)
    assert (r["inkoop"], r["inkoop_dal"]) == (0.5, 0.4)


def test_kwh_without_a_price_is_kept_apart():
    """Zoals bij Johan op 27-12-2026: het contract gaat halverwege de maand in."""
    a = _ts(2027, 1, 30)
    rijen = [_rij(a, 2.0, 1.0, prijs=0.1), _rij(_ts(2027, 2, 1), 3.0, 0.5, prijs=0.1), _rij(_ts(2027, 2, 1, 0, 15), 1.0)]
    d, _, n = per_dag(rijen, controleer([DYN]), date(2027, 1, 30), date(2027, 2, 2), NL, a, _ts(2027, 2, 1, 0, 30))
    assert (d["inkoop_zonder"], d["verkoop_zonder"], d["voor_contract"], d["inkoop_eur"]) == (2, 1, 1, 0)
    # wel een contract, maar bij dat kwartier is geen prijs bewaard
    assert (n["inkoop"], n["inkoop_zonder"], n["zonder_tarief"], n["voor_contract"]) == (4, 1, 1, 0)
    assert n["inkoop_eur"] == pytest.approx(0.3)


# ---- in Home Assistant ----
async def _client(hass, hass_ws_client, groep="system-admin"):
    """Pas na _start inloggen: die zet de klok, en een ouder bewijs is dan niet geldig."""
    user = await hass.auth.async_create_user("familie", group_ids=[groep])
    token = await hass.auth.async_create_refresh_token(user, "https://voorbeeld.nl/")
    return await hass_ws_client(hass, hass.auth.async_create_access_token(token))


async def _ws(client, **vraag):
    await client.send_json_auto_id({**vraag, "type": f"{DOMAIN}/{vraag['type']}"})
    return await client.receive_json()


async def test_family_fills_in_a_contract_and_sees_the_costs(
        recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client):
    assert await async_setup_component(hass, "lovelace", {})
    e, _ = await _start(hass, freezer, aioclient_mock)
    boards = hass.data[LOVELACE_DATA].dashboards
    # standaard uit: geen dashboard en geen blok, wel het vinkje; de kwartieren zijn er al
    kaart = (await boards[URL_SYSTEEM].async_load(False))["views"][0]["cards"][0]
    assert URL_KOSTEN not in boards and kaart["contracten"] is False
    assert hass.states.get(kaart["costs"]).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": kaart["costs"]}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert URL_KOSTEN in boards
    assert (await boards[URL_SYSTEEM].async_load(False))["views"][0]["cards"][0]["contracten"] is True
    c = await _client(hass, hass_ws_client, "system-users")
    voor = (await _ws(c, type="contracten/lees"))["result"]
    assert voor["contracten"] == [] and voor["voorstel"]["soort"] == "vast" and voor["voorstel"]["vermindering_maand"] == 52.41
    periode = {"type": "kosten/periode", "van": "2026-12-01", "tot": "2027-01-01"}
    [d] = (await _ws(c, **periode))["result"]["items"]
    assert d["zonder_tarief"] == d["kwartieren"] == 42 and d["ontbreekt"] == 0

    r = await _ws(c, type="contracten/bewaar", contracten=[{**DAL, "vanaf": "2026-12-01"}])
    assert r["success"] and r["result"]["contracten"][0]["vanaf"] == "2026-12-01"
    [d] = (await _ws(c, **periode))["result"]["items"]
    # tarief 1 is dal: 0,30 kWh per kwartier, tarief 2 normaal: 0,15 kWh; verkoop 0,06 kWh, alles op tarief 1
    assert d["inkoop_eur"] == pytest.approx(42 * (0.30 * 0.20 + 0.15 * 0.30)) and d["klok"] == d["zonder_tarief"] == 0
    assert d["verkoop_eur"] == pytest.approx(42 * 0.06 * 0.04)
    dag = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert dag["dag"] == d and len(dag["kwartieren"]) == 42 and dag["tot"] - dag["van"] == 86400
    assert sum(k["inkoop_eur"] for k in dag["kwartieren"]) == pytest.approx(d["inkoop_eur"])
    [m] = (await _ws(c, type="kosten/periode", van="2026-01-01", tot="2027-01-01", per="maand"))["result"]["items"]
    assert m["begin"] == "2026-12-01" and m["inkoop_eur"] == pytest.approx(d["inkoop_eur"])

    fout = await _ws(c, type="contracten/bewaar", contracten=[{**VAST, "inkoop": None}])
    assert not fout["success"] and "inkoopprijs" in fout["error"]["message"]
    assert not (await _ws(c, type="kosten/periode", van="2025-01-01", tot="2027-01-01"))["success"]
    # na een herstart staat het er nog
    assert await hass.config_entries.async_reload(e.entry_id)
    assert (await _ws(c, type="contracten/lees"))["result"]["contracten"][0]["inkoop_dal"] == 0.20
    await hass.services.async_call("switch", "turn_off", {"entity_id": kaart["costs"]}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert URL_KOSTEN not in boards


async def test_dynamic_customer_sees_costs_right_away(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client):
    await _start(hass, freezer, aioclient_mock, **DYNAMISCH)
    c = await _client(hass, hass_ws_client)
    d = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert d["dag"]["zonder_tarief"] == 0 and d["contracten"] == 0 and d["dynamisch_aan"]
    assert d["dag"]["inkoop_eur"] == pytest.approx(sum(k["inkoop"] * k["inkoopprijs"] for k in d["kwartieren"]))
    v = (await _ws(c, type="contracten/lees"))["result"]["voorstel"]
    assert (v["soort"], v["leverancier"]) == ("dynamisch", "Groen Stroom")


async def test_reduction_saved_per_year_becomes_per_month_after_the_update(
        recorder_mock, hass, admin, aioclient_mock, freezer, hass_storage):
    """De opslag van beta.39 en beta.40, met de getallen van Johan."""
    hass_storage["mijnslimhuis.contracten"] = {"version": 1, "minor_version": 1, "key": "mijnslimhuis.contracten", "data": {
        "contracten": [{"vanaf": "2026-12-27", "soort": "dynamisch", "naam": "Zonneplan", "inkoop": None, "inkoop_dal": None,
                        "verkoop": None, "verkoop_dal": None, "verkoopkosten": None, "vast_maand": 6.25,
                        "netbeheer_maand": 45.85, "vermindering_jaar": 628.96}]}}
    e, _ = await _start(hass, freezer, aioclient_mock, **DYNAMISCH)
    [c] = e.runtime_data.kosten.contracten
    assert c["vermindering_maand"] == 52.41 and "vermindering_jaar" not in c
    assert sum(vaste_kosten(c, date(2027, 1, d)) for d in range(1, 32)) == pytest.approx(-0.31)


async def test_the_kiosk_can_not_change_contracts(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client, monkeypatch):
    await _start(hass, freezer, aioclient_mock)
    monkeypatch.setattr("custom_components.mijnslimhuis.kiosk.is_kiosk", lambda user: True)
    c = await _client(hass, hass_ws_client)
    r = await _ws(c, type="contracten/bewaar", contracten=[VAST])
    assert r["error"]["code"] == "not_allowed" and (await _ws(c, type="contracten/lees"))["result"]["contracten"] == []


async def test_no_costs_without_a_meter(hass, entry, admin):
    from .conftest import setup
    assert await async_setup_component(hass, "lovelace", {})
    await setup(hass, entry)
    assert URL_KOSTEN not in hass.data[LOVELACE_DATA].dashboards
    assert build_systeem(lambda d, u: "switch.x", None)["views"][0]["cards"][0]["costs"] is None


@pytest.mark.parametrize(("inkoop", "verkoop"), [(24.1, 11.1), (13.6, 2.4), (20.4, 8.1), (27.3, 13.7)])
def test_buy_and_sell_price_belong_together(inkoop, verkoop):
    """Nagerekend van een echt scherm op 27-12-2026: Zonneplan, met de energiebelasting van 2026 (in 2027 is die 0,44 ct lager)."""
    t = Tariffs(0.02, 0.02, 0.11085, 21, False, "Zonneplan")
    assert any(round(buy_price(m / 1e5, t) * 100, 1) == inkoop and round(sell_price(m / 1e5, t) * 100, 1) == verkoop
               for m in range(0, 20000, 5))


async def test_fill_button_only_fills_what_is_empty(recorder_mock, hass, admin, aioclient_mock, freezer):
    tarieven = {**CATALOG, "leveranciers": [{**CATALOG["leveranciers"][0], "vaste_kosten_maand": 6.25}]}
    with patch.dict(CATALOG, tarieven):
        e, _ = await _start(hass, freezer, aioclient_mock, costs=True, **DYNAMISCH)
    kosten, nu = e.runtime_data.kosten, {**DYN, "vanaf": "2026-12-27"}
    knop = er.async_get(hass).async_get_entity_id("button", DOMAIN, "msh_button_tariffs_fill")

    async def na_de_knop(*lijst):
        await kosten.async_bewaar(list(lijst))
        await hass.services.async_call("button", "press", {"entity_id": knop}, blocking=True)
        return [(c["vast_maand"], c["netbeheer_maand"], c["vermindering_maand"]) for c in kosten.contracten]

    assert await na_de_knop({**VAST, "vanaf": "2026-12-01"}, nu) == [(None, None, None), (6.25, None, 52.41)]
    assert await na_de_knop({**nu, "vast_maand": 0, "netbeheer_maand": 45.85, "vermindering_maand": 50}) == [(0, 45.85, 50)]
    assert await na_de_knop({**nu, "naam": "Andere Leverancier"}) == [(None, None, 52.41)]
    assert await na_de_knop({**nu, "naam": "groen stroom"}) == [(6.25, None, 52.41)]
    assert await na_de_knop({**VAST, "vanaf": "2026-12-01"}, DYN) == [(None, None, None)] * 2      # nu nog vast
    assert await na_de_knop() == []
