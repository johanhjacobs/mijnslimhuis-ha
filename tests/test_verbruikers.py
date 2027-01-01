"""Grootverbruikers: sjabloon invullen, en uit, bezig of klaar volgen."""
from datetime import timedelta

from homeassistant.config_entries import SOURCE_USER, ConfigSubentryData
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis import verbruikers as V
from custom_components.mijnslimhuis.const import CONF_SMART_RULES, DOMAIN
from custom_components.mijnslimhuis.dashboards import URL_START

from .conftest import setup

W = {"device_class": "power", "unit_of_measurement": "W"}


def apparaat(soort, **data):
    return ConfigSubentryData(subentry_type=V.SUBENTRY, title=soort.capitalize(), unique_id=None,
                              data={V.SOORT: soort, V.VANAF: V.SJABLONEN[soort].vanaf, **data})


async def start(hass, *subs):
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={}, subentries_data=list(subs))
    e.add_to_hass(hass)
    await setup(hass, e)
    return e


def sensor(hass, entry, i=0):
    from homeassistant.helpers import entity_registry as er
    sid = list(entry.subentries)[i]
    return hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, V.uid(sid)))


async def zet(hass, w, eid="sensor.stekker", **attr):
    hass.states.async_set(eid, str(w), {**W, **attr})
    await hass.async_block_till_done()


async def verder(hass, freezer, **d):
    freezer.tick(timedelta(**d))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_vaatwasser_bezig_droogt_en_is_klaar(hass, freezer):
    hass.states.async_set("sensor.stekker", "1", W)
    e = await start(hass, apparaat("vaatwasser", vermogen="sensor.stekker"))
    assert sensor(hass, e).state == "uit"
    await zet(hass, 1900)
    begin = sensor(hass, e)
    assert begin.state == "bezig"
    await verder(hass, freezer, minutes=40)
    await zet(hass, 3)                                       # drogen, bijna geen verbruik
    stil = dt_util.utcnow()
    await verder(hass, freezer, minutes=5)
    assert sensor(hass, e).state == "bezig"
    await zet(hass, 60)
    await verder(hass, freezer, minutes=20)
    await zet(hass, 2)
    stil = dt_util.utcnow()
    await verder(hass, freezer, minutes=11)
    assert sensor(hass, e).state == "klaar"
    assert sensor(hass, e).attributes["sinds"] == stil       # toen hij stil viel, niet elf minuten later
    await verder(hass, freezer, hours=1)
    assert sensor(hass, e).state == "uit"


async def test_even_aan_is_niet_klaar(hass, freezer):
    hass.states.async_set("sensor.stekker", "1", W)
    e = await start(hass, apparaat("wasmachine", vermogen="sensor.stekker"))
    await zet(hass, 200)
    await verder(hass, freezer, minutes=1)
    await zet(hass, 1)
    await verder(hass, freezer, minutes=6)
    assert sensor(hass, e).state == "uit"


async def test_vermogen_verandert_geen_nieuwe_stand(hass):
    """Een meter geeft elke seconde een waarde; onze sensor mag de database daar niet mee vullen."""
    hass.states.async_set("sensor.stekker", "0.9", W)
    e = await start(hass, apparaat("oven", vermogen="sensor.stekker"))
    await zet(hass, 1.2, unit_of_measurement="kW")
    een = sensor(hass, e)
    assert een.state == "bezig"
    await zet(hass, 1.3, unit_of_measurement="kW")
    assert sensor(hass, e) is een


async def test_status_zonder_vermogen_en_weg(hass):
    hass.states.async_set("sensor.wp", "heating")
    e = await start(hass, apparaat("warmtepomp", status="sensor.wp"))
    assert sensor(hass, e).state == "bezig"
    hass.states.async_set("sensor.wp", "no_request")
    await hass.async_block_till_done()
    assert sensor(hass, e).state == "uit"
    hass.states.async_set("sensor.wp", "unavailable")
    await hass.async_block_till_done()
    assert sensor(hass, e).state == "unavailable"


async def test_thermostaat_kijkt_naar_wat_hij_doet(hass):
    hass.states.async_set("climate.kamer", "heat", {"hvac_action": "idle"})
    e = await start(hass, apparaat("verwarming", status="climate.kamer"))
    assert sensor(hass, e).state == "uit"
    hass.states.async_set("climate.kamer", "heat", {"hvac_action": "heating"})
    await hass.async_block_till_done()
    assert sensor(hass, e).state == "bezig"


async def test_status_heeft_voorrang_op_vermogen(hass, freezer):
    """Johan 28-12: de vaatwasser droogt lang zonder verbruik en is pas klaar als hij dat zelf zegt."""
    hass.states.async_set("sensor.stekker", "1", W)
    hass.states.async_set("sensor.vw", "ready")
    e = await start(hass, apparaat("vaatwasser", vermogen="sensor.stekker", status="sensor.vw"))
    hass.states.async_set("sensor.vw", "run")
    await zet(hass, 1900)
    await verder(hass, freezer, minutes=60)
    await zet(hass, 2)
    await verder(hass, freezer, minutes=45)
    assert sensor(hass, e).state == "bezig"
    hass.states.async_set("sensor.vw", "finished")
    await zet(hass, 40)                                      # de pomp loopt nog even na
    assert sensor(hass, e).state == "klaar" and sensor(hass, e).attributes["sinds"] == dt_util.utcnow()
    hass.states.async_set("sensor.vw", "unavailable")        # hij zet zichzelf uit: blijft klaar
    await zet(hass, 0)
    assert sensor(hass, e).state == "klaar"


@pytest.mark.parametrize("eerst_open", [False, True])
async def test_klaar_tot_de_deur_opengaat_of_een_uur(hass, freezer, eerst_open):
    """Johan 1-1: hij stond uren op Klaar. De status blijft bij Home Connect gewoon op klaar staan."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    hc = MockConfigEntry(domain="home_connect")
    hc.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=hc.entry_id, identifiers={("home_connect", "vw")})
    for naam, sleutel in (("status", "operation_state"), ("deur", "door")):
        er.async_get(hass).async_get_or_create("sensor", "home_connect", naam, suggested_object_id=f"vw_{naam}", device_id=dev.id,
                                               translation_key=sleutel, config_entry=hc)
    hass.states.async_set("sensor.vw_deur", "closed")
    hass.states.async_set("sensor.vw_status", "run")
    e = await start(hass, apparaat("vaatwasser", status="sensor.vw_status"))
    await verder(hass, freezer, minutes=60)
    if eerst_open:                                           # hij zet zelf de deur op een kier om te drogen
        hass.states.async_set("sensor.vw_deur", "open")
        await verder(hass, freezer, minutes=5)
    hass.states.async_set("sensor.vw_status", "finished")
    await verder(hass, freezer, minutes=20)
    assert sensor(hass, e).state == "klaar"
    if not eerst_open:
        hass.states.async_set("sensor.vw_deur", "open")
        await hass.async_block_till_done()
        assert sensor(hass, e).state == "uit"
    await verder(hass, freezer, minutes=41)
    assert sensor(hass, e).state == "uit"                    # en dat blijft zo, ook al zegt de status nog steeds klaar


@pytest.mark.parametrize(("bron", "stand", "attr"), [
    ("sensor.x", "unavailable", {}), ("sensor.x", "een_onbekend_woord", {}), ("switch.x", "on", {}), ("climate.x", "heat", {})])
async def test_status_die_niets_zegt_laat_het_vermogen_beslissen(hass, bron, stand, attr):
    hass.states.async_set("sensor.stekker", "1", W)
    hass.states.async_set(bron, stand, attr)
    e = await start(hass, apparaat("anders", vermogen="sensor.stekker", status=bron))
    assert sensor(hass, e).state == "uit"
    await zet(hass, 500)
    assert sensor(hass, e).state == "bezig"


@pytest.mark.parametrize(("waarde", "eenheid"), [("90", "min"), ("5400", "s"), ("1:30", None), ("1.5", "h"), (None, None)])
async def test_klaar_om(hass, freezer, waarde, eenheid):
    freezer.move_to("2026-12-28T12:00:00+00:00")
    hass.states.async_set("sensor.stekker", "900", W)
    hass.states.async_set("sensor.rest", waarde or "2026-12-28T13:30:00+00:00", {"unit_of_measurement": eenheid} if eenheid else {})
    e = await start(hass, apparaat("droger", vermogen="sensor.stekker", klaar_om="sensor.rest"))
    assert sensor(hass, e).attributes["klaar_om"].isoformat() == "2026-12-28T13:30:00+00:00"


async def test_sjabloon_invullen_en_op_het_dashboard(hass):
    e = await start(hass)
    r = await hass.config_entries.subentries.async_init((e.entry_id, V.SUBENTRY), context={"source": SOURCE_USER})
    assert r["type"] is FlowResultType.MENU and set(r["menu_options"]) == set(V.SJABLONEN)
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"next_step_id": "oven"})
    assert r["step_id"] == "sensoren" and r["description_placeholders"] == {"soort": "Oven"}
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"naam": "Oven", "vanaf": 50})
    assert r["errors"] == {"base": "sensor_leeg"}
    hass.states.async_set("sensor.oven", "2000", W)
    hass.states.async_set("sensor.graden", "165", {"device_class": "temperature"})
    r = await hass.config_entries.subentries.async_configure(
        r["flow_id"], {"naam": "Oven", "vanaf": 50, "vermogen": "sensor.oven", "temperatuur": "sensor.graden"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()                       # de integratie herlaadt zelf
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    if (lovelace := hass.data.get(LOVELACE_DATA)) and URL_START in lovelace.dashboards:
        card = (await lovelace.dashboards[URL_START].async_load(False))["views"][0]["cards"][0]
        assert card["verbruikers"][0]["vermogen"] == "sensor.oven" and card["verbruikers"][0]["status"]
    assert sensor(hass, e).state == "bezig"
    assert not e.options.get(CONF_SMART_RULES)               # een grootverbruiker zet slimme regels niet aan


@pytest.mark.parametrize("expected_lingering_timers", [True])   # een wachttijd van Home Assistant zelf
async def test_wijzigen(hass):
    hass.states.async_set("sensor.stekker", "1", W)
    e = await start(hass, apparaat("anders", vermogen="sensor.stekker", icoon="mdi:pool"))
    r = await e.start_subentry_reconfigure_flow(hass, next(iter(e.subentries)))
    assert r["step_id"] == "sensoren"
    r = await hass.config_entries.subentries.async_configure(r["flow_id"], {"naam": "Zwembad", "vanaf": 20, "vermogen": "sensor.stekker"})
    assert r["reason"] == "reconfigure_successful"
    sub = next(iter(e.subentries.values()))
    assert sub.title == "Zwembad" and V.ICOON not in sub.data


def test_warmtepomp_en_warm_water_zijn_een_apparaat():
    """Johan 28-12: de boiler hoort meestal bij de warmtepomp."""
    from types import SimpleNamespace
    sub = SimpleNamespace(subentry_id="1", title="Warmtepomp", data={
        "soort": "warmtepomp", "vermogen": "sensor.w", "status": "sensor.s", "temperatuur": "sensor.t", "watertemperatuur": "water_heater.b"})
    k = V.kaart(sub, "sensor.x")
    assert [m["id"] for m in k["metingen"]] == ["sensor.w", "sensor.t", "water_heater.b", "water_heater.b"]
    assert k["metingen"][2]["attr"] == "current_temperature" and k["watertemperatuur"] == "water_heater.b" and k["bron"] == "sensor.s"


@pytest.mark.parametrize(("water", "doel", "verwacht"), [
    ("sensor.boiler", "number.doel", {"id": "number.doel"}),
    ("water_heater.boiler", None, {"id": "water_heater.boiler", "attr": "temperature"}),
    ("sensor.boiler", "climate.boiler", {"id": "climate.boiler", "attr": "temperature"}),
    ("sensor.boiler", None, None)])
def test_warm_water_met_doel_in_een_eigen_grafiek(water, doel, verwacht):
    """Johan 1-1: een grafiek met de doeltemperatuur en de werkelijke temperatuur van de boiler."""
    from types import SimpleNamespace
    data = {"soort": "warmtepomp", "vermogen": "sensor.w", "temperatuur": "sensor.t", "watertemperatuur": water, **({"waterdoel": doel} if doel else {})}
    w, t, *warm = V.kaart(SimpleNamespace(subentry_id="1", title="Warmtepomp", data=data), "sensor.x")["metingen"]
    assert "vak" not in w and t["vak"] == "Temperatuur" and all(m["vak"] == "Temperatuur warm water" for m in warm)
    assert warm[0]["id"] == water and [m["id"] for m in warm[1:]] == ([verwacht["id"]] if verwacht else [])
    if verwacht:
        assert warm[1]["doel"] and warm[1].get("attr") == verwacht.get("attr")


@pytest.mark.parametrize(("soort", "data", "ids"), [
    ("oven", {"temperatuur": "sensor.t", "doel": "number.d"}, ["sensor.t", "number.d"]),
    ("boiler", {"temperatuur": "sensor.t"}, ["sensor.t"]),
    ("boiler", {"temperatuur": "sensor.t", "doel": "input_number.d"}, ["sensor.t", "input_number.d"]),
    ("verwarming", {"temperatuur": "climate.k"}, ["climate.k", "climate.k"])])
def test_ingesteld_en_huidig_in_een_grafiek(soort, data, ids):
    """Johan 1-1: ingestelde en huidige temperatuur samen."""
    from types import SimpleNamespace
    m = V.kaart(SimpleNamespace(subentry_id="1", title="X", data={"soort": soort, **data}), "sensor.x")["metingen"]
    assert [x["id"] for x in m] == ids and {x["vak"] for x in m} == {"Temperatuur"}
    assert [x["naam"] for x in m] == ["Huidig", "Ingesteld"][:len(ids)]
    assert [x.get("attr") for x in m] == (["current_temperature", "temperature"] if ids[0].startswith("climate") else [None] * len(ids))
    assert all(v in V.SJABLONEN[soort].velden for v in data)


@pytest.mark.parametrize(("namen", "verwacht"), [
    (["stekker_energy"], "stekker_energy"),
    (["stekker_energy", "stekker_energy_returned", "stekker_energy_yesterday", "stekker_energy_today"], "stekker_energy"),
    (["stekker_1_energy", "stekker_2_energy"], "stekker_2_energy"),
    (["stekker_energy_a", "stekker_energy_b"], None),
    ([], None)])
async def test_kwh_teller_bij_dezelfde_stekker(hass, namen, verwacht):
    """Johan 1-1: er is altijd wel een kWh-entiteit."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    sh = MockConfigEntry(domain="shelly")
    sh.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=sh.entry_id, identifiers={("shelly", "x")})
    w = "stekker_2_power" if "stekker_2_energy" in namen else "stekker_power"
    for n in [w, *namen]:
        er.async_get(hass).async_get_or_create(
            "sensor", "shelly", n, suggested_object_id=n, device_id=dev.id, config_entry=sh, original_device_class="power" if n == w else "energy",
            capabilities={"state_class": "measurement" if n == w else "total_increasing"})
    k = {"soort": "droger", "vermogen": f"sensor.{w}"}
    assert V.teller(hass, k) == (f"sensor.{verwacht}" if verwacht else None)
    assert V.teller(hass, {**k, "teller": "sensor.zelf"}) == "sensor.zelf"
    assert V.teller(hass, {**k, "soort": "oven"}) is None
