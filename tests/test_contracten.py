"""Leverancier en opslagen in het stroomcontract: kiezen, omzetten, nieuwe tarieven, en de stroomprijs die meegaat."""
from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.contracten import contract_op, controleer, met_opslagen, uit_lijst, volg
from custom_components.mijnslimhuis.kosten import reken
from custom_components.mijnslimhuis.tarieven import Tariffs, buy_price, parse_catalog, sell_price

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import setup
from .test_kosten import OVERIG, VAST, _client, _rij, _ts, _ws
from .test_kwartieren import DYNAMISCH, _eigen_map, _enable_custom_integrations, _start, bronnen  # noqa: F401
from .test_prices import CATALOG, _entry, _nordpool, _rows, _state

GROEN = {"id": "groen", "naam": "Groen Stroom", "inkoopopslag": 0.018, "terugleveropslag": -0.02, "btw_teruglevering": False,
         "resolutie": "kwartier", "vaste_kosten_maand": 6.25}
BLAUW = {"id": "blauw", "naam": "Blauw Energie", "inkoopopslag": 0.03, "terugleveropslag": 0.01, "btw_teruglevering": True,
         "vaste_kosten_maand": 5}
LIJST = {**CATALOG, "leveranciers": [GROEN, BLAUW]}
CAT = parse_catalog(LIJST)
NU = date(2026, 12, 27)
DYN = {"vanaf": "2026-12-01", "soort": "dynamisch"}
BIJ_GROEN = {"price_supplier": "groen", "price_filled": True, "price_markup": 0.018, "price_markup_sell": -0.02,
             "price_vat_sell": False, "price_resolution": "kwartier", "price_vat": 21.0, "dynamic_price": True}
VELDEN = ("leverancier", "opslag_inkoop", "opslag_verkoop", "btw_verkoop", "afrekening", "btw", "vast_maand")


def _kort(c):
    return tuple(c[k] for k in VELDEN)


def _contract(cat=CAT, **extra):
    """Zoals het formulier het maakt als je Groen kiest."""
    lijst = uit_lijst(cat, "groen", "2026-12-01")
    return controleer([{**DYN, "leverancier": "groen", "naam": "Groen Stroom", "lijst": lijst,
                        **{k: v for k, v in lijst.items() if k != "op"}, **extra}])[0]


def _bewaard(*contracten, **extra):
    return {"mijnslimhuis.contracten": {"version": 1, "minor_version": 1, "key": "mijnslimhuis.contracten", "data": {
        "contracten": list(contracten), "netbeheer": [{"vanaf": "2026-01-01", "netbeheerder": "enexis"}], **extra}}}


# ---- wat klanten al hadden ingevuld ----
def test_supplier_of_the_price_settings_moves_into_the_contract():
    # nog geen contract: er komt er een, vanaf het begin
    [c] = met_opslagen([], BIJ_GROEN, CAT, NU)
    assert (c["vanaf"], c["naam"]) == ("2026-01-01", "Groen Stroom") and _kort(c) == ("groen", 0.018, -0.02, False, "kwartier", None, 6.25)
    # zelf aangepaste getallen, ook de btw en per uur, blijven
    [c] = met_opslagen(controleer([{**DYN, "naam": "groen stroom", "vast_maand": 7}]),
                       {**BIJ_GROEN, "price_markup": 0.02, "price_vat": 9, "price_resolution": "uur"}, CAT, NU)
    assert _kort(c) == ("groen", 0.02, -0.02, False, "uur", 9, 7)
    # eigen opslag
    [c] = met_opslagen([], {"dynamic_price": True, "price_markup": 0.04, "price_markup_sell": 0.0, "price_vat_sell": True}, CAT, NU)
    assert _kort(c) == (None, 0.04, 0.0, True, "uur", None, None)
    # leverancier die niet meer in de lijst staat: de getallen blijven
    [c] = met_opslagen([], {**BIJ_GROEN, "price_supplier": "weg"}, CAT, NU)
    assert _kort(c)[:3] == (None, 0.018, -0.02)
    # heel oude versie: de opslagen van de leverancier waren nog niet overgenomen
    [c] = met_opslagen([], {"dynamic_price": True, "price_supplier": "groen", "price_markup": 0.5}, CAT, NU)
    assert c["opslag_inkoop"] == 0.018


def test_a_planned_switch_gets_the_rates_of_the_new_supplier():
    """Zoals bij een klant die per 1 januari overstapt. Wat voorbij is, blijft op de bewaarde prijzen."""
    lijst = controleer([{**DYN, "vanaf": "2026-10-01", "naam": "Blauw Energie"}, {**DYN, "naam": "Groen Stroom"},
                        {**DYN, "vanaf": "2027-01-01", "naam": "Blauw", "vast_maand": 5}, {**DYN, "vanaf": "2028-01-01", "naam": "Iets Anders"}])
    oud, nu, straks, ooit = met_opslagen(lijst, BIJ_GROEN, CAT, NU)
    assert oud == lijst[0] and _kort(nu)[:3] == ("groen", 0.018, -0.02)
    assert (straks["naam"], *_kort(straks)) == ("Blauw Energie", "blauw", 0.03, 0.01, True, "uur", None, 5)
    assert (ooit["naam"], *_kort(ooit)[:2]) == ("Iets Anders", None, 0.018)


@pytest.mark.parametrize(("opties", "contracten"), [
    ({}, []), ({"dynamic_price": True, "price_resolution": "uur"}, []), ({**BIJ_GROEN, "dynamic_price": False}, []),
    (BIJ_GROEN, [VAST])])
def test_nothing_to_move(opties, contracten):
    lijst = controleer(contracten)
    assert met_opslagen(lijst, opties, CAT, NU) == lijst


async def test_moving_happens_once_and_the_price_stays(hass, admin, aioclient_mock, freezer, hass_storage):
    freezer.move_to("2026-12-13T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=LIJST)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, **{**BIJ_GROEN, "price_markup": 0.02})
    reg = er.async_get(hass)
    oud = (("select", "msh_select_price_supplier"), ("select", "msh_select_price_resolution"), ("number", "msh_number_price_markup"),
           ("number", "msh_number_price_markup_sell"), ("number", "msh_number_price_vat"), ("switch", "msh_switch_price_vat_sell"),
           ("button", "msh_button_tariffs_fill"))
    for domein, uid in oud:
        reg.async_get_or_create(domein, DOMAIN, uid, config_entry=entry)
    await setup(hass, entry)
    t = Tariffs(0.02, -0.02, 0.11085, 21, False, "Groen Stroom")
    assert float(_state(hass, "msh_dynamic_price").state) == buy_price(0.133, t)
    assert float(_state(hass, "msh_dynamic_price_sell").state) == sell_price(0.133, t)
    assert all(reg.async_get_entity_id(d, DOMAIN, u) is None for d, u in oud)      # niet meer op twee plekken
    # alles weggehaald: komt na een herstart niet terug
    await entry.runtime_data.contracten.async_bewaar([])
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.contracten.contracten == [] and hass_storage["mijnslimhuis.contracten"]["data"]["opslagen"] is True


# ---- de stroomprijs volgt het contract ----
async def test_price_switches_on_the_date_of_the_new_contract(hass, admin, aioclient_mock, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-31T13:20:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, json=LIJST)
    _nordpool(hass, {"2026-12-31": _rows(date(2026, 12, 31), 80.0), "2027-01-01": _rows(date(2027, 1, 1), 80.0)})
    entry = _entry(hass, dynamic_price=True)
    await setup(hass, entry)
    c = entry.runtime_data.contracten
    a = _state(hass, "msh_dynamic_price").attributes
    assert (a["opslag"], a["leverancier"], a["afrekening"]) == (0.025, "zelf ingevuld", "per uur")      # nog geen contract: gemiddeld
    oud, nieuw = Tariffs(0.018, -0.02, 0.11085, 21, False, None), Tariffs(0.04, 0.0, 0.1, 21, False, None)
    await c.async_bewaar([_contract(), {**DYN, "vanaf": "2027-01-01", "naam": "Buurtstroom", "opslag_inkoop": 0.04,
                                        "opslag_verkoop": 0, "btw_verkoop": False, "afrekening": "uur"}])
    await hass.async_block_till_done()
    a = _state(hass, "msh_dynamic_price").attributes                       # meteen, zonder herladen
    assert (a["leverancier"], a["afrekening"], len(a["vandaag"]), len(a["morgen"])) == ("Groen Stroom", "per kwartier", 96, 24)
    assert a["vandaag"][0]["prijs"] == buy_price(0.08, oud) and a["morgen"][0]["prijs"] == buy_price(0.0815, nieuw)
    freezer.move_to("2027-01-01T00:20:00+01:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    a = _state(hass, "msh_dynamic_price").attributes
    assert (a["leverancier"], a["opslag"], a["afrekening"]) == ("Buurtstroom", 0.04, "per uur")
    # een vast contract terwijl de stroomprijzen aan staan: opslagen van het dynamische contract dat erbij het dichtst ligt
    await c.async_bewaar([{**VAST, "vanaf": "2026-12-01"}, _contract(vanaf="2027-06-01")])
    assert c.tariffs(date(2027, 1, 1)).markup_buy == 0.018
    await c.async_bewaar([_contract(), {**VAST, "vanaf": "2027-01-01"}])
    assert c.tariffs(date(2027, 1, 1)).markup_buy == 0.018


def test_costs_use_the_markups_of_the_contract():
    def prijs(r, **extra):
        c = _contract(**extra)
        k = reken(r, c, OVERIG, False, datetime.fromtimestamp(r["start"], ZoneInfo("Europe/Amsterdam")))
        return k["inkoopprijs"], k["verkoopprijs"]

    r = _rij(_ts(2026, 12, 5, 12), prijs=9.0, beursprijs=0.1, beurs_uur=0.12, beurs_n=4)
    t = Tariffs(0.018, -0.02, 0.11085, 21, False, None)
    assert prijs(r) == (buy_price(0.1, t), sell_price(0.1, t))
    assert prijs(r, afrekening="uur") == (buy_price(0.12, t), sell_price(0.12, t))
    assert prijs({**r, "beurs_n": 1}, afrekening="uur") == (9.0, 9.0)                # het uur loopt nog
    assert prijs({**r, "beurs_n": 1, "inkoopprijs": None}, afrekening="uur")[0] == buy_price(0.12, t)
    assert prijs(r, opslag_inkoop=None) == (9.0, 9.0) and prijs({**r, "beursprijs": None}) == (9.0, 9.0)
    assert prijs(r, btw=9)[0] == buy_price(0.1, Tariffs(0.018, 0, 0.11085, 9, False, None))


@pytest.mark.parametrize("per", ["uur", "kwartier"])
async def test_stored_and_calculated_prices_are_the_same(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client, per):
    """De prijs die bij elk kwartier bewaard is, en die Kosten nu zelf uitrekent."""
    e, _ = await _start(hass, freezer, aioclient_mock, **{**DYNAMISCH, "price_filled": True, "price_resolution": per})
    kwartieren = e.runtime_data.kwartieren.opslag.lees(0, 2**40)
    d = (await _ws(await _client(hass, hass_ws_client), type="kosten/dag", dag="2026-12-27"))["result"]
    assert d["contract"]["afrekening"] == per and len(d["kwartieren"]) == 42
    assert [(k["inkoopprijs"], k["verkoopprijs"]) for k in d["kwartieren"]] == [
        (k["inkoopprijs"], k["verkoopprijs"]) for k in kwartieren if k["start"] >= d["van"]]


async def test_dynamic_contract_without_dynamic_prices_on_screen(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client):
    """Alleen Kosten aan: de lijst met leveranciers is er, en er wordt gerekend met de bewaarde beursprijs."""
    await _start(hass, freezer, aioclient_mock, costs=True)
    c = await _client(hass, hass_ws_client)
    [groen] = (await _ws(c, type="contracten/lees"))["result"]["leveranciers"]
    assert groen["naam"] == "Groen Stroom" and [t["vanaf"] for t in groen["tarieven"]] == ["2026-01-01", "2027-01-01"]
    r = await _ws(c, type="contracten/bewaar", contracten=[{
        **DYN, "leverancier": "groen", "opslag_inkoop": 0.018, "opslag_verkoop": -0.02, "btw_verkoop": False, "afrekening": "uur"}])
    assert r["result"]["contracten"][0]["naam"] == "Groen Stroom"
    d = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert d["dag"]["zonder_tarief"] == 0
    assert d["kwartieren"][3]["inkoopprijs"] == buy_price(0.1055, Tariffs(0.018, 0, 0.11085, 21, False, None))


# ---- nieuwe tarieven vanzelf ----
def _cat(*groen):
    return parse_catalog({**LIJST, "leveranciers": [*groen, BLAUW]})


def test_new_rates_become_a_new_line_on_their_date():
    duurder = {**GROEN, "inkoopopslag": 0.021, "vaste_kosten_maand": 7, "geldig_vanaf": "2027-01-01"}
    cat, c = _cat(GROEN, duurder), _contract(opslag_verkoop=-0.015)              # de verkoopopslag is zelf aangepast
    assert volg([c], cat, date(2026, 12, 30)) == [c]
    oud, nieuw = volg([c], cat, date(2026, 12, 31))                             # een dag vooraf, voor de prijzen van morgen
    assert _kort(oud) == _kort(c) and nieuw["vanaf"] == "2027-01-01"
    assert _kort(nieuw) == ("groen", 0.021, -0.015, False, "kwartier", None, 7)
    # daarna rust; weggehaald door de bewoner komt niet terug, ook niet na opnieuw opslaan
    assert volg([oud, nieuw], cat, date(2027, 1, 5)) == [oud, nieuw] and volg([oud], cat, date(2027, 1, 5)) == [oud]
    # te laat gezien: alsnog op de juiste datum, en twee wijzigingen na elkaar allebei
    cat = _cat(GROEN, duurder, {**duurder, "inkoopopslag": 0.025, "geldig_vanaf": "2027-04-01"})
    assert [(x["vanaf"], x["opslag_inkoop"]) for x in volg([c], cat, date(2027, 4, 3))] == [
        ("2026-12-01", 0.018), ("2027-01-01", 0.021), ("2027-04-01", 0.025)]
    # stapt de bewoner die dag over, dan geldt zijn nieuwe contract
    over = controleer([{**DYN, "vanaf": "2027-01-01", "naam": "Buurtstroom", "opslag_inkoop": 0.04, "opslag_verkoop": 0}])
    assert volg([c, *over], _cat(GROEN, duurder), date(2026, 12, 31)) == [c, *over]


def test_changed_rates_without_a_date_start_today():
    cat = _cat({**GROEN, "inkoopopslag": 0.021})
    oud, nieuw = volg([_contract()], cat, NU)
    assert (oud["opslag_inkoop"], nieuw["vanaf"], nieuw["opslag_inkoop"]) == (0.018, "2026-12-27", 0.021)
    assert volg([oud], cat, NU) == [oud]
    # een contract dat nog moet ingaan wordt zelf bijgewerkt
    [c] = volg([_contract(vanaf="2027-02-01")], cat, NU)
    assert (c["vanaf"], c["opslag_inkoop"]) == ("2027-02-01", 0.021)


@pytest.mark.parametrize("eigen", [
    dict(opslag_inkoop=0.05, vast_maand=5), dict(opslag_inkoop=0.05, vast_maand=None), dict(leverancier=None, lijst=None),
    dict(leverancier="weg")])
def test_own_amounts_stay(eigen):
    c = _contract(**eigen)
    uit = volg([c], _cat({**GROEN, "inkoopopslag": 0.021, "vaste_kosten_maand": 7}), NU)
    assert [_kort(x) for x in uit] == [_kort(c)]


def test_fixed_contract_stays():
    c = controleer([{**VAST, "vanaf": "2026-12-01", "naam": "Groen Stroom", "vast_maand": 6.25, "leverancier": "groen"}])
    assert c[0]["leverancier"] is None and volg(c, _cat({**GROEN, "vaste_kosten_maand": 7}), NU) == c


NIEUW = {**CATALOG, "netbeheer": {"2026-12-20": {"enexis": {"3x25": 600, "3x35": "fout"}, "onbekend": {"3x25": 1}}, "fout": {}},
         "vermindering_energiebelasting": {"2026-12-20": 660, "2027-01-01": -5},
         "leveranciers": [GROEN, {**GROEN, "vaste_kosten_maand": 7, "geldig_vanaf": "2026-12-20"}]}


def test_unusable_amounts_from_the_site_are_skipped():
    c = parse_catalog(NIEUW)
    assert c.netbeheer == {"2026-12-20": {"enexis": {"3x25": 600}}} and c.vermindering == {"2026-12-20": 660}
    assert parse_catalog({**CATALOG, "netbeheer": [1], "vermindering_energiebelasting": "x"}).netbeheer == {}


@pytest.mark.parametrize("dynamisch", [True, False])
async def test_new_rates_come_in_by_themselves(recorder_mock, hass, admin, aioclient_mock, freezer, hass_storage, dynamisch):
    """Met en zonder dynamische stroomprijzen op het dashboard. Het is 27-12-2026; het contract is van 0.23.35-beta.3."""
    hass_storage.update(_bewaard({**DYN, "naam": "Groen Stroom", "vast_maand": 6.25}, gedaan=[]))
    with patch.dict(CATALOG, NIEUW):
        e, _ = await _start(hass, freezer, aioclient_mock, costs=True, **(DYNAMISCH if dynamisch else {}))
    c = e.runtime_data.contracten
    assert [(x["vanaf"], x["vast_maand"], x["opslag_inkoop"]) for x in c.contracten] == [("2026-12-01", 6.25, 0.018), ("2026-12-20", 7, 0.018)]
    assert round(c.overig.netbeheer(date(2026, 12, 19)), 2) == 39.65 and c.overig.netbeheer(date(2026, 12, 20)) == 50
    assert round(c.overig.vermindering(date(2026, 12, 19)), 2) == 52.41 and c.overig.vermindering(date(2026, 12, 20)) == 55
    # weggehaald door de bewoner, en daarna nog iets anders aangepast: komt niet terug
    [eerste, _] = c.contracten
    await c.async_bewaar([eerste])
    await c.async_bewaar([{**{k: v for k, v in eerste.items() if k != "lijst"}, "opslag_inkoop": 0.02}])
    await c.async_werk_bij()
    assert [x["opslag_inkoop"] for x in c.contracten] == [0.02]


async def test_switched_off_nothing_changes(recorder_mock, hass, admin, aioclient_mock, freezer, hass_storage):
    hass_storage.update(_bewaard(_contract(), opslagen=True))
    with patch.dict(CATALOG, NIEUW):
        e, _ = await _start(hass, freezer, aioclient_mock, costs=True, auto_tariffs=False, **DYNAMISCH)
    c = e.runtime_data.contracten
    assert c.contracten == [_contract()] and round(c.overig.netbeheer(date(2026, 12, 27)), 2) == 39.65


async def test_unreadable_file_is_not_overwritten(recorder_mock, hass, admin, aioclient_mock, freezer, hass_storage):
    hass_storage.update(_bewaard({**DYN, "soort": "nieuw soort"}))
    data = hass_storage["mijnslimhuis.contracten"]["data"]
    await _start(hass, freezer, aioclient_mock, costs=True, **DYNAMISCH)
    assert hass_storage["mijnslimhuis.contracten"]["data"] == data


async def test_site_out_of_reach_waits_with_moving(hass, admin, aioclient_mock, freezer):
    """Eerste start zonder internet en zonder bewaarde lijst: de ingevulde opslagen blijven gelden, later alsnog omzetten."""
    freezer.move_to("2026-12-13T09:00:00+01:00")
    aioclient_mock.get(STROOMTARIEVEN_URL, status=500)
    _nordpool(hass, {"2026-12-13": _rows(date(2026, 12, 13), 80.0)})
    entry = _entry(hass, **{**BIJ_GROEN, "price_markup": 0.05})
    await setup(hass, entry)
    c = entry.runtime_data.contracten
    assert c.contracten == [] and _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.05
    aioclient_mock.clear_requests()
    aioclient_mock.get(STROOMTARIEVEN_URL, json=LIJST)
    await entry.runtime_data.prices.async_refresh()
    assert contract_op(c.contracten, NU)["leverancier"] == "groen" and _state(hass, "msh_dynamic_price").attributes["opslag"] == 0.05
