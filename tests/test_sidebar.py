"""Standaardvolgorde van de zijbalk."""
from homeassistant.components.frontend.storage import async_user_store

from .conftest import setup


async def test_sets_default_sidebar_once_and_respects_existing_choices(hass, entry, admin):
    family = await hass.auth.async_create_user("familie", group_ids=["system-users"])
    chosen = await hass.auth.async_create_user("eigen", group_ids=["system-users"])
    (await async_user_store(hass, chosen.id)).data["sidebar"] = {"panelOrder": ["map"], "hiddenPanels": []}

    await setup(hass, entry)

    adm = (await async_user_store(hass, admin.id)).data["sidebar"]
    assert adm["panelOrder"] == ["slimhuis-start", "energy", "slimhuis-stroomprijzen", "slimhuis-kosten", "slimhuis-systeem"]
    assert adm["hiddenPanels"] == ["media-browser", "todo"]
    fam = (await async_user_store(hass, family.id)).data["sidebar"]
    assert fam["panelOrder"] == ["slimhuis-start", "energy", "slimhuis-stroomprijzen", "slimhuis-kosten", "slimhuis-systeem"]
    assert set(fam["hiddenPanels"]) == {"media-browser", "todo", "logbook", "history"}
    assert (await async_user_store(hass, chosen.id)).data["sidebar"]["panelOrder"] == ["map"]

    # de gebruiker past het zelf aan: bij een volgende start blijft dat zo
    (await async_user_store(hass, admin.id)).data["sidebar"] = {"panelOrder": ["map"], "hiddenPanels": []}
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await async_user_store(hass, admin.id)).data["sidebar"]["panelOrder"] == ["map"]


async def test_user_added_later_gets_the_default_sidebar(hass, entry, admin):
    await setup(hass, entry)
    late = await hass.auth.async_create_user("later", group_ids=["system-users"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (await async_user_store(hass, late.id)).data["sidebar"]["panelOrder"][0] == "slimhuis-start"


async def test_admin_can_read_and_set_sidebar_of_family(hass, entry, admin, hass_ws_client):
    family = await hass.auth.async_create_user("familie", group_ids=["system-users"])
    await setup(hass, entry)
    fam_store = await async_user_store(hass, family.id)
    fam_store.data["sidebar"]["extra"] = 1
    seen = []
    fam_store.async_subscribe("sidebar", lambda: seen.append(True))

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "mijnslimhuis/sidebar/get"})
    res = await client.receive_json()
    assert res["success"]
    users = {u["name"]: u for u in res["result"]["users"]}
    assert users["familie"]["sidebar"]["panelOrder"][0] == "slimhuis-start"
    assert users["familie"]["is_admin"] is False
    assert users["familie"]["default_panel"] is None

    await client.send_json_auto_id({
        "type": "mijnslimhuis/sidebar/set", "user_id": family.id,
        "panel_order": ["energy", "slimhuis-start"], "hidden_panels": ["map"],
    })
    res = await client.receive_json()
    assert res["success"]
    data = fam_store.data["sidebar"]
    assert data["panelOrder"] == ["energy", "slimhuis-start"]
    assert data["hiddenPanels"] == ["map"]
    assert data["extra"] == 1          # andere sleutels blijven staan
    assert seen                        # open schermen van familie werken meteen bij

    await client.send_json_auto_id({
        "type": "mijnslimhuis/sidebar/set", "user_id": "bestaat-niet",
        "panel_order": [], "hidden_panels": [],
    })
    assert not (await client.receive_json())["success"]


async def test_sidebar_commands_need_admin(hass, entry, hass_ws_client, hass_read_only_access_token):
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "mijnslimhuis/sidebar/get"})
    res = await client.receive_json()
    assert not res["success"] and res["error"]["code"] == "unauthorized"


async def test_admin_keeps_systeem(hass, entry, admin, hass_ws_client):
    (await async_user_store(hass, admin.id)).data["sidebar"] = {
        "panelOrder": ["slimhuis-start"], "hiddenPanels": ["slimhuis-systeem", "map"]}
    await setup(hass, entry)
    assert (await async_user_store(hass, admin.id)).data["sidebar"]["hiddenPanels"] == ["map"]

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "mijnslimhuis/sidebar/set", "user_id": admin.id,
                                    "panel_order": [], "hidden_panels": ["slimhuis-systeem", "todo"]})
    assert (await client.receive_json())["success"]
    assert (await async_user_store(hass, admin.id)).data["sidebar"]["hiddenPanels"] == ["todo"]


async def test_costs_go_before_systeem_unless_the_user_chose(hass, entry, admin):
    """Wie de zijbalk al had: Kosten was er nog niet en kwam daardoor onder Systeem."""
    orders = {"familie": ["slimhuis-start", "energy", "slimhuis-stroomprijzen", "slimhuis-systeem"], "oud": ["slimhuis-start", "energy", "slimhuis-systeem", "map"],
              "eigen": ["slimhuis-start", "slimhuis-stroomprijzen", "slimhuis-systeem", "slimhuis-kosten"], "anders": ["map"]}
    users = {n: await hass.auth.async_create_user(n, group_ids=["system-users"]) for n in orders}
    for n, order in orders.items():
        (await async_user_store(hass, users[n].id)).data["sidebar"] = {"panelOrder": order, "hiddenPanels": ["todo"]}
    await setup(hass, entry)
    na = {n: (await async_user_store(hass, u.id)).data["sidebar"] for n, u in users.items()}
    assert na["familie"] == {"panelOrder": ["slimhuis-start", "energy", "slimhuis-stroomprijzen", "slimhuis-kosten", "slimhuis-systeem"], "hiddenPanels": ["todo"]}
    assert na["oud"]["panelOrder"] == ["slimhuis-start", "energy", "slimhuis-stroomprijzen", "slimhuis-kosten", "slimhuis-systeem", "map"]
    assert na["eigen"]["panelOrder"] == orders["eigen"] and na["anders"]["panelOrder"] == ["map"]
