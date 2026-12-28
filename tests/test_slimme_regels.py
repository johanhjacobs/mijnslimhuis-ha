"""Slimme regels in een draaiende Home Assistant: koppelen, meekijken, schakelen en altijd netjes terugzetten."""
from dataclasses import replace
from datetime import date, timedelta
import json

from homeassistant.components.frontend import DATA_PANELS
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntryDisabler, ConfigSubentryData
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
import pytest

from custom_components.mijnslimhuis import koppelen as K, regels as R
from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL
from custom_components.mijnslimhuis.dashboards import URL_REGELS
from custom_components.mijnslimhuis.diagnostics import async_get_config_entry_diagnostics
from custom_components.mijnslimhuis.regel_entiteiten import RegelStatus
from custom_components.mijnslimhuis.regelaar import SUBENTRY

from .conftest import setup
from .test_blocks import OPTIES, _echte_rijen
from .test_prices import CATALOG, _nordpool

BOILER = {K.SOORT: "boiler", K.NAAM: "Boiler", K.WANNEER: R.BEHALVE_ROOD, K.ENTITEIT: "input_boolean.boiler",
          K.WAARDE_IN: "on", K.WAARDE_UIT: "off"}
AUTO = {K.SOORT: "auto", K.NAAM: "Laadpaal", K.WANNEER: R.ALLEEN_GROEN, K.ENTITEIT: "input_select.laadpaal",
        K.WAARDE_IN: "Laden", K.WAARDE_UIT: "Pauze"}
BATTERIJ = {K.SOORT: "batterij", K.NAAM: "Thuisbatterij", K.ENTITEIT: "input_select.batterij", K.WAARDE_IN: "manual",
            K.EXTRA: "input_number.vermogen", K.EXTRA_WAARDE: -2000}
WARMTE = {K.SOORT: "warmte", K.NAAM: "Warm water", K.ENTITEIT: "input_number.water", K.GRADEN_HOGER: 8, K.GRADEN_LAGER: 10}
WATER = {K.SOORT: "warmte", K.NAAM: "Warm water", K.ENTITEIT: "input_number.water", K.DOEL_GROEN: 58, K.DOEL_GEWOON: 50, K.DOEL_ROOD: 42}
ZON = {K.SOORT: "zon", K.NAAM: "Zonnepanelen", K.PANELEN_MANIER: R.BEGRENZEN, K.ENTITEIT: "input_number.limiet", K.WAARDE_IN: 0}


class Huis:
    """Een huis met wat nep-apparaten en de integratie, op een echte dag met echte prijzen."""

    def __init__(self, hass, freezer):
        self.hass, self.freezer = hass, freezer

    async def start(self, *koppelingen, aan=True, **opties):
        h = self.hass
        assert await async_setup_component(h, "homeassistant", {})
        assert await async_setup_component(h, "input_boolean", {"input_boolean": {
            "boiler": {"initial": True}, "auto_aangesloten": {"initial": True}, "los": {}}})
        assert await async_setup_component(h, "input_select", {"input_select": {
            "laadpaal": {"options": ["Laden", "Pauze"]}, "batterij": {"options": ["smart", "manual", "off"]}}})
        assert await async_setup_component(h, "input_number", {"input_number": {
            "vermogen": {"min": -3000, "max": 3000, "initial": 0}, "water": {"min": 30, "max": 65, "initial": 50},
            "limiet": {"min": 0, "max": 5000, "initial": 5000}}})
        self.entry = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={**OPTIES, "smart_rules": True, **opties}, subentries_data=[
            ConfigSubentryData(data=k, subentry_type=SUBENTRY, title=k[K.NAAM], unique_id=None) for k in koppelingen])
        self.entry.add_to_hass(h)
        await setup(h, self.entry)
        if aan:
            for r in self.regelaar.regels.values():
                self.regelaar.zet_optie(r, "meekijken", False)
            await h.async_block_till_done()
        return self

    @property
    def regelaar(self):
        return self.entry.runtime_data.regelaar

    def regel(self, i=0):
        return list(self.regelaar.regels.values())[i]

    def st(self, eid):
        return self.hass.states.get(eid).state

    async def straks(self, minuten: float = 1):
        self.freezer.tick(timedelta(minutes=minuten))
        await self.tik()

    async def tik(self):
        async_fire_time_changed(self.hass, dt_util.utcnow().replace(second=4))
        await self.hass.async_block_till_done(wait_background_tasks=True)

    async def alsof(self, wat):
        await self.dienst("select", "select_option", "msh_select_rules_pretend", option=wat)

    def eid(self, domein, uid):
        return er.async_get(self.hass).async_get_entity_id(domein, DOMAIN, uid)

    async def dienst(self, domein, dienst, uid, **data):
        await self.hass.services.async_call(domein, dienst, {"entity_id": self.eid(domein, uid), **data}, blocking=True)
        await self.hass.async_block_till_done()

    async def zet(self, eid, waarde):
        d = eid.split(".")[0]
        dienst, data = {"input_boolean": (f"turn_{waarde}", {}), "input_select": ("select_option", {"option": waarde}),
                        "input_number": ("set_value", {"value": waarde})}[d]
        await self.hass.services.async_call(d, dienst, {"entity_id": eid, **data}, blocking=True)
        await self.hass.async_block_till_done()


@pytest.fixture
async def huis(hass, admin, aioclient_mock, freezer):
    freezer.move_to("2026-12-07T13:30:10+01:00")
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    _nordpool(hass, {d.isoformat(): _echte_rijen(d) for d in (date(2026, 11, 29) + timedelta(days=n) for n in range(10))})
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    return Huis(hass, freezer)


# ---- meekijken en schakelen ----
async def test_a_new_device_only_watches(huis):
    await huis.start(BOILER, aan=False)
    await huis.alsof("rood")
    assert huis.regel().meekijken and huis.st("input_boolean.boiler") == "on"
    log = huis.hass.states.get(huis.eid("sensor", "msh_rules")).attributes["log"]
    assert log[0]["naam"] == "Boiler" and log[0]["tekst"].startswith("Zou nu uit gaan. Stroom is nu duur") and log[0]["soort"] == "meekijken"
    assert huis.st(huis.eid("sensor", "msh_rules")) == "rood"


async def test_boiler_off_at_red_and_back_on(huis):
    await huis.start(BOILER)
    assert huis.st("input_boolean.boiler") == "on" and not huis.regelaar.log
    await huis.alsof("rood")
    assert huis.st("input_boolean.boiler") == "off"
    await huis.straks(16)                              # doen alsof stopt vanzelf
    assert huis.st("input_boolean.boiler") == "on" and huis.regelaar.alsof is None
    assert [x["tekst"].split(".")[0] for x in huis.regelaar.log] == ["Uit", "Aan"]


async def test_boiler_that_was_already_off_stays_off(huis):
    """Vakantie: de boiler staat zelf uit. Dan zetten wij hem na rood niet aan."""
    await huis.start(BOILER)
    await huis.zet("input_boolean.boiler", "off")
    await huis.alsof("rood")
    await huis.straks(16)
    assert huis.st("input_boolean.boiler") == "off"
    await huis.zet("input_boolean.boiler", "on")       # weer thuis: gewoon weer mee
    await huis.alsof("rood")
    assert huis.st("input_boolean.boiler") == "off"
    await huis.alsof("gewoon")
    assert huis.st("input_boolean.boiler") == "on"


async def test_hand_wins_until_the_next_change(huis):
    await huis.start(BOILER)
    await huis.alsof("rood")
    await huis.zet("input_boolean.boiler", "on")
    await huis.straks()
    await huis.straks()
    assert huis.st("input_boolean.boiler") == "on"
    assert huis.hass.states.get(huis.eid("sensor", f"msh_regel_{huis.regel().id}_status")).attributes["anders_gezet"]


async def test_on_anyway(huis):
    await huis.start(BOILER)
    await huis.alsof("rood")
    uid = f"msh_regel_{huis.regel().id}_nu_aan"
    await huis.dienst("switch", "turn_on", uid)
    assert huis.st("input_boolean.boiler") == "on" and huis.st(huis.eid("switch", uid)) == "on"
    await huis.dienst("switch", "turn_off", uid)
    assert huis.st("input_boolean.boiler") == "off"


async def test_car_charges_at_green_and_waits_otherwise(huis):
    await huis.start({**AUTO, K.ALLEEN_ALS: "input_boolean.auto_aangesloten"})
    await huis.alsof("gewoon")
    assert huis.st("input_select.laadpaal") == "Pauze"
    await huis.alsof("groen")
    assert huis.st("input_select.laadpaal") == "Laden"
    await huis.zet("input_boolean.auto_aangesloten", "off")
    await huis.straks()
    assert huis.st("input_select.laadpaal") == "Pauze" and huis.regel().besluit.tekst == "De auto is niet aangesloten."


async def test_battery_charges_from_the_grid_only_below_zero(huis):
    await huis.start(BATTERIJ)
    for wat in ("groen", "verkoop_onder_nul"):
        await huis.alsof(wat)
        assert huis.st("input_select.batterij") == "smart"
    await huis.alsof("inkoop_onder_nul")
    assert (huis.st("input_select.batterij"), float(huis.st("input_number.vermogen"))) == ("manual", -2000)
    await huis.alsof("niet")
    assert (huis.st("input_select.batterij"), float(huis.st("input_number.vermogen"))) == ("smart", 0)


async def test_hot_water_has_three_own_temperatures(huis):
    await huis.start(WATER)
    w = lambda: float(huis.st("input_number.water"))  # noqa: E731
    assert w() == 50 and not huis.regelaar.log
    await huis.zet("input_number.water", 60)           # een badknop van een andere integratie
    await huis.straks()
    assert w() == 60 and huis.hass.states.get(huis.eid("sensor", f"msh_regel_{huis.regel().id}_status")).attributes["anders_gezet"]
    for wat, graden in (("groen", 58), ("gewoon", 50), ("rood", 42), ("gewoon", 50)):
        await huis.alsof(wat)
        assert w() == graden
    huis.regelaar.zet_aan(False)
    await huis.hass.async_block_till_done()
    assert w() == 50


async def test_residents_change_the_temperatures_themselves(huis):
    await huis.start({**WATER, K.HOOGSTE: 58})
    uid = f"msh_regel_{huis.regel().id}_doel_"
    await huis.alsof("groen")
    assert huis.regel().besluit.tekst.endswith("Doel 58 °C.")
    await huis.dienst("number", "set_value", uid + "groen", value=55)       # geldt nu: meteen
    assert float(huis.st("input_number.water")) == 55
    await huis.dienst("number", "set_value", uid + "gewoon", value=48)      # geldt straks
    assert float(huis.st("input_number.water")) == 55
    await huis.alsof("gewoon")
    assert float(huis.st("input_number.water")) == 48
    with pytest.raises(ServiceValidationError):                              # grens van de beheerder
        await huis.dienst("number", "set_value", uid + "groen", value=59)
    await huis.hass.config_entries.async_reload(huis.entry.entry_id)
    await huis.hass.async_block_till_done()
    assert float(huis.st(huis.eid("number", uid + "groen"))) == 55
    assert huis.hass.states.get(huis.eid("number", uid + "groen")).attributes["max"] == 58


async def test_older_coupling_becomes_three_temperatures(huis):
    """Gekoppeld met proef2 als 8 hoger en 10 lager, met het water op 50."""
    await huis.start(WARMTE)
    assert huis.regel().graden == {K.DOEL_GROEN: 58, K.DOEL_GEWOON: 50, K.DOEL_ROOD: 40}
    await huis.alsof("rood")
    assert float(huis.st("input_number.water")) == 40


async def test_older_coupling_that_is_busy_keeps_its_own_base(huis):
    await huis.start(WARMTE, aan=False)
    r = huis.regel()
    r.graden, r.geheugen, r.gezet, r.meekijken = None, {"input_number.water": {"was": 50, "gezet": 58}}, "hoger", False
    await huis.zet("input_number.water", 58)
    await huis.straks()
    assert r.graden[K.DOEL_GEWOON] == 50 and float(huis.st("input_number.water")) == 50


async def test_watching_never_touches_the_water_and_a_test_puts_it_back(huis):
    await huis.start(WATER, aan=False)
    await huis.zet("input_number.water", 53)
    await huis.alsof("groen")
    assert float(huis.st("input_number.water")) == 53
    await huis.dienst("button", "press", f"msh_regel_{huis.regel().id}_testen")
    assert float(huis.st("input_number.water")) == 58
    await huis.straks(2)
    assert float(huis.st("input_number.water")) == 53


async def test_thermostat_goes_a_little_up_and_down(huis):
    """Aan een thermostaat draait de bewoner zelf: dat is steeds de nieuwe basis."""
    async def zet(call):
        huis.hass.states.async_set("climate.woon", "heat", {"temperature": call.data["temperature"]})

    huis.hass.services.async_register("climate", "set_temperature", zet)
    huis.hass.states.async_set("climate.woon", "heat", {"temperature": 20})
    await huis.start({**WARMTE, K.ENTITEIT: "climate.woon", K.GRADEN_HOGER: 0.5, K.GRADEN_LAGER: 0.5})
    w = lambda: huis.hass.states.get("climate.woon").attributes["temperature"]  # noqa: E731
    assert huis.eid("number", f"msh_regel_{huis.regel().id}_doel_groen") is None
    for wat, graden in (("groen", 20.5), ("rood", 19.5), ("gewoon", 20)):
        await huis.alsof(wat)
        assert w() == graden
    huis.hass.states.async_set("climate.woon", "heat", {"temperature": 21})
    await huis.alsof("rood")
    assert w() == 20.5


async def test_panels_are_limited_after_five_minutes_and_given_back(huis):
    await huis.start(ZON)
    huis.hass.states.async_set("sensor.x", "1")
    hub = huis.entry.runtime_data.hub
    hub.net_power, hub.solar_power, hub.battery_power, hub.battery_soc = (lambda: -2500), (lambda: 3000), (lambda: 0), (lambda: 100)
    limiet = lambda: float(huis.st("input_number.limiet"))  # noqa: E731
    await huis.alsof("verkoop_onder_nul")
    assert limiet() == 5000
    for _ in range(5):
        await huis.straks()
    assert limiet() == 0 and huis.regel().besluit.reden == "verkoop_negatief"
    await huis.alsof("gewoon")
    assert limiet() == 5000


async def test_own_sun(huis):
    await huis.start({**AUTO, K.VERMOGEN: 2000})
    hub = huis.entry.runtime_data.hub
    hub.net_power, hub.battery_power = (lambda: -2200), (lambda: 0)
    await huis.alsof("gewoon")
    assert huis.st("input_select.laadpaal") == "Pauze"
    for _ in range(6):
        await huis.straks()
    assert huis.st("input_select.laadpaal") == "Laden" and huis.regel().besluit.reden == "zon"
    hub.net_power = lambda: -100                       # hij gebruikt nu zelf de zon
    await huis.straks(11)
    assert huis.st("input_select.laadpaal") == "Laden"


# ---- terugzetten ----
async def test_everything_back_when_switched_off(huis):
    await huis.start(BOILER, WARMTE)
    await huis.alsof("rood")
    assert huis.st("input_boolean.boiler") == "off" and float(huis.st("input_number.water")) == 40
    await huis.dienst("switch", "turn_off", "msh_switch_rules")
    assert huis.st("input_boolean.boiler") == "on" and float(huis.st("input_number.water")) == 50
    assert huis.st(huis.eid("sensor", f"msh_regel_{huis.regel().id}_status")) == "staat_uit"


@pytest.mark.parametrize("hoe", ["meekijken", "regel_uit", "verwijderd", "anders_gekoppeld", "uitgeschakeld", "integratie_weg", "ha_stopt"])
async def test_never_leaves_the_boiler_off(huis, hoe):
    await huis.start(BOILER)
    await huis.alsof("rood")
    assert huis.st("input_boolean.boiler") == "off"
    r, cfg = huis.regel(), huis.hass.config_entries
    if hoe == "meekijken":
        await huis.dienst("switch", "turn_on", f"msh_regel_{r.id}_meekijken")
    elif hoe == "regel_uit":
        await huis.dienst("switch", "turn_off", f"msh_regel_{r.id}_aan")
    elif hoe == "verwijderd":
        cfg.async_remove_subentry(huis.entry, r.id)
    elif hoe == "anders_gekoppeld":
        cfg.async_update_subentry(huis.entry, huis.entry.subentries[r.id], data={**BOILER, K.ENTITEIT: "input_boolean.los"})
    elif hoe == "uitgeschakeld":
        await cfg.async_set_disabled_by(huis.entry.entry_id, ConfigEntryDisabler.USER)
    elif hoe == "integratie_weg":
        await cfg.async_remove(huis.entry.entry_id)
    else:
        for job in huis.hass._shutdown_jobs:
            await huis.hass.async_run_hass_job(job.job, *job.args)
    await huis.hass.async_block_till_done()
    assert huis.st("input_boolean.boiler") == "on"


async def test_reload_changes_nothing_and_remembers(huis):
    await huis.start(BOILER, WARMTE)
    await huis.alsof("rood")
    keer = []
    huis.hass.bus.async_listen("call_service", callback(lambda e: keer.append(e.data["domain"])))
    assert await huis.hass.config_entries.async_reload(huis.entry.entry_id)
    await huis.hass.async_block_till_done()
    assert not [d for d in keer if d.startswith("input_")] and not huis.regel().meekijken
    assert float(huis.st("input_number.water")) == 40
    await huis.alsof("gewoon")
    assert float(huis.st("input_number.water")) == 50 and huis.st("input_boolean.boiler") == "on"


# ---- als er iets misgaat ----
async def test_unreachable_device_is_retried_and_reported_once(huis):
    await huis.start(BOILER)
    huis.hass.states.async_set("input_boolean.boiler", "unavailable")
    await huis.alsof("rood")
    await huis.straks()
    assert "niet bereikbaar" in huis.regel().fout
    assert len([x for x in huis.regelaar.log if x["soort"] == "fout"]) == 1
    huis.hass.states.async_set("input_boolean.boiler", "on")
    await huis.straks()
    assert huis.st("input_boolean.boiler") == "off" and huis.regel().fout is None
    await huis.alsof("gewoon")
    assert huis.st("input_boolean.boiler") == "on"


async def test_one_broken_device_does_not_stop_the_others(huis):
    await huis.start({**AUTO, K.ENTITEIT: "input_select.bestaat_niet"}, BOILER)
    await huis.alsof("rood")
    assert huis.st("input_boolean.boiler") == "off" and "bestaat niet" in huis.regel(0).fout


async def test_without_prices_everything_is_normal(huis):
    await huis.start(BOILER, AUTO, dynamic_price=False)
    await huis.straks(20)
    assert huis.st("input_boolean.boiler") == "on" and huis.st("input_select.laadpaal") == "Laden"


# ---- testen ----
async def test_test_button_works_while_watching(huis):
    await huis.start(BOILER, BATTERIJ, aan=False)
    for r in huis.regelaar.regels.values():
        await huis.dienst("button", "press", f"msh_regel_{r.id}_testen")
    assert huis.st("input_boolean.boiler") == "off" and huis.st("input_select.batterij") == "manual"
    await huis.straks(2)
    assert huis.st("input_boolean.boiler") == "on" and huis.st("input_select.batterij") == "smart"
    assert float(huis.st("input_number.vermogen")) == 0 and all(r.meekijken for r in huis.regelaar.regels.values())


# ---- seintje ----
async def test_message_once_per_block(huis):
    berichten = []
    huis.hass.services.async_register("notify", "mobile_app_telefoon", lambda c: berichten.append(dict(c.data)))
    await huis.start({K.SOORT: "seintje", K.NAAM: "Seintje", K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    begin = next(b.start for b in huis.entry.runtime_data.prices.blocks("goedkoop", 3, dt_util.utcnow()) if not b.expected)
    if not 7 <= dt_util.as_local(begin).hour < 21:
        huis.freezer.move_to(dt_util.as_local(begin).replace(hour=20) - timedelta(days=1))
    else:
        huis.freezer.move_to(begin)
    for _ in range(3):
        await huis.straks()
    assert len(berichten) == 1 and "goedkoop" in berichten[0]["title"]


# ---- eigen acties en knoppen ----
async def test_own_actions_and_buttons(huis):
    actie = lambda stand: [{"action": f"input_boolean.turn_{stand}", "target": {"entity_id": "input_boolean.boiler"}}]  # noqa: E731
    assert await async_setup_component(huis.hass, "script", {"script": {
        "langzaam": {"sequence": [{"action": "input_select.select_option", "target": {"entity_id": "input_select.laadpaal"}, "data": {"option": "Pauze"}}]},
        "gewoon": {"sequence": [{"action": "input_select.select_option", "target": {"entity_id": "input_select.laadpaal"}, "data": {"option": "Laden"}}]}}})
    await huis.start({K.SOORT: "boiler", K.NAAM: "B", K.WANNEER: R.BEHALVE_ROOD, K.ACTIES_IN: actie("on"), K.ACTIES_UIT: actie("off")},
                     {K.SOORT: "apparaat", K.NAAM: "A", K.WANNEER: R.BEHALVE_ROOD, K.ENTITEIT: "script.gewoon", K.TERUG_KNOP: "script.langzaam"})
    await huis.alsof("rood")
    assert (huis.st("input_boolean.boiler"), huis.st("input_select.laadpaal")) == ("off", "Pauze")
    await huis.alsof("gewoon")
    assert (huis.st("input_boolean.boiler"), huis.st("input_select.laadpaal")) == ("on", "Laden")


# ---- koppelscherm ----
async def _loop(huis, soort, *stappen):
    flows = huis.hass.config_entries.subentries
    res = await flows.async_init((huis.entry.entry_id, SUBENTRY), context={"source": "user"})
    assert res["type"] == "menu" and res["menu_options"] == list(R.SOORTEN)
    res = await flows.async_configure(res["flow_id"], {"next_step_id": soort})
    for stap in stappen:
        res = await flows.async_configure(res["flow_id"], stap)
    await huis.hass.async_block_till_done()
    return res


async def test_couple_a_boiler_in_three_small_steps(huis):
    assert await async_setup_component(huis.hass, "lovelace", {})
    assert await async_setup_component(huis.hass, "frontend", {})
    await huis.start()
    panelen = huis.hass.data[DATA_PANELS]
    assert panelen[URL_REGELS].require_admin and huis.eid("switch", "msh_switch_rules") is None   # klant ziet nog niets
    res = await _loop(huis, "boiler", {K.NAAM: "Boiler zolder", K.WANNEER: R.BEHALVE_ROOD, K.ENTITEIT: "input_boolean.boiler"},
                      {K.WAARDE_IN: "on", K.WAARDE_UIT: "off"}, {})
    assert res["type"] == "create_entry" and res["title"] == "Boiler zolder"
    sub = next(iter(huis.entry.subentries.values()))
    assert dict(sub.data) == {**BOILER, K.NAAM: "Boiler zolder", K.RESULTAAT: None}
    assert not panelen[URL_REGELS].require_admin and huis.regel().meekijken
    kaart = (await huis.hass.data[LOVELACE_DATA].dashboards[URL_REGELS].async_load(False))["views"][0]["cards"][0]
    assert kaart["apparaten"][0]["status"].startswith("sensor.boiler_zolder") and "klaar_om" in kaart["apparaten"][0]
    json.dumps(kaart)
    huis.hass.config_entries.async_remove_subentry(huis.entry, sub.subentry_id)
    await huis.hass.async_block_till_done()
    assert panelen[URL_REGELS].require_admin and huis.eid("switch", "msh_switch_rules") is None


@pytest.mark.parametrize(("soort", "stappen", "data"), [
    ("batterij", [{K.NAAM: "Accu", K.ENTITEIT: "input_select.batterij"},
                  {K.WAARDE_IN: "manual", K.EXTRA: "input_number.vermogen", K.EXTRA_WAARDE: -2000}, {}], {**BATTERIJ, K.NAAM: "Accu"}),
    ("zon", [{K.NAAM: "Zonnepanelen", K.PANELEN_MANIER: R.BEGRENZEN, K.ENTITEIT: "input_number.limiet"}, {K.WAARDE_IN: 0}, {}], ZON),
    ("warmte", [{K.NAAM: "Warm water", K.ENTITEIT: "input_number.water"},
                {K.DOEL_GROEN: 58, K.DOEL_GEWOON: 50, K.DOEL_ROOD: 42}, {K.RESULTAAT: "sensor.water"}],
     {**WATER, K.RESULTAAT: "sensor.water"}),
    ("auto", [{K.NAAM: "Laadpaal", K.WANNEER: R.ALLEEN_GROEN, K.ENTITEIT: "input_select.laadpaal"},
              {K.WAARDE_IN: "Laden", K.WAARDE_UIT: "Pauze"}, {K.ALLEEN_ALS: "input_boolean.auto_aangesloten", K.VERMOGEN: 7000}],
     {**AUTO, K.ALLEEN_ALS: "input_boolean.auto_aangesloten", K.VERMOGEN: 7000}),
])
async def test_couple_the_others(huis, soort, stappen, data):
    await huis.start()
    res = await _loop(huis, soort, *stappen)
    assert res["type"] == "create_entry" and dict(res["data"]) == {K.RESULTAAT: None, **data}


async def test_coupling_mistakes_get_a_clear_answer(huis):
    await huis.start(BOILER)
    basis = {K.NAAM: "X", K.WANNEER: R.BEHALVE_ROOD}
    for invoer, fout in (({**basis}, {K.ENTITEIT: "entiteit_leeg"}), ({**basis, K.NAAM: " "}, {K.NAAM: "naam_leeg"}),
                         ({**basis, K.ENTITEIT: "input_boolean.boiler"}, {K.ENTITEIT: "al_gekoppeld"}),
                         ({**basis, K.ENTITEIT: "input_boolean.weg"}, {K.ENTITEIT: "entiteit_weg"})):
        assert (await _loop(huis, "apparaat", invoer))["errors"] == fout
    res = await _loop(huis, "apparaat", {**basis, K.ENTITEIT: "input_boolean.los"}, {K.WAARDE_IN: "on", K.WAARDE_UIT: "on"})
    assert res["errors"] == {K.WAARDE_UIT: "zelfde_stand"}


async def test_change_a_coupling(huis):
    await huis.start(BOILER, aan=False)
    sid = huis.regel().id
    flows = huis.hass.config_entries.subentries
    res = await flows.async_init((huis.entry.entry_id, SUBENTRY), context={"source": "reconfigure", "subentry_id": sid})
    assert res["step_id"] == "boiler"
    for stap in ({K.NAAM: "Boiler", K.WANNEER: R.ALLEEN_GROEN, K.ENTITEIT: "input_boolean.boiler"},
                 {K.WAARDE_IN: "on", K.WAARDE_UIT: "off"}, {K.VERMOGEN: 2000}):
        res = await flows.async_configure(res["flow_id"], stap)
    await huis.hass.async_block_till_done()
    assert res["reason"] == "reconfigure_successful" and huis.regel().wanneer == R.ALLEEN_GROEN


async def test_coupling_needs_dynamic_prices(huis):
    await huis.start(dynamic_price=False)
    res = await huis.hass.config_entries.subentries.async_init((huis.entry.entry_id, SUBENTRY), context={"source": "user"})
    assert res["type"] == "abort" and res["reason"] == "geen_prijzen"


async def test_diagnostics_show_the_rules(huis):
    await huis.start(BOILER)
    d = await async_get_config_entry_diagnostics(huis.hass, huis.entry)
    assert json.loads(json.dumps(d, default=str))["slimme_regels"]["regels"][0]["titel"] == "Boiler"


async def test_control_and_result_of_a_device(huis):
    """De kaart weet wat we instellen en wat het oplevert, ook bij koppelingen van voor de resultaatsensor."""
    await huis.start({**BOILER, K.VERMOGEN_SENSOR: "sensor.boiler_vermogen"}, WATER, AUTO)
    boiler, water, auto = (sub.data for sub in huis.entry.subentries.values())
    ingesteld = {"id": "input_number.water", "naam": "Ingesteld", "trap": True}
    assert K.metingen(huis.hass, boiler) == [{"id": "sensor.boiler_vermogen", "uitgang": True}]
    assert K.metingen(huis.hass, {**boiler, K.RESULTAAT: None}) == [] == K.metingen(huis.hass, auto)
    assert K.metingen(huis.hass, water) == [ingesteld]
    assert K.metingen(huis.hass, {**water, K.RESULTAAT: "sensor.vat"}) == [ingesteld, {"id": "sensor.vat", "uitgang": True}]
    kamer = {**WARMTE, K.ENTITEIT: "climate.woonkamer"}
    assert [m["attr"] for m in K.metingen(huis.hass, kamer)] == ["temperature", "current_temperature"]
    assert [m["id"] for m in K.metingen(huis.hass, {**kamer, K.RESULTAAT: "sensor.kamer"})] == ["climate.woonkamer", "sensor.kamer"]
    # een thermostaat als resultaat: gemeten of ingesteld, ook bij iets anders dan die thermostaat zelf
    groep = {**water, K.RESULTAAT: "climate.groep", K.RESULTAAT_WAARDE: K.INGESTELD}
    assert [(m["id"], m.get("attr")) for m in K.metingen(huis.hass, groep)] == [("input_number.water", None), ("climate.groep", "temperature")]
    assert K.metingen(huis.hass, {**groep, K.RESULTAAT_WAARDE: K.GEMETEN})[1]["attr"] == "current_temperature"
    zelf = K.metingen(huis.hass, {**kamer, K.RESULTAAT: "climate.woonkamer", K.RESULTAAT_WAARDE: K.INGESTELD})
    assert [(m["attr"], bool(m.get("kaart"))) for m in zelf] == [("temperature", True), ("current_temperature", False)]


@pytest.mark.parametrize("expected_lingering_timers", [True])   # een wachttijd van Home Assistant zelf
async def test_a_thermostat_as_result_asks_which_temperature(huis):
    await huis.start()
    stappen = ({K.NAAM: "Warm water", K.ENTITEIT: "input_number.water"}, {K.DOEL_GROEN: 58, K.DOEL_GEWOON: 50, K.DOEL_ROOD: 42},
               {K.RESULTAAT: "climate.groep"})
    res = await _loop(huis, "warmte", *stappen)
    assert res["step_id"] == "resultaat_waarde"
    res = await huis.hass.config_entries.subentries.async_configure(res["flow_id"], {K.RESULTAAT_WAARDE: K.INGESTELD})
    assert dict(res["data"]) == {**WATER, K.RESULTAAT: "climate.groep", K.RESULTAAT_WAARDE: K.INGESTELD}


@pytest.mark.parametrize("expected_lingering_timers", [True])   # een wachttijd van Home Assistant zelf
async def test_only_an_obvious_result_is_suggested(huis):
    await huis.start(BOILER)
    anders = MockConfigEntry(domain="stekker")
    anders.add_to_hass(huis.hass)
    toestel = dr.async_get(huis.hass).async_get_or_create(config_entry_id=anders.entry_id, identifiers={("stekker", "1")}).id
    reg = er.async_get(huis.hass)

    def maak(domein, uid, klasse=None, plek=toestel):
        return reg.async_get_or_create(domein, "stekker", uid, config_entry=anders, device_id=plek, original_device_class=klasse).entity_id

    k = {**BOILER, K.ENTITEIT: maak("switch", "aan")}
    assert K.voorstel(huis.hass, k) is None
    energie = [maak("sensor", "kwh", "energy")]
    assert K.voorstel(huis.hass, k) == energie[0]
    maak("sensor", "kwh2", "energy")
    assert K.voorstel(huis.hass, k) is None             # twee tellers: dan kiest de beheerder
    vermogen = maak("sensor", "watt", "power")
    assert K.voorstel(huis.hass, k) == vermogen
    # warmtepomp met Luxtronik: de gemeten watertemperatuur staat op een ander onderdeel van dezelfde koppeling
    doel, gemeten = maak("number", "lux_1_dhw_target_temperature", plek=None), maak("sensor", "lux_1_dhw_temperature", plek=None)
    assert K.voorstel(huis.hass, {**WATER, K.ENTITEIT: doel}) == gemeten
    # het voorstel staat al ingevuld, en leeg gemaakt blijft leeg
    res = await _loop(huis, "boiler", {K.NAAM: "Pomp", K.WANNEER: R.BEHALVE_ROOD, K.ENTITEIT: "input_boolean.los"}, {
        K.WAARDE_IN: "on", K.WAARDE_UIT: "off"})
    veld = next(x for x in res["data_schema"].schema if x == K.RESULTAAT)
    assert not (veld.description or {}).get("suggested_value")
    huis.hass.states.async_set(k[K.ENTITEIT], "on")
    res = await _loop(huis, "boiler", {K.NAAM: "Pomp", K.WANNEER: R.BEHALVE_ROOD, K.ENTITEIT: k[K.ENTITEIT]}, {
        K.WAARDE_IN: "on", K.WAARDE_UIT: "off"})
    veld = next(x for x in res["data_schema"].schema if x == K.RESULTAAT)
    assert veld.description["suggested_value"] == vermogen
    res = await huis.hass.config_entries.subentries.async_configure(res["flow_id"], {})
    assert res["data"][K.RESULTAAT] is None and K.resultaat(huis.hass, res["data"]) is None


async def test_only_the_reason_is_kept_in_the_history(huis):
    """De rest van de attributen verandert vaak en hoort niet in de database van de klant."""
    await huis.start(BOILER)
    bewaard = set(huis.regelaar.toestand(huis.regel())) - RegelStatus._unrecorded_attributes
    assert bewaard == {"reden"}


async def test_option_off_shows_nothing(huis):
    """Standaard uit: een klant merkt niets van de slimme regels, ook de beheerder niet."""
    assert await async_setup_component(huis.hass, "lovelace", {})
    assert await async_setup_component(huis.hass, "frontend", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options=OPTIES)
    entry.add_to_hass(huis.hass)
    await setup(huis.hass, entry)
    huis.entry = entry
    assert huis.regelaar is None and entry.runtime_data.nazorg is None and "smart_rules" not in entry.options
    assert URL_REGELS not in huis.hass.data[DATA_PANELS] and huis.eid("sensor", "msh_rules") is None
    res = await huis.hass.config_entries.subentries.async_init((entry.entry_id, SUBENTRY), context={"source": "user"})
    assert res["reason"] == "staat_uit"
    assert huis.st(huis.eid("switch", "msh_switch_smart_rules")) == "off"
    await huis.dienst("switch", "turn_on", "msh_switch_smart_rules")
    await huis.hass.async_block_till_done()
    assert huis.hass.data[DATA_PANELS][URL_REGELS].require_admin


async def test_trial_version_keeps_working_after_the_update(huis):
    """Wie al gekoppeld had voordat de optie er was, houdt alles, met de optie aan."""
    await huis.start(BOILER)
    hass, entry = huis.hass, huis.entry
    hass.config_entries.async_update_entry(entry, options=OPTIES)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options["smart_rules"] is True and huis.regel().titel == "Boiler" and not huis.regel().meekijken


async def test_switching_the_option_off_puts_everything_back(huis):
    assert await async_setup_component(huis.hass, "lovelace", {})
    assert await async_setup_component(huis.hass, "frontend", {})
    await huis.start(BOILER)
    await huis.alsof("rood")
    await huis.tik()
    assert huis.st("input_boolean.boiler") == "off"
    await huis.dienst("switch", "turn_off", "msh_switch_smart_rules")
    await huis.hass.async_block_till_done()
    await huis.straks()
    assert huis.st("input_boolean.boiler") == "on"
    assert huis.regelaar is None and URL_REGELS not in huis.hass.data[DATA_PANELS] and len(huis.entry.subentries) == 1
    await huis.straks(5)
    assert huis.st("input_boolean.boiler") == "on"
    await huis.dienst("switch", "turn_on", "msh_switch_smart_rules")
    await huis.hass.async_block_till_done()
    assert huis.regel().titel == "Boiler" and not huis.regel().meekijken


# ---- warm water: in één keer afmaken als de warmtepomp zelf al begon ----

@pytest.fixture
def pomp(huis, monkeypatch):
    """Een Luxtronik met een eigen sensor die zegt wat hij doet, en een vaste dag: groen over 4 uur, rood over 10 uur."""
    from custom_components.mijnslimhuis.regelaar import Regelaar
    echt, dag = Regelaar.beeld, {"nu": 0.21, "straks": 0.30, "groen": 4, "rood": 10}

    def beeld(self, uren):
        b = echt(self, uren)
        t0, uur = dag.setdefault("t", b.nu), timedelta(hours=1)
        blok = lambda n: (R.Blokje(t0 + n * uur, t0 + (n + 2) * uur),)  # noqa: E731
        return replace(b, groen=blok(dag["groen"]), rood=blok(dag["rood"]), verwacht=(), prijzen=tuple(
            R.Prijs(t0 + i * uur, t0 + (i + 1) * uur, 0.20 if dag["groen"] <= i < dag["groen"] + 2 else dag["nu"] if i < 4 else dag["straks"], 0.1)
            for i in range(-1, 30)))

    monkeypatch.setattr(Regelaar, "beeld", beeld)
    entry = MockConfigEntry(domain="luxtronik2", title="Warmtepomp")
    entry.add_to_hass(huis.hass)
    reg = er.async_get(huis.hass)
    doel = reg.async_get_or_create("number", "luxtronik2", "number.lux_dhw_target_temperature", config_entry=entry).entity_id
    sensor = reg.async_get_or_create("sensor", "luxtronik2", "sensor.lux_status", config_entry=entry,
                                     capabilities={"options": ["heating", "hot_water", "no_request"]}).entity_id
    huis.hass.states.async_set(doel, "50", {"min": 30, "max": 65})

    async def zet(call):
        huis.hass.states.async_set(doel, str(call.data["value"]), {"min": 30, "max": 65})

    async def doet(wat, minuten=1):
        huis.hass.services.async_register("number", "set_value", zet)    # na het starten, anders is die van number zelf er
        huis.hass.states.async_set(sensor, wat)
        await huis.straks(minuten)
        return float(huis.st(doel)), huis.regel().besluit.reden

    huis.k, huis.dag, huis.doet, huis.doel = {**WATER, K.ENTITEIT: doel}, dag, doet, doel
    return huis


async def test_hot_water_finishes_in_one_go(pomp):
    await pomp.start(pomp.k)
    assert await pomp.doet("heating") == (50, "gewoon")
    assert await pomp.doet("hot_water") == (58, "afmaken")
    pomp.dag["nu"] = 0.24                               # begonnen is begonnen
    assert await pomp.doet("hot_water") == (58, "afmaken")
    assert await pomp.doet("defrost", 5) == (58, "afmaken")
    assert await pomp.doet("hot_water") == (58, "afmaken")
    assert await pomp.doet("no_request", 5) == (58, "afmaken")
    assert await pomp.doet("no_request", 12) == (50, "gewoon")
    assert await pomp.doet("no_request", 215) == (58, "groen")


@pytest.mark.parametrize("dag", [{"nu": 0.24}, {"groen": 13, "rood": 20}, {"rood": 0.6}, {"nu": 0.22, "straks": 0.18}])
async def test_hot_water_does_not_finish_when_it_costs_more(pomp, dag):
    pomp.dag.update(dag)                                # te duur, groen te ver weg, bijna rood, of hoog
    await pomp.start(pomp.k)
    assert await pomp.doet("hot_water") == (50, "gewoon")


async def test_red_or_a_person_stops_finishing(pomp):
    pomp.dag["rood"] = 1.5
    await pomp.start(pomp.k)
    assert await pomp.doet("hot_water") == (58, "afmaken")
    pomp.regelaar.met_de_hand(pomp.regel(), R.LAGER, dt_util.utcnow() + timedelta(minutes=10))
    await pomp.hass.async_block_till_done()
    assert float(pomp.st(pomp.doel)) == 42
    assert await pomp.doet("hot_water", 11) == (58, "afmaken")
    assert await pomp.doet("hot_water", 90) == (42, "rood")


async def test_high_price_stops_finishing(pomp):
    await pomp.start(pomp.k)
    assert await pomp.doet("hot_water") == (58, "afmaken")
    pomp.dag.update(nu=0.45)
    assert await pomp.doet("hot_water") == (50, "gewoon")


def test_high_is_the_same_as_on_the_price_page():
    t0 = dt_util.utcnow().replace(hour=11, minute=0, second=0, microsecond=0)
    def hoog(nu, rest):  # noqa: E306
        rij = tuple(R.Prijs(t0 + timedelta(minutes=i), t0 + timedelta(minutes=i + 1), w, 0) for i, w in enumerate((nu, *rest)))
        return R.is_hoog(R.Beeld(t0, dt_util.UTC, rij), rij[0])
    assert hoog(0.32, [0.28]) and not hoog(0.31, [0.29])           # 6,7% en 3,3% boven het gemiddelde
    assert not hoog(0.004, [-0.004]) and hoog(0.006, [-0.006])     # rond nul: 5% van minstens 10 ct


async def test_finishing_never_lasts_for_hours_and_only_watches_when_asked(pomp):
    pomp.dag.update(groen=11, rood=20)
    await pomp.start(pomp.k, aan=False)
    assert await pomp.doet("hot_water") == (50, "afmaken")
    pomp.dag["nu"] = 0.40
    for _ in range(18):
        waar = await pomp.doet("hot_water", 10)
    assert waar == (50, "gewoon")


# ---- verwarming met een afwijking (groep thermostaten) heet ook zo ----

AFWIJKING = {**WATER, K.NAAM: "Verwarming", K.DOEL_GROEN: 0.5, K.DOEL_GEWOON: 0, K.DOEL_ROOD: -1}


@pytest.mark.parametrize(("k", "naam"), [
    (AFWIJKING, "Verwarming afwijking"),
    ({**AFWIJKING, K.NAAM: "Vloer boven"}, "Vloer boven"),                                   # zelfgekozen naam blijft staan
    ({**AFWIJKING, K.DOEL_GROEN: 21, K.DOEL_GEWOON: 20, K.DOEL_ROOD: 19}, "Verwarming"),     # echte temperaturen
    ({**WARMTE, K.NAAM: "Verwarming"}, "Verwarming"),
])
async def test_heating_offset_is_named_as_such_everywhere(huis, k, naam):
    from custom_components.mijnslimhuis.dashboards import URL_KIOSK
    assert await async_setup_component(huis.hass, "lovelace", {})
    await huis.start(k, kiosk=True)
    assert huis.regel().titel == naam
    status = huis.eid("sensor", f"msh_regel_{huis.regel().id}_status")
    assert huis.hass.states.get(status).name.startswith(naam)
    apparaten = dr.async_entries_for_config_entry(dr.async_get(huis.hass), huis.entry.entry_id)
    assert [x.name for x in apparaten if (DOMAIN, f"regel_{huis.regel().id}") in x.identifiers] == [naam]
    for url in (URL_REGELS, "slimhuis-kiosk"):
        config = await huis.hass.data[LOVELACE_DATA].dashboards[url].async_load(False)
        assert f'"naam": "{naam}"' in json.dumps(config)


async def test_heating_offset_gets_its_name_when_coupled(huis):
    await huis.start()
    huis.hass.states.async_set("number.groepsoffset", "0", {"min": -5, "max": 5, "step": 0.5})
    flows = huis.hass.config_entries.subentries
    res = await _loop(huis, "warmte", {K.NAAM: "Verwarming", K.ENTITEIT: "number.groepsoffset"},
                      {K.DOEL_GROEN: 0.5, K.DOEL_GEWOON: 0, K.DOEL_ROOD: -1}, {})
    assert res["type"] == "create_entry" and res["title"] == "Verwarming afwijking"
    await huis.hass.async_block_till_done()
    sid = huis.regel().id
    huis.hass.states.async_set("number.temperatuur", "20", {"min": 5, "max": 30, "step": 0.5})
    res = await flows.async_init((huis.entry.entry_id, SUBENTRY), context={"source": "reconfigure", "subentry_id": sid})
    for stap in ({K.NAAM: "Verwarming", K.ENTITEIT: "number.temperatuur"}, {K.DOEL_GROEN: 21, K.DOEL_GEWOON: 20, K.DOEL_ROOD: 19}, {}):
        res = await flows.async_configure(res["flow_id"], stap)
    assert res["reason"] == "reconfigure_successful"
    await huis.hass.async_block_till_done()
    assert huis.regel().titel == "Verwarming"


# ---- verwarming en warm water op één warmtepomp: het water gaat voor, de verwarming haalt het in ----

@pytest.fixture
def samen(pomp):
    """Warm water en een groepsoffset op dezelfde warmtepomp; groen duurt van uur 4 tot 6."""
    pomp.hass.states.async_set("number.groep", "0", {"min": -5, "max": 5})
    pomp.warm = {**AFWIJKING, K.ENTITEIT: "number.groep"}
    pomp.verwarming = lambda: next(r for r in pomp.regelaar.regels.values() if r.k[K.ENTITEIT] == "number.groep")

    async def doet(wat, minuten=1):
        for _ in range(int(minuten)):
            await pomp.doet(wat)
        return pomp.verwarming().besluit.stand, pomp.verwarming().besluit.reden

    pomp.samen = doet
    pomp.dag["nu"] = 0.30                              # vooraf te duur om het water in één keer af te maken
    return pomp


async def _tot_groen(h):
    await h.start(h.k, h.warm)
    await h.doet("no_request", 240)
    assert (h.verwarming().besluit.stand, h.verwarming().besluit.reden) == (R.HOGER, "groen")


async def test_heating_makes_up_for_the_time_hot_water_took(samen):
    samen.dag["straks"] = 0.205
    await _tot_groen(samen)
    assert "warmtepomp als" in samen.regelaar.toestand(samen.verwarming())["koppeling"]
    assert await samen.samen("hot_water", 30) == (R.HOGER, "groen")
    assert "Het warme water gaat even voor." in samen.verwarming().besluit.tekst
    assert await samen.samen("heating", 85) == (R.HOGER, "groen")
    assert "warme water" not in samen.verwarming().besluit.tekst
    assert await samen.samen("heating", 10) == (R.HOGER, "inhalen")
    tot = samen.verwarming().besluit.tot
    begin, eind = samen.regelaar.toestand(samen.verwarming())["verloop"][:2]
    assert begin[2:] == [R.HOGER, "inhalen"] and begin[1] == tot.isoformat() and eind[2:] == [R.NORMAAL, "gewoon"]
    assert timedelta(minutes=118) < tot - samen.dag["t"] - timedelta(hours=4) - timedelta(minutes=30) < timedelta(minutes=122)
    assert await samen.samen("heating", 30) == (R.NORMAAL, "gewoon")
    assert samen.verwarming().inhalen is None


async def test_heating_stops_making_up_when_the_house_is_warm(samen):
    samen.dag["straks"] = 0.205
    await _tot_groen(samen)
    await samen.samen("hot_water", 60)
    assert await samen.samen("no_request", 65) == (R.NORMAAL, "gewoon")      # niets gevraagd: niets in te halen


@pytest.mark.parametrize("dag", [{"straks": 0.30}, {"straks": 0.205, "rood": 6}])
async def test_heating_does_not_make_up_when_expensive_or_red(samen, dag):
    samen.dag.update(dag)
    await _tot_groen(samen)
    await samen.samen("hot_water", 60)
    stand, reden = await samen.samen("heating", 62)
    assert reden == ("rood" if "rood" in dag else "gewoon") and stand != R.HOGER


async def test_no_hot_water_or_another_device_means_nothing_to_make_up(samen):
    samen.dag["straks"] = 0.205
    samen.warm[K.DEELT] = False                        # de beheerder zegt: een ander toestel
    await _tot_groen(samen)
    await samen.samen("hot_water", 30)
    assert "warme water" not in samen.verwarming().besluit.tekst and samen.verwarming().inhalen is None
    assert await samen.samen("heating", 92) == (R.NORMAAL, "gewoon")


async def test_coupling_heating_asks_about_the_shared_heat_pump(pomp):
    await pomp.start(pomp.k)
    pomp.hass.states.async_set("number.groep", "0", {"min": -5, "max": 5, "step": 0.5})
    res = await _loop(pomp, "warmte", {K.NAAM: "Verwarming", K.ENTITEIT: "number.groep"},
                      {K.DOEL_GROEN: 0.5, K.DOEL_GEWOON: 0, K.DOEL_ROOD: -1}, {K.DEELT: False})
    assert res["type"] == "create_entry" and res["data"][K.DEELT] is False


async def test_a_heating_offset_of_the_heat_pump_itself_is_not_hot_water(pomp):
    await pomp.start({**AFWIJKING, K.ENTITEIT: pomp.doel})
    assert K.bezig_sensor(pomp.hass, pomp.regel().nu) is None


async def test_an_offset_gets_a_plus_and_a_temperature_does_not(huis):
    huis.hass.states.async_set("number.groep", "0", {"min": -5, "max": 5})
    await huis.start(WATER, {**AFWIJKING, K.ENTITEIT: "number.groep"})
    await huis.alsof("groen")
    assert "Doel 58 °C." in huis.regel(0).besluit.tekst and "Doel +0,5 °C." in huis.regel(1).besluit.tekst
    await huis.alsof("rood")
    assert "Doel 42 °C." in huis.regel(0).besluit.tekst and "Doel −1 °C." in huis.regel(1).besluit.tekst
    assert "verschil" not in K.metingen(huis.hass, huis.regel(0).nu)[0] and K.metingen(huis.hass, huis.regel(1).nu)[0]["verschil"]
    assert R.graden(8, {R.HOGER: 21, R.NORMAAL: 20, R.LAGER: 8}) == "8 °C"      # op vorstvrij is geen verschil
