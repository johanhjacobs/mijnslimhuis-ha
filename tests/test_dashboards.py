"""Dashboards Start en Systeem."""
import json
from pathlib import Path

from homeassistant.components.frontend import DATA_PANELS
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.const import EVENT_PANELS_UPDATED
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import json_bytes
from homeassistant.setup import async_setup_component

from custom_components.mijnslimhuis.dashboards import URL_PRIJZEN, URL_START, URL_SYSTEEM, build_start, build_systeem
from custom_components.mijnslimhuis.p1 import Phases

from .conftest import setup


def async_panel_exists(hass, url):
    return url in hass.data.get(DATA_PANELS, {})


def _all(cards, key):
    return [c for c in cards if c.get("type") == key]


async def test_dashboards_are_registered_served_and_removed(hass, entry, admin):
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    boards = hass.data[LOVELACE_DATA].dashboards
    assert URL_START in boards and URL_SYSTEEM in boards
    start = await boards[URL_START].async_load(False)
    assert start["views"][0]["cards"][0]["type"] == "custom:msh-start-card"
    systeem = await boards[URL_SYSTEEM].async_load(True)
    names = json.dumps(systeem)
    assert "switch.mijn_slim_huis_beheer_op_afstand_toestaan" in names or "switch." in names
    info = await boards[URL_SYSTEEM].async_get_info()
    assert info["mode"] == "yaml"
    assert json.loads(json_bytes(await boards[URL_START].async_json(False)))["title"] == "Start"

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert URL_START not in boards and URL_SYSTEEM not in boards
    assert not async_panel_exists(hass, URL_START) and not async_panel_exists(hass, URL_SYSTEEM)


async def test_panels_stay_while_reloading(hass, entry, admin):
    """Dynamische prijzen aanvinken herlaadt de integratie; Systeem mag dan geen moment verdwijnen,
    anders stuurt Home Assistant de gebruiker naar het standaarddashboard."""
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    boards, seen = hass.data[LOVELACE_DATA].dashboards, []
    hass.bus.async_listen(EVENT_PANELS_UPDATED, callback(
        lambda _e: seen.append(async_panel_exists(hass, URL_START) and async_panel_exists(hass, URL_SYSTEEM))))
    old = boards[URL_SYSTEEM]
    for on in (True, False):
        hass.config_entries.async_update_entry(entry, options={**entry.options, "dynamic_price": on})
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert async_panel_exists(hass, URL_PRIJZEN) is on and (URL_PRIJZEN in boards) is on
        assert boards[URL_SYSTEEM] is not old
        card = (await boards[URL_SYSTEEM].async_load(False))["views"][0]["cards"][0]
        assert bool(card["start_chart"]) is on and bool(card["supplier"]) is on and card["contracten"] is False
    assert seen and all(seen)


async def test_panels_go_when_disabled(hass, entry, admin):
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert not async_panel_exists(hass, URL_START) and not async_panel_exists(hass, URL_SYSTEEM)


def test_start_is_one_card_with_the_entities_it_finds():
    ids = {"msh_net_power": "sensor.net", "msh_solar_energy": "sensor.z", "msh_net_import": "sensor.i",
           "msh_net_export": "sensor.e", "msh_dynamic_price": "sensor.in", "msh_block_goedkoop_3h": "sensor.g3"}
    view = build_start(lambda d, u: ids.get(u), "verkoop")["views"][0]
    assert view["type"] == "panel" and len(view["cards"]) == 1
    card = view["cards"][0]
    assert card["type"] == "custom:msh-start-card" and card["chart"] == "verkoop"
    assert card["net"] == "sensor.net" and card["house"] is None and card["buy"] == "sensor.in"
    assert (card["solar_energy"], card["net_import"], card["net_export"]) == ("sensor.z", "sensor.i", "sensor.e")
    assert card["cheap3"] == "sensor.g3" and card["prices_url"] == "/slimhuis-stroomprijzen"
    json.dumps(build_start(lambda d, u: None))          # zonder entiteiten: kaart laat alles weg


def test_systeem_is_one_card_that_knows_the_admin():
    ids = {"msh_switch_remote_access": "switch.a", "msh_switch_show_admin_fields": "switch.b",
           "msh_switch_dynamic_price": "switch.dyn", "msh_number_solar_threshold": "number.zon",
           "msh_button_shutdown": "button.uit", "msh_select_price_start_chart": "select.g"}
    view = build_systeem(lambda d, u: ids.get(u), "abc123")["views"][0]
    card = view["cards"][0]
    assert view["type"] == "panel" and card["type"] == "custom:msh-systeem-card"
    assert card["admin_id"] == "abc123" and card["show_admin"] == "switch.b" and card["remote_access"] == "switch.a"
    assert (card["dynamic_price"], card["solar_threshold"], card["shutdown"], card["start_chart"]) == (
        "switch.dyn", "number.zon", "button.uit", "select.g")
    assert card["logo"] == "/mijnslimhuis_static/logo.svg" and card["logo_dark"].endswith("logo-donker.svg") and card["help_mail"].startswith("mailto:")
    json.dumps(build_systeem(lambda d, u: None, None))


async def test_systeem_shows_the_running_version(hass, entry, admin):
    assert await async_setup_component(hass, "lovelace", {}) and await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    await hass.async_block_till_done()
    cfg = await hass.data[LOVELACE_DATA].dashboards[URL_SYSTEEM].async_load(False)
    manifest = Path(__file__).parents[1] / "custom_components/mijnslimhuis/manifest.json"
    assert cfg["views"][0]["cards"][0]["versie"] == json.loads(manifest.read_text())["version"]


def test_phases_on_start_and_the_admin_option_on_systeem():
    r = lambda d, u: "switch.fases" if u == "msh_switch_show_phases" else None  # noqa: E731
    phases = Phases(({"name": "L1", "plus": "sensor.l1", "minus": None},), True)
    start = build_start(r, phases=phases)["views"][0]["cards"][0]
    assert start["show_phases"] == "switch.fases" and start["phases"] == [{"name": "L1", "plus": "sensor.l1", "minus": None}]
    systeem = build_systeem(r, "abc", phases)["views"][0]["cards"][0]
    assert (systeem["show_phases"], systeem["phases_found"], systeem["phases_disabled"]) == ("switch.fases", 1, True)
    json.dumps([start, systeem])


def test_battery_in_24h_option_only_with_a_battery():
    has = {"msh_switch_show_battery_24h": "switch.bat24", "msh_battery_power": "sensor.bat"}
    card = lambda ids: build_systeem(lambda d, u: ids.get(u), None)["views"][0]["cards"][0]  # noqa: E731
    assert build_start(lambda d, u: has.get(u))["views"][0]["cards"][0]["show_battery_24h"] == "switch.bat24"
    assert card(has)["show_battery_24h"] == "switch.bat24"
    assert card({"msh_switch_show_battery_24h": "switch.bat24"})["show_battery_24h"] is None


async def test_battery_in_24h_is_off_by_default(hass, entry, admin):
    await setup(hass, entry)
    eid = er.async_get(hass).async_get_entity_id("switch", "mijnslimhuis", "msh_switch_show_battery_24h")
    assert hass.states.get(eid).state == "off"


async def test_phases_switch_is_off_by_default(hass, entry, admin):
    await setup(hass, entry)
    eid = er.async_get(hass).async_get_entity_id("switch", "mijnslimhuis", "msh_switch_show_phases")
    assert hass.states.get(eid).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
    assert hass.states.get(eid).state == "on"


async def test_phase_fuse_default_and_saved(hass, entry, admin):
    await setup(hass, entry)
    eid = er.async_get(hass).async_get_entity_id("select", "mijnslimhuis", "msh_select_phase_fuse")
    assert hass.states.get(eid).state == "25"
    await hass.services.async_call("select", "select_option", {"entity_id": eid, "option": "35"}, blocking=True)
    assert hass.states.get(eid).state == "35" and entry.options["phase_fuse"] == "35"


async def test_open_pages_can_ask_the_version(hass, entry, hass_ws_client, hass_read_only_access_token):
    """Na een update ververst een open pagina zichzelf; ook bij familie. De versie is die uit het pad van de kaarten."""
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "mijnslimhuis/versie"})
    res = await client.receive_json()
    assert res["success"], res
    versie = res["result"]["versie"]
    urls = hass.data["mijnslimhuis_card_urls"]
    assert f"/mijnslimhuis_static_{versie}/msh-ververs.js" in urls
