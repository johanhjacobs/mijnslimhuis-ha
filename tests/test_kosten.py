"""Kosten per kwartier, dag en maand, en de contracten die de bewoner invult."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol

from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.dashboards import URL_KOSTEN, URL_SYSTEEM
from custom_components.mijnslimhuis.contracten import Overig, contract_op, controleer, controleer_netbeheer, met_netbeheerder, zet_om
from custom_components.mijnslimhuis.kosten import KWARTIER, dal_volgens_klok, per_dag, per_maand, reken, vaste_kosten
from custom_components.mijnslimhuis.kwartieren import Opslag
from custom_components.mijnslimhuis.netbeheer import AANSLUITINGEN, NAMEN, Tarieven
from custom_components.mijnslimhuis.tarieven import Tariffs, buy_price, sell_price

from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.setup import async_setup_component

from .test_kwartieren import DYNAMISCH, _eigen_map, _enable_custom_integrations, _start, bronnen  # noqa: F401

NL = ZoneInfo("Europe/Amsterdam")
VAST = {"vanaf": "2027-01-01", "soort": "vast", "inkoop": 0.19352, "verkoop": 0.06, "verkoopkosten": 0.01}
DAL = {**VAST, "inkoop_dal": 0.09352, "verkoop_dal": 0.05}
OVERIG = Overig()
DYN = {"vanaf": "2027-02-01", "soort": "dynamisch"}


def _ts(*moment):
    return int(datetime(*moment, tzinfo=NL).timestamp())


def _rij(start, inkoop=1.0, verkoop=0.0, prijs=None, **extra):
    return {"start": start, "inkoop": inkoop, "verkoop": verkoop, "inkoop_dal": None, "verkoop_dal": None,
            "inkoopprijs": prijs, "verkoopprijs": prijs, "geschat": "", **extra}


def _een(r, *lijst):
    moment = datetime.fromtimestamp(r["start"], NL)
    c = controleer(list(lijst))
    return reken(r, contract_op(c, moment.date()), OVERIG, not c, moment)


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
    assert _een(_rij(_ts(2027, 1, 31, 23, 45), prijs=0.1), *lijst)["inkoopprijs"] == pytest.approx(0.30)
    assert _een(_rij(_ts(2027, 2, 1), prijs=0.1), *lijst)["inkoopprijs"] == 0.1
    assert not _een(_rij(_ts(2026, 12, 31), prijs=0.1), *lijst)["bekend"]          # voor het eerste contract
    assert not _een(_rij(_ts(2027, 2, 1)), *lijst)["bekend"]                       # dynamisch zonder prijs
    assert _een(_rij(_ts(2026, 12, 31), prijs=0.1))["inkoopprijs"] == 0.1          # nog niets ingevuld


def test_fixed_costs_add_up_to_the_month_and_the_year():
    c = controleer([{**VAST, "vast_maand": 7}])[0]
    o = Overig(controleer_netbeheer([{"vanaf": "2027-01-01", "netbeheer_maand": 40, "vermindering_maand": 1000}]))   # eigen korting telt niet meer
    assert sum(vaste_kosten(c, o, date(2027, 2, d)) for d in range(1, 29)) == pytest.approx(47 - 628.69 / 12)
    jaar = [vaste_kosten(c, o, date(2027, 1, 1) + timedelta(days=i)) for i in range(365)]
    assert sum(jaar) == pytest.approx(12 * 47 - 628.69)
    assert vaste_kosten(None, o, date(2027, 1, 1)) == 0


def test_grid_costs_follow_the_date_and_the_past_stays():
    """Eén keer kiezen: op 1 januari het nieuwe tarief. Na een verhuizing blijft het oude tot de verhuisdatum."""
    enexis = {"vanaf": "2026-12-01", "netbeheerder": "enexis"}
    o = Overig(controleer_netbeheer([enexis]))
    assert o.netbeheer(date(2026, 11, 30)) is None
    assert round(o.netbeheer(date(2026, 12, 31)), 2) == 39.65 and round(o.netbeheer(date(2027, 1, 1)), 2) == 45.85
    assert o.netbeheer(date(2029, 1, 1)) == o.netbeheer(date(2027, 1, 1))          # nog geen nieuw tarief bekend
    assert round(o.vermindering(date(2026, 12, 31)), 2) == 52.41 and round(o.vermindering(date(2027, 1, 1)), 2) == 52.39
    na = Overig(controleer_netbeheer([{"vanaf": "2027-07-01", "netbeheerder": "stedin", "aansluiting": "3x35"}, enexis]))
    assert all(na.netbeheer(d) == o.netbeheer(d) for d in (date(2026, 12, 5), date(2027, 6, 30)))
    assert round(na.netbeheer(date(2027, 7, 1)), 2) == 189.41
    for i in NAMEN:                                                    # een typefout in de lijst valt zo op
        for dag in (date(2026, 1, 1), date(2027, 1, 1)):
            bedragen = [Tarieven().netbeheer_maand(i, a, dag) for a in AANSLUITINGEN]
            assert bedragen == sorted(bedragen) and 11 < bedragen[0] < 16 and 37 < bedragen[1] < 49 and 145 < bedragen[2] < 205


def test_energy_tax_of_a_fixed_price_follows_the_year():
    c = {**VAST, "vanaf": "2026-01-01", "inkoop": 0.20}
    assert _een(_rij(_ts(2026, 12, 31, 23, 45)), c)["inkoopprijs"] == pytest.approx(0.31085)
    assert _een(_rij(_ts(2027, 1, 1)), c)["inkoopprijs"] == pytest.approx(0.30648)


def test_own_grid_costs_become_the_grid_operator():
    """Tot en met 0.23.35-beta.6 kon een bewoner zelf bedragen invullen, ook voor de belastingkorting."""
    t = Tarieven()
    for i in NAMEN:
        for a in AANSLUITINGEN:
            for dag in (date(2026, 1, 1), date(2027, 1, 1)):
                bedrag = round(t.netbeheer_maand(i, a, dag), 2)
                wie = t.herken(bedrag, i)
                assert abs(t.netbeheer_maand(wie["netbeheerder"], wie["aansluiting"], dag) - bedrag) < 0.04, (i, a)
    enexis = {"vanaf": "2026-01-01", "netbeheerder": "enexis", "aansluiting": "3x25"}
    # het scherm van Johan, 29-12-2026: een eigen korting en een tweede regel die niets verandert
    assert met_netbeheerder([{**enexis, "vermindering_maand": 1000}, {**enexis, "vanaf": "2026-12-29"}], t) == [{**enexis, "netbeheer_maand": None}]
    # alleen een eigen korting, zonder netbeheer
    assert met_netbeheerder([{"vanaf": "2026-01-01", "vermindering_maand": 50}], t) == [{**enexis, "netbeheer_maand": None}]
    # verhuisd en later terug: drie regels
    stedin = {**enexis, "netbeheerder": "stedin", "vanaf": "2027-03-01"}
    assert len(met_netbeheerder([enexis, stedin, {**enexis, "vanaf": "2027-09-01"}], t)) == 3


def test_contracts_of_customers_are_converted():
    """Zoals bewaard door 0.23.34: alles in het contract. De bedragen per dag blijven gelijk."""
    leeg = {"inkoop": None, "inkoop_dal": None, "verkoop": None, "verkoop_dal": None, "verkoopkosten": None}
    dyn = {"soort": "dynamisch", "naam": "Zonneplan", **leeg, "vast_maand": 6.25}
    # twee regels, alleen vanwege het nieuwe jaar: wordt één contract en één netbeheerder
    c, n = zet_om([{**dyn, "vanaf": "2027-01-01", "netbeheer_maand": 45.85, "vermindering_maand": 52.39},
                   {**dyn, "vanaf": "2026-12-27", "netbeheer_maand": 39.66, "vermindering_maand": 52.41}])
    assert [x["vanaf"] for x in c] == ["2026-12-27"]
    assert n == [{"vanaf": "2026-12-27", "netbeheerder": "enexis", "aansluiting": "3x25", "netbeheer_maand": None}]
    for dag, bedrag in ((date(2026, 12, 31), 6.25 + 39.65 - 52.41), (date(2027, 1, 1), 6.25 + 45.85 - 52.39)):
        assert vaste_kosten(contract_op(c, dag), Overig(n), dag) == pytest.approx(bedrag / 31, abs=0.0003)
    # overstap: twee contracten, netbeheer loopt door, ook als het bij het tweede leeg was
    oxxio = {**dyn, "naam": "Oxxio", "vanaf": "2026-12-01", "vast_maand": 6.49, "netbeheer_maand": 39.66, "vermindering_maand": 52.41}
    c, n = zet_om([oxxio, {**dyn, "vanaf": "2027-01-01", "netbeheer_maand": None, "vermindering_maand": None}])
    assert [x["naam"] for x in c] == ["Oxxio", "Zonneplan"] and [x["vanaf"] for x in n] == ["2026-12-01"]
    # vaste prijs normaal/dal: de energiebelasting gaat eraf en komt er bij het rekenen weer bij
    essent = {**dyn, "soort": "vast", "naam": "Essent", "vanaf": "2026-12-01", "inkoop": 0.27178, "inkoop_dal": 0.26936,
              "verkoop": 0.0665, "verkoopkosten": 0.064}
    c, n = zet_om([essent])
    assert [(x["vanaf"], x["netbeheerder"], x["aansluiting"]) for x in n] == [("2026-01-01", "enexis", "3x25")]   # was leeg
    assert (c[0]["inkoop"], c[0]["inkoop_dal"]) == (0.16093, 0.15851)
    assert _een(_rij(_ts(2026, 12, 15), inkoop_dal=0.0), *c)["inkoopprijs"] == pytest.approx(0.27178)
    # een bedrag dat nergens bij past blijft staan; de belastingkorting is altijd die van de overheid
    [n] = zet_om([{**oxxio, "netbeheer_maand": 41, "vermindering_maand": 50}])[1]
    assert n == {"vanaf": "2026-12-01", "netbeheerder": None, "aansluiting": "3x25", "netbeheer_maand": 41}
    assert zet_om([])[0] == []


@pytest.mark.parametrize("fout", [
    [{"vanaf": "2027-01-01"}], [{"vanaf": "2027-01-01", "netbeheerder": "nuon"}],
    [{"vanaf": "2027-01-01", "netbeheerder": "enexis", "aansluiting": "9x99"}], [{"vanaf": "2027-01-01", "netbeheer_maand": 40}] * 2])
def test_wrong_grid_costs_are_refused(fout):
    with pytest.raises(vol.Invalid):
        controleer_netbeheer(fout)


@pytest.mark.parametrize(("dag", "aantal"), [(date(2027, 3, 28), 92), (date(2027, 3, 29), 96), (date(2027, 10, 31), 100)])
def test_days_when_the_clock_changes(dag, aantal):
    a = _ts(dag.year, dag.month, dag.day)
    rijen = [_rij(a + i * KWARTIER) for i in range(-4, aantal + 4)]
    [d] = per_dag(rijen, controleer([VAST]), OVERIG, dag, dag + timedelta(days=1), NL, a - 3600, a + 10 * 86400)
    assert (d["kwartieren"], d["ontbreekt"]) == (aantal, 0) and d["inkoop_eur"] == pytest.approx(aantal * 0.30)


def test_what_is_missing_or_estimated_is_counted():
    a = _ts(2027, 1, 5)
    rijen = [_rij(a + i * KWARTIER, geschat="inkoop verkoop" if i == 20 else "") for i in range(8, 40) if i not in (10, 11)]
    dagen = per_dag(rijen, controleer([DYN]), OVERIG, date(2027, 1, 1), date(2027, 2, 1), NL, rijen[0]["start"], a + 40 * KWARTIER)
    [d] = dagen                                                          # dagen zonder gegevens komen er niet in
    assert (d["begin"], d["kwartieren"], d["ontbreekt"], d["geschat"], d["zonder_tarief"]) == ("2027-01-05", 30, 2, 1, 30)
    assert (d["inkoop"], d["inkoop_zonder"], d["voor_contract"]) == (30, 30, 30)       # DYN begint pas in februari
    # een hele dag weg telt wel, met zijn vaste kosten
    c = controleer([{**VAST, "vast_maand": 31}])
    dagen = per_dag([_rij(a), _rij(a + 2 * 86400)], c, OVERIG, date(2027, 1, 1), date(2027, 2, 1), NL, a, a + 2 * 86400 + KWARTIER)
    netto = 1 - 628.69 / 12 / 31                                        # vaste leveringskosten min belastingkorting
    assert [x["ontbreekt"] for x in dagen] == [95, 96, 0] and dagen[1]["vast_eur"] == pytest.approx(netto)
    assert [x["zonder_netbeheer"] for x in dagen] == [1, 1, 1]
    [m] = per_maand(dagen)
    assert (m["begin"], m["ontbreekt"], m["kwartieren"]) == ("2027-01-01", 191, 2) and m["vast_eur"] == pytest.approx(3 * netto)
    assert per_dag([], c, OVERIG, date(2027, 1, 1), date(2027, 2, 1), NL, None, a) == []


@pytest.mark.parametrize("fout", [
    [VAST, VAST], [{**VAST, "inkoop": None}], [{**VAST, "vanaf": "1-1-2027"}], [{**VAST, "inkoop": 26.8}],
    [{**VAST, "soort": "anders"}], [{**VAST, "netbeheer_maand": 1}], [{**VAST, "inkoop": float("nan")}]])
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
    d, _, n = per_dag(rijen, controleer([DYN]), OVERIG, date(2027, 1, 30), date(2027, 2, 2), NL, a, _ts(2027, 2, 1, 0, 30))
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
    assert voor["contracten"] == [] and voor["voorstel"]["soort"] == "vast"
    assert [x["netbeheerder"] for x in voor["netbeheer"]] == ["enexis"] and [x["naam"] for x in voor["netbeheerders"]] == [
        "Coteq", "Enexis", "Liander", "RENDO", "Stedin", "Westland Infra"]
    assert [b["energiebelasting"] for b in voor["belasting"]] == [0.11085, 0.1]      # zoals in het bestand van de site
    periode = {"type": "kosten/periode", "van": "2026-12-01", "tot": "2027-01-01"}
    [d] = (await _ws(c, **periode))["result"]["items"]
    assert d["zonder_tarief"] == d["kwartieren"] == 42 and d["ontbreekt"] == 0

    r = await _ws(c, type="contracten/bewaar", contracten=[{**DAL, "vanaf": "2026-12-01"}])
    assert r["success"] and r["result"]["contracten"][0]["vanaf"] == "2026-12-01"
    [d] = (await _ws(c, **periode))["result"]["items"]
    # tarief 1 is dal: 0,30 kWh per kwartier, tarief 2 normaal: 0,15 kWh; verkoop 0,06 kWh, alles op tarief 1
    assert d["inkoop_eur"] == pytest.approx(42 * (0.30 * (0.09352 + 0.11085) + 0.15 * (0.19352 + 0.11085))) and d["klok"] == d["zonder_tarief"] == 0
    assert d["verkoop_eur"] == pytest.approx(42 * 0.06 * 0.04)
    dag = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert dag["dag"] == d and len(dag["kwartieren"]) == 42 and dag["tot"] - dag["van"] == 86400
    assert sum(k["inkoop_eur"] for k in dag["kwartieren"]) == pytest.approx(d["inkoop_eur"])
    [m] = (await _ws(c, type="kosten/periode", van="2026-01-01", tot="2027-01-01", per="maand"))["result"]["items"]
    assert m["begin"] == "2026-12-01" and m["inkoop_eur"] == pytest.approx(d["inkoop_eur"])

    fout = await _ws(c, type="contracten/bewaar", contracten=[{**VAST, "inkoop": None}])
    assert not fout["success"] and "inkoopprijs" in fout["error"]["message"]
    assert not (await _ws(c, type="kosten/periode", van="2025-01-01", tot="2027-01-01"))["success"]
    fout = await _ws(c, type="netbeheer/bewaar", netbeheer=[{"vanaf": "2026-12-01"}])
    assert not fout["success"] and "netbeheerder" in fout["error"]["message"]
    r = await _ws(c, type="netbeheer/bewaar", netbeheer=[{"vanaf": "2026-12-01", "netbeheerder": "liander"}])
    assert r["success"] and r["result"]["netbeheer"][0]["aansluiting"] == "3x25"
    [d] = (await _ws(c, **periode))["result"]["items"]
    assert d["vast_eur"] == pytest.approx((478.04 - 628.96) / 12 / 31) and d["zonder_netbeheer"] == 0
    # na een herstart staat het er nog
    assert await hass.config_entries.async_reload(e.entry_id)
    assert (await _ws(c, type="contracten/lees"))["result"]["contracten"][0]["inkoop_dal"] == 0.09352
    assert (await _ws(c, type="contracten/lees"))["result"]["netbeheer"][0]["netbeheerder"] == "liander"
    # weggehaald is weggehaald: Enexis komt niet vanzelf terug
    assert (await _ws(c, type="netbeheer/bewaar", netbeheer=[]))["success"]
    assert await hass.config_entries.async_reload(e.entry_id)
    assert (await _ws(c, type="contracten/lees"))["result"]["netbeheer"] == []
    await hass.services.async_call("switch", "turn_off", {"entity_id": kaart["costs"]}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert URL_KOSTEN not in boards


async def test_dynamic_customer_sees_costs_right_away(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client):
    await _start(hass, freezer, aioclient_mock, **DYNAMISCH)
    c = await _client(hass, hass_ws_client)
    d = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert d["dag"]["zonder_tarief"] == 0 and d["contracten"] == 0 and d["dynamisch_aan"] and d["meter"]
    assert d["dag"]["inkoop_eur"] == pytest.approx(sum(k["inkoop"] * k["inkoopprijs"] for k in d["kwartieren"]))
    # dezelfde prijzen voor de kosten van een wasbeurt, ook voor de gewone gebruiker
    prijzen = (await _ws(c, type="kosten/inkoopprijzen", uren=168))["result"]
    vandaag = {k["start"]: k["inkoopprijs"] for k in d["kwartieren"]}
    assert vandaag and {t: p for t, p in prijzen if t in vandaag} == pytest.approx(vandaag)
    assert not (await _ws(c, type="kosten/inkoopprijzen", uren=169))["success"]


@pytest.mark.parametrize(("inkoop", "prijs"), [(0.0, 0.20437), (1.0, 0.30437)])
async def test_price_of_a_run_without_import_follows_the_clock(hass, freezer, inkoop, prijs):
    """Draait de was op zonnestroom, dan telt de meter niets en zegt de klok of het dal is (zondag)."""
    from types import SimpleNamespace
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-27T12:00:00+01:00")
    rij = _rij(_ts(2026, 12, 27, 11), inkoop=inkoop, inkoop_dal=0.0)
    kw = SimpleNamespace(opslag=SimpleNamespace(lees=lambda *_: [rij]))
    contract = {**DAL, "vanaf": "2026-12-01", "inkoop": 0.19352, "inkoop_dal": 0.09352}
    overig = SimpleNamespace(energiebelasting=lambda _: 0.11085)
    from custom_components.mijnslimhuis.kosten import Kosten
    [[t, p]] = await Kosten(hass, None, kw, SimpleNamespace(contracten=[contract], overig=overig)).async_inkoopprijzen(6)
    assert t == rij["start"] and p == pytest.approx(prijs)


async def test_contracts_are_converted_after_the_update(recorder_mock, hass, admin, aioclient_mock, freezer, hass_storage):
    """De opslag van een oudere versie, met de getallen van Johan."""
    hass_storage["mijnslimhuis.contracten"] = {"version": 1, "minor_version": 1, "key": "mijnslimhuis.contracten", "data": {
        "contracten": [{"vanaf": "2026-12-27", "soort": "dynamisch", "naam": "Zonneplan", "inkoop": None, "inkoop_dal": None,
                        "verkoop": None, "verkoop_dal": None, "verkoopkosten": None, "vast_maand": 6.25,
                        "netbeheer_maand": 45.85, "vermindering_maand": 52.39}]}}
    e, _ = await _start(hass, freezer, aioclient_mock, **DYNAMISCH)
    kosten = e.runtime_data.contracten
    [c], [n] = kosten.contracten, kosten.netbeheer
    assert (c["naam"], c["vast_maand"], n["vanaf"], n["netbeheerder"]) == ("Zonneplan", 6.25, "2026-12-27", "enexis")
    assert sum(vaste_kosten(c, kosten.overig, date(2027, 1, d)) for d in range(1, 32)) == pytest.approx(-0.29, abs=0.005)
    # staat meteen omgezet op schijf, en een volgende start zet niet nog eens om
    bewaard = hass_storage["mijnslimhuis.contracten"]["data"]
    assert (bewaard["contracten"], bewaard["netbeheer"]) == ([c], [n])
    assert await hass.config_entries.async_reload(e.entry_id)
    assert (e.runtime_data.contracten.contracten, e.runtime_data.contracten.netbeheer) == ([c], [n])


async def test_the_kiosk_can_not_change_contracts(recorder_mock, hass, admin, aioclient_mock, freezer, hass_ws_client, monkeypatch):
    await _start(hass, freezer, aioclient_mock)
    monkeypatch.setattr("custom_components.mijnslimhuis.kiosk.is_kiosk", lambda user: True)
    c = await _client(hass, hass_ws_client)
    r = await _ws(c, type="contracten/bewaar", contracten=[VAST])
    n = await _ws(c, type="netbeheer/bewaar", netbeheer=[{"vanaf": "2027-01-01", "netbeheerder": "enexis"}])
    assert n["error"]["code"] == "not_allowed"
    assert r["error"]["code"] == "not_allowed" and (await _ws(c, type="contracten/lees"))["result"]["contracten"] == []


async def test_costs_before_the_meter_is_connected(recorder_mock, hass, entry, admin, hass_ws_client):
    """Bij de installatie is er nog geen slimme meter. Kosten kan dan al aan, en het contract is in te vullen."""
    from .conftest import setup
    assert await async_setup_component(hass, "lovelace", {})
    await setup(hass, entry)
    boards = hass.data[LOVELACE_DATA].dashboards
    kaart = (await boards[URL_SYSTEEM].async_load(False))["views"][0]["cards"][0]
    assert kaart["costs"] and kaart["contracten"] is False and URL_KOSTEN not in boards
    await hass.services.async_call("switch", "turn_on", {"entity_id": kaart["costs"]}, blocking=True)
    await hass.async_block_till_done()
    kaart = (await boards[URL_SYSTEEM].async_load(False))["views"][0]["cards"][0]
    assert kaart["contracten"] is True and URL_KOSTEN in boards
    c = await _client(hass, hass_ws_client)
    assert (await _ws(c, type="contracten/bewaar", contracten=[VAST]))["success"]
    d = (await _ws(c, type="kosten/dag", dag="2026-12-27"))["result"]
    assert d["meter"] is False and d["contracten"] == 1
    m = (await _ws(c, type="kosten/periode", van="2026-12-01", tot="2027-01-01", per="dag"))["result"]
    assert (d["dag"], m["items"], m["meter"]) == (None, [], False)                  # de kaart zegt dan dat de meter nog komt


@pytest.mark.parametrize(("inkoop", "verkoop"), [(24.1, 11.1), (13.6, 2.4), (20.4, 8.1), (27.3, 13.7)])
def test_buy_and_sell_price_belong_together(inkoop, verkoop):
    """Nagerekend van een echt scherm op 27-12-2026: Zonneplan, met de energiebelasting van 2026 (in 2027 is die 0,44 ct lager)."""
    t = Tariffs(0.02, 0.02, 0.11085, 21, False, "Zonneplan")
    assert any(round(buy_price(m / 1e5, t) * 100, 1) == inkoop and round(sell_price(m / 1e5, t) * 100, 1) == verkoop
               for m in range(0, 20000, 5))
