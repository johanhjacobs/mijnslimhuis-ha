"""Gebruiker kiosk: maken en instellen vanaf Systeem, alleen thuis inloggen, niets bedienen."""
import re
from pathlib import Path

import pytest
from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.auth.providers.homeassistant import InvalidAuth
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.mijnslimhuis import kiosk
from custom_components.mijnslimhuis.dashboards import URL_KIOSK, URL_KIOSK_BEHEER
from custom_components.mijnslimhuis.kiosk import DEFAULTS, USER_DATA_KEY
from custom_components.mijnslimhuis.kiosk_wekken import WEKKER

from .conftest import setup


@pytest.fixture
async def call(hass, entry, admin, local_auth, hass_ws_client):
    hass.config_entries.async_update_entry(entry, options={"kiosk": True})
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    async def _call(what, **data):
        await client.send_json_auto_id({"type": f"mijnslimhuis/kiosk/{what}", **data})
        return await client.receive_json()

    return _call


async def _user(hass, res):
    return await hass.auth.async_get_user(res["result"]["user"]["id"])


async def test_create_is_local_and_read_only(hass, call, local_auth):
    assert (await call("get"))["result"]["user"] is None
    res = await call("create", password="1234")
    assert res["success"]
    user = await _user(hass, res)
    assert user.local_only and not user.is_admin
    assert [g.id for g in user.groups] == [GROUP_ID_READ_ONLY]
    await local_auth.async_validate_login("kiosk", "1234")
    data = (await async_user_store(hass, user.id)).data
    assert data[USER_DATA_KEY]["enabled"] is True
    assert data["core"]["default_panel"] == "slimhuis-kiosk"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "slimhuis-systeem" in data["sidebar"]["hiddenPanels"]

    again = await call("create", password="5678")
    assert again["error"]["code"] == "exists"
    await local_auth.async_validate_login("kiosk", "1234")      # het oude wachtwoord blijft

    # kijken mag, bedienen niet (ook niet de knoppen van Systeem)
    knop = er.async_get(hass).async_get_entity_id("button", "mijnslimhuis", "msh_button_shutdown")
    knop = knop or er.async_get(hass).async_get_entity_id("switch", "mijnslimhuis", "msh_switch_festive")
    domain = knop.split(".")[0]
    with pytest.raises(Unauthorized):
        await hass.services.async_call(domain, "press" if domain == "button" else "turn_on",
                                       {"entity_id": knop}, blocking=True, context=Context(user_id=user.id))


async def test_set_options_reaches_open_screen(hass, call):
    user = await _user(hass, await call("create", password="1234"))
    store = await async_user_store(hass, user.id)
    seen = []
    store.async_subscribe(USER_DATA_KEY, lambda: seen.append(dict(store.data[USER_DATA_KEY])))
    res = await call("set", screens=["prijzen", "kiosk"], size=200)
    assert res["result"]["options"] == {**DEFAULTS, "screens": ["prijzen", "kiosk"], "size": 200}
    assert seen[-1]["size"] == 200
    assert store.data["core"]["default_panel"] == "slimhuis-stroomprijzen"      # het eerste scherm
    assert (await call("set", enabled=False))["result"]["options"]["size"] == 200


@pytest.mark.parametrize("fout", [{"size": 1000}, {"screens": []}, {"tiles": ["prijs", "prijs"]}, {"hours": 5},
                                  {"note_for": 0}, {"calm": 7}, {"sensors": ["geen id"]}, {"text": "x" * 61}])
async def test_wrong_options_are_refused(hass, call, fout):
    user = await _user(hass, await call("create", password="1234"))
    assert not (await call("set", **fout))["success"]
    assert (await async_user_store(hass, user.id)).data[USER_DATA_KEY] == DEFAULTS


async def test_options_of_an_older_version_are_completed(hass, entry, call):
    """Beta 4 kende alleen dashboard, view en dark: wat er nog is blijft, de rest krijgt de standaard."""
    store = await async_user_store(hass, (await _user(hass, await call("create", password="1234"))).id)
    store.data[USER_DATA_KEY] = {"enabled": True, "dashboard": "start", "view": "wijzers", "theme": "donker", "dark": "altijd"}
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert store.data[USER_DATA_KEY] == {**DEFAULTS, "view": "wijzers", "theme": "donker"}


async def test_kiosk_dashboards(hass, entry, admin):
    """Het scherm zelf staat bij niemand in de zijbalk, de beheerpagina alleen bij beheerders."""
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    hass.config_entries.async_update_entry(entry, options={"kiosk": True})
    await setup(hass, entry)
    scherm, beheer = (hass.data[DATA_PANELS][u] for u in (URL_KIOSK, URL_KIOSK_BEHEER))
    assert scherm.sidebar_title is None and not scherm.require_admin
    assert beheer.sidebar_title == "Kiosk" and beheer.require_admin
    boards = hass.data[LOVELACE_DATA].dashboards
    kaart = (await boards[URL_KIOSK].async_load(False))["views"][0]["cards"][0]
    assert kaart["type"] == "custom:msh-kiosk-card" and kaart["options"] == DEFAULTS
    voorbeeld = (await boards[URL_KIOSK_BEHEER].async_load(False))["views"][0]["cards"][0]
    assert voorbeeld["type"] == "custom:msh-kiosk-beheer-card" and voorbeeld["kiosk"] == kaart


async def test_new_password_closes_outside_access_again(hass, call, local_auth):
    user = await _user(hass, await call("create", password="1234"))
    await hass.auth.async_update_user(user, local_only=False, group_ids=["system-users"])
    assert (await call("get"))["result"]["user"]["local_only"] is False
    assert (await call("password", password="abcd"))["result"]["user"]["local_only"] is True
    assert [g.id for g in user.groups] == [GROUP_ID_READ_ONLY]
    await local_auth.async_validate_login("kiosk", "abcd")
    with pytest.raises(InvalidAuth):
        await local_auth.async_validate_login("kiosk", "1234")


async def test_never_touches_an_admin_called_kiosk(hass, call):
    assert (await call("password", password="1234"))["error"]["code"] == "not_found"
    user = await _user(hass, await call("create", password="1234"))
    await hass.auth.async_update_user(user, group_ids=["system-admin"])
    assert not (await call("password", password="abcd"))["success"]
    assert not (await call("set", enabled=False))["success"]
    assert user.is_admin


async def test_needs_admin(hass, entry, hass_ws_client, hass_read_only_access_token):
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for what, data in (("get", {}), ("create", {"password": "1234"}), ("password", {"password": "1234"}), ("set", {})):
        await client.send_json_auto_id({"type": f"mijnslimhuis/kiosk/{what}", **data})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_option_off_shows_nothing(hass, entry, admin):
    """Standaard uit: na het bijwerken ziet niemand iets van de kiosk, ook de beheerder niet."""
    assert await async_setup_component(hass, "lovelace", {})
    assert await async_setup_component(hass, "frontend", {})
    await setup(hass, entry)

    def panelen():
        return {URL_KIOSK, URL_KIOSK_BEHEER} & set(hass.data[DATA_PANELS])

    knop = er.async_get(hass).async_get_entity_id("switch", "mijnslimhuis", "msh_switch_kiosk")
    assert not panelen() and WEKKER not in hass.data and "kiosk" not in entry.options and hass.states.get(knop).state == "off"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("mijnslimhuis", "kiosk_bericht", {"titel": "Hoi"}, blocking=True)
    for stand in ("on", "off"):
        await hass.services.async_call("switch", f"turn_{stand}", {"entity_id": knop}, blocking=True)
        await hass.async_block_till_done()
        assert bool(panelen()) is (WEKKER in hass.data) is (stand == "on")


async def test_existing_kiosk_stays_on_after_the_update(hass, entry, call):
    """Wie al een kiosk had voordat de optie er was, houdt hem. Uitzetten blijft daarna uit."""
    await call("create", password="1234")
    hass.config_entries.async_update_entry(entry, options={})
    for opties in ({"kiosk": True}, {"kiosk": False}):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.options == opties and (WEKKER in hass.data) is opties["kiosk"]
        hass.config_entries.async_update_entry(entry, options={"kiosk": False})


def test_sounds_match():
    """Elk geluid dat de pagina kent mag je ook kiezen, en andersom."""
    js = (Path(kiosk.__file__).parent / "frontend/msh-geluid.js").read_text()
    names = set(re.findall(r"(\w+): \"", re.search(r"GELUIDEN = \{(.*?)\}", js, re.S)[1]))
    assert names == set(kiosk.OPTIONS["chime"][1].container)
