"""Mijn Slim Huis regelt gekoppelde Zendures: koppelen, overnemen, storingen en teruggeven, tegen nagebootste batterijen."""
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.mijnslimhuis import accusturing as S
from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.p1 import Phases
from custom_components.mijnslimhuis.zendure import ZendureFout, lees

from .conftest import setup



class Zen:
    """Een Zendure op het netwerk. Reageert meteen op zijn opdracht."""

    def __init__(self, mock, adres, sn, soc=50):
        self.sn, self.soc, self.stuk, self.geschreven = sn, soc, False, []
        self.p = {"acMode": 2, "inputLimit": 0, "outputLimit": 0, "smartMode": 0, "minSoc": 200, "socSet": 1000, "chargeMaxLimit": 2400,
                  "inverseMaxPower": 2400}
        mock.get(f"http://{adres}/properties/report", side_effect=self._lees)
        mock.post(f"http://{adres}/properties/write", side_effect=self._schrijf)

    @property
    def w(self):
        return self.p["outputLimit"] if self.p["acMode"] == 2 else -self.p["inputLimit"]

    async def _lees(self, method, url, data):
        if self.stuk:
            raise TimeoutError
        return AiohttpClientMockResponse(method, url, json={"sn": self.sn, "product": "solarFlow2400AC", "properties": {
            **self.p, "electricLevel": self.soc, "outputHomePower": max(0, self.w), "gridInputPower": max(0, -self.w)}})

    async def _schrijf(self, method, url, data):
        if self.stuk:
            raise TimeoutError
        assert data["sn"] == self.sn
        self.geschreven.append(data["properties"])
        self.p |= data["properties"]
        return AiohttpClientMockResponse(method, url, json={})


def _accu(naam, adres, sn, inhoud):
    return ConfigSubentryData(subentry_type=S.SUBENTRY, title=naam, unique_id=None, data={
        S.ADRES: adres, S.SN: sn, S.INHOUD: inhoud, S.LADEN: 2400, S.ONTLADEN: 2400, S.ONDER: 20, S.BOVEN: 100})


AUTOMATISERINGEN = [
    {"alias": "Regelt", "triggers": [], "actions": [{"if": "{{ true }}", "then": [{"action": "rest_command.zendure_x_laden", "data": {"inputLimit": 5}}]}]},
    {"alias": "Modus", "triggers": [], "actions": [{"action": "input_select.select_option", "target": {"entity_id": "input_select.zendure_modus"}, "data": {"option": "a"}}]},
    {"alias": "Wekt de regelaar", "triggers": [], "actions": [{"action": "automation.turn_on", "target": {"entity_id": "automation.regelt"}}]},
    {"alias": "Dagrapport", "triggers": [], "actions": [{"action": "automation.turn_on", "target": {"entity_id": "automation.regelt"}},
                                                        {"action": "notify.x", "data": {"message": "{{ states('sensor.zendure_soc') }}"}}]},
    {"alias": "Stond al uit", "initial_state": False, "triggers": [], "actions": [{"action": "rest_command.zendure_standby"}]},
    {"alias": "Lamp", "triggers": [], "actions": [{"action": "light.turn_on"}]},
]


class Huis:
    def __init__(self, hass, freezer, mock):
        self.hass, self.freezer = hass, freezer
        self.groot, self.klein = Zen(mock, "10.0.0.1", "A"), Zen(mock, "10.0.0.2", "B")
        self.vraag, self.meter = 600, True
        self.klok = 0.0

    async def start(self):
        await async_setup_component(self.hass, "automation", {"automation": AUTOMATISERINGEN})
        self.meet()
        self.entry = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={"smart_rules": True}, subentries_data=[
            _accu("Klein", "10.0.0.2", "B", 3), _accu("Groot", "10.0.0.1", "A", 10)])
        self.entry.add_to_hass(self.hass)
        await setup(self.hass, self.entry)
        return self

    @property
    def sturing(self):
        return self.entry.runtime_data.accusturing

    def meet(self):
        if self.meter:
            net = self.vraag - self.groot.w - self.klein.w
            self.hass.states.async_set("sensor.p1_plus", str(max(0, net)), {"unit_of_measurement": "W"}, force_update=True)
            self.hass.states.async_set("sensor.p1_min", str(max(0, -net)), {"unit_of_measurement": "W"}, force_update=True)

    async def loop(self, seconden):
        for _ in range(0, seconden, 4):
            self.freezer.tick(timedelta(seconds=4))
            self.klok += 4
            self.meet()
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done(wait_background_tasks=True)

    def aan(self):
        return {n for n in ("regelt", "modus", "wekt_de_regelaar", "dagrapport", "stond_al_uit", "lamp")
                if self.hass.states.get(f"automation.{n}").state == "on"}


@pytest.fixture
async def huis(hass, admin, aioclient_mock, freezer):
    from custom_components.mijnslimhuis.p1 import P1Sources

    freezer.move_to("2026-12-27T10:00:00+01:00")
    h = Huis(hass, freezer, aioclient_mock)
    p1 = P1Sources("test", (), (), ("sensor.p1_plus",), ("sensor.p1_min",))
    with patch("custom_components.mijnslimhuis.hub.discover_p1", return_value=p1), \
            patch("custom_components.mijnslimhuis.accusturing.monotonic", lambda: h.klok):
        yield h
        h.meter = False


async def test_only_reads_until_taken_over(huis):
    await huis.start()
    await huis.loop(120)
    assert huis.sturing.stand == S.UIT and not huis.groot.geschreven and not huis.klein.geschreven
    assert huis.sturing.laadniveau() == 50 and len(huis.aan()) == 5
    await huis.hass.config_entries.async_reload(huis.entry.entry_id)
    assert not huis.groot.geschreven and not huis.klein.geschreven           # ook niet bij herladen


async def test_take_over_and_give_back(huis):
    await huis.start()
    assert [a["naam"] for a in S.automatiseringen(huis.hass)] == ["Modus", "Regelt", "Wekt de regelaar"]
    await huis.sturing.overnemen()
    assert huis.aan() == {"dagrapport", "lamp"}
    assert huis.groot.geschreven[0] == {"smartMode": 0, "outputLimit": 0, "inputLimit": 0}
    await huis.loop(60)
    assert huis.sturing.stand == S.REGELT and huis.groot.w == 550 and huis.klein.w == 0 and huis.groot.p["smartMode"] == 1
    huis.vraag = -1200
    await huis.loop(120)
    assert huis.klein.w == -1200 and huis.groot.w == 0                       # tegenfase
    await huis.sturing.teruggeven()
    assert huis.aan() == {"regelt", "modus", "wekt_de_regelaar", "dagrapport", "lamp"} and huis.klein.w == huis.groot.w == 0
    n = len(huis.groot.geschreven)
    await huis.loop(60)
    assert len(huis.groot.geschreven) == n and huis.sturing.stand == S.UIT


async def test_nothing_changes_when_a_battery_or_the_meter_is_missing_at_the_start(huis):
    await huis.start()
    huis.klein.stuk = True
    with pytest.raises(ZendureFout, match="Klein"):
        await huis.sturing.overnemen()
    huis.klein.stuk = False
    huis.hass.states.async_set("sensor.p1_plus", "unavailable")
    with pytest.raises(ZendureFout, match="meter"):
        await huis.sturing.overnemen()
    assert len(huis.aan()) == 5 and not huis.sturing.aan and not huis.groot.geschreven


async def test_stands_still_without_the_meter_and_goes_on_by_itself(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.meter = False                                 # de meter blijft op zijn laatste waarde staan
    await huis.loop(80)
    assert huis.sturing.stand == S.METER_WEG and huis.groot.w == 0
    huis.meter = True
    await huis.loop(60)
    assert huis.sturing.stand == S.REGELT and huis.groot.w == 550


async def test_one_battery_gone_the_other_goes_on(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.groot.stuk = True                             # loopt door op 550 W
    huis.vraag = 1000
    await huis.loop(60)
    assert huis.sturing.stand == S.ACCU_WEG and huis.klein.w == 400
    huis.groot.stuk = False
    await huis.loop(120)
    assert huis.sturing.stand == S.REGELT and huis.groot.w + huis.klein.w == 950


async def test_one_missed_answer_does_not_stop_anything(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    n = len(huis.groot.geschreven)
    for _ in range(3):                                 # beide batterijen antwoorden twee keer niet: gewoon doorgaan
        huis.groot.stuk = huis.klein.stuk = True
        await huis.loop(8)
        assert huis.sturing.stand == S.REGELT
        huis.groot.stuk = huis.klein.stuk = False
        await huis.loop(8)
    assert huis.groot.w == 550 and all(p.get("outputLimit") for p in huis.groot.geschreven[n:])


async def test_stops_when_something_else_controls_too(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.groot.p |= {"outputLimit": 0}                 # de batterij is een keer opnieuw gestart: gewoon verder
    await huis.loop(60)
    assert huis.sturing.stand == S.REGELT and huis.groot.w == 550
    for _ in range(30):
        huis.groot.p |= {"acMode": 1, "inputLimit": 2000, "outputLimit": 0}
        await huis.loop(4)
        if huis.sturing.stand == S.ANDERS:
            break
    assert huis.sturing.stand == S.ANDERS and not huis.sturing.aan
    n = len(huis.groot.geschreven)
    await huis.loop(60)
    assert len(huis.groot.geschreven) == n
    assert huis.sturing.toestand()["uitgezet"] == ["Modus", "Regelt", "Wekt de regelaar"]
    await huis.sturing.teruggeven()
    assert "regelt" in huis.aan()


async def test_reload_and_shutdown_stop_the_batteries_and_it_goes_on_after(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    assert await huis.hass.config_entries.async_unload(huis.entry.entry_id)
    assert huis.groot.w == 0 and huis.groot.p["smartMode"] == 0              # ook na stroomuitval stil
    with patch.object(S.Store, "async_load", return_value={"aan": True, "uitgezet": ["automation.regelt"]}):
        await huis.hass.config_entries.async_setup(huis.entry.entry_id)
    await huis.loop(120)
    assert huis.sturing.stand == S.REGELT and huis.groot.w == 550 and huis.sturing.uitgezet == ["automation.regelt"]
    await huis.hass.async_stop(force=True)
    assert huis.groot.w == 0


async def test_follows_the_plan_and_sets_the_limits(huis):
    await huis.start()
    huis.groot.p["minSoc"] = 100
    await huis.sturing.overnemen()

    class Advies:
        def nu(self):
            return "laden", 80

        def duur(self):
            return False

        def net_max(self):
            return grens

    grens = 5000

    huis.sturing.advies = Advies()
    await huis.loop(20)
    assert huis.groot.w == -2400 and huis.klein.w == -1000 - 1000 and huis.groot.p["minSoc"] == 200      # samen onder 5000 W
    grens = 3600
    await huis.loop(8)
    assert huis.groot.w == -2400 and huis.klein.w == -600
    huis.groot.soc = huis.klein.soc = 80
    await huis.loop(20)
    assert huis.groot.w == huis.klein.w == 0


async def test_charging_time_counts_the_battery_that_takes_longest(huis):
    await huis.start()
    klein = next(b for b in huis.sturing.batterijen if b.k[S.SN] == "B")
    groot = next(b for b in huis.sturing.batterijen if b.k[S.SN] == "A")
    klein.k, groot.k = {**klein.k, S.INHOUD: 3, S.LADEN: 1400}, {**groot.k, S.INHOUD: 12, S.LADEN: 1800}
    for b, soc in ((groot, 20), (klein, 20)):
        b.rapport = replace(b.rapport, soc=soc)
    accu = huis.sturing.accu(0.8)                                       # de grote doet er 9,6 kWh / 1,8 kW = 5 uur en 20 minuten over
    assert 15 * 0.8 / accu.laden == pytest.approx(9.6 / 1.8) and accu.ontladen == pytest.approx(4.8)
    klein.rapport = replace(klein.rapport, soc=100)
    assert huis.sturing.accu(0.8).laden == pytest.approx(1.8)
    groot.rapport = replace(groot.rapport, soc=100)
    assert huis.sturing.accu(0.8).laden == pytest.approx(3.2)


async def test_measures_how_fast_a_battery_follows(huis):
    await huis.start()
    with pytest.raises(ZendureFout, match="regelt"):
        await huis.sturing.snelheid()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.vraag = 1000
    meet = huis.meet

    def met_fases():
        meet()
        for f, w in (("l1", huis.vraag), ("l2", -huis.klein.w), ("l3", -huis.groot.w)):
            huis.hass.states.async_set(f"sensor.{f}", str(w), {"unit_of_measurement": "W"})

    huis.meet = met_fases

    def w(zen):                                        # begint na 3 s, daarna 100 W per seconde
        doel, wacht = zen.p["outputLimit"] if zen.p["acMode"] == 2 else -zen.p["inputLimit"], 3
        if doel != getattr(zen, "doel", 0):
            zen.doel, zen.van, zen.sinds = doel, getattr(zen, "nu", 0), huis.klok
        weg = max(0, huis.klok - zen.sinds - wacht) * 100 if hasattr(zen, "sinds") else 0
        van = getattr(zen, "van", 0)
        zen.nu = van + max(-weg, min(weg, getattr(zen, "doel", 0) - van))
        return zen.nu

    uitslag = []

    async def seconde(_s):
        huis.klok += 1
        huis.freezer.tick(timedelta(seconds=1))
        huis.meet()
        uitslag.append(huis.groot.w + huis.klein.w)

    fases = Phases(tuple({"name": f.upper(), "plus": f"sensor.{f}", "minus": None} for f in ("l1", "l2", "l3")))
    with patch.object(Zen, "w", property(w)), patch.object(S.asyncio, "sleep", seconde), patch.object(S, "discover_phases", return_value=fases):
        met_fases()
        await huis.sturing._meet_alles()
        assert {b.k[S.NAAM]: huis.sturing.fases[b.id] for b in huis.sturing.batterijen} == {"Klein": "L2", "Groot": "L3"}
        assert huis.sturing._fasen().grens == 5000
    assert huis.sturing._fasen() is None                # zonder fases op de meter telt het totaal
    s = [b["snelheid"] for b in huis.sturing.toestand()["batterijen"]]
    assert all(x[k]["wacht"] == pytest.approx(3, abs=1) and x[k]["helling"] == pytest.approx(100, abs=15) for x in s for k in ("laden", "ontladen"))
    assert max(uitslag) <= 950 and min(uitslag) >= -S.MEET_WATT               # nooit meer dan het huis vraagt
    assert huis.groot.w == huis.klein.w == 0 and huis.sturing.stand == S.START
    await huis.loop(120)
    assert huis.sturing.stand == S.REGELT and huis.groot.w == 950


async def test_giving_back_stops_a_measurement(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    keer = 0

    async def seconde(_s):
        nonlocal keer
        keer += 1
        if keer == 3:
            huis.sturing._breek_af = True

    with patch.object(S.asyncio, "sleep", seconde):
        await huis.sturing._meet_alles()
    assert keer == 3 and huis.groot.w == huis.klein.w == 0 and not huis.sturing.snelheden
    await huis.sturing.teruggeven()
    assert "regelt" in huis.aan()


async def test_link_a_battery(huis):
    await huis.start()
    h, start = huis.hass, huis.hass.config_entries.subentries
    f = await start.async_init((huis.entry.entry_id, S.SUBENTRY), context={"source": "user"})
    assert f["type"] is FlowResultType.MENU
    f = await start.async_configure(f["flow_id"], {"next_step_id": "zendure"})
    assert f["type"] is FlowResultType.FORM
    f = await start.async_configure(f["flow_id"], {S.ADRES: "10.0.0.1"})
    assert f["errors"] == {S.ADRES: "al_gekoppeld"}
    huis.groot.stuk = True
    f = await start.async_configure(f["flow_id"], {S.ADRES: "10.0.0.1"})
    assert f["errors"] == {S.ADRES: "niet_bereikbaar"}
    huis.groot.stuk, huis.groot.sn = False, "C"
    f = await start.async_configure(f["flow_id"], {S.ADRES: " http://10.0.0.1/ "})
    assert f["step_id"] == "batterij"
    f = await start.async_configure(f["flow_id"], {S.NAAM: "Derde", S.INHOUD: 5, S.LADEN: 800, S.ONTLADEN: 800, S.ONDER: 10, S.BOVEN: 100})
    await h.async_block_till_done()
    assert f["type"] is FlowResultType.CREATE_ENTRY and len(huis.sturing.batterijen) == 3


async def test_only_an_administrator_may_take_over(huis, hass_ws_client, hass_read_only_access_token):
    await huis.start()
    ws = await hass_ws_client(huis.hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "mijnslimhuis/batterij", "wat": "overnemen"})
    assert not (await ws.receive_json())["success"] and not huis.sturing.aan
    ws = await hass_ws_client(huis.hass)
    await ws.send_json({"id": 1, "type": "mijnslimhuis/batterij", "wat": "bekijk"})
    assert [a["naam"] for a in (await ws.receive_json())["result"]["automatiseringen"]] == ["Modus", "Regelt", "Wekt de regelaar"]
    await ws.send_json({"id": 2, "type": "mijnslimhuis/batterij", "wat": "overnemen"})
    assert (await ws.receive_json())["success"] and huis.sturing.aan
    await huis.loop(8)
    eid = er.async_get(huis.hass).async_get_entity_id("sensor", DOMAIN, "msh_battery_control")
    assert huis.hass.states.get(eid).state == S.REGELT


def test_an_address_that_is_not_a_zendure():
    for x in ({}, [], {"sn": "x", "properties": {}}, None):
        with pytest.raises(ZendureFout):
            lees(x)
