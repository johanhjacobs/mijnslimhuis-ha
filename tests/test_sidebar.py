"""Standaardvolgorde van de zijbalk."""
from homeassistant.components.frontend.storage import async_user_store

from .conftest import setup


async def test_sets_default_sidebar_once_and_respects_existing_choices(hass, entry, admin):
    family = await hass.auth.async_create_user("familie", group_ids=["system-users"])
    chosen = await hass.auth.async_create_user("eigen", group_ids=["system-users"])
    (await async_user_store(hass, chosen.id)).data["sidebar"] = {"panelOrder": ["map"], "hiddenPanels": []}

    await setup(hass, entry)

    adm = (await async_user_store(hass, admin.id)).data["sidebar"]
    assert adm["panelOrder"] == ["slimhuis-start", "energy", "slimhuis-systeem"]
    assert adm["hiddenPanels"] == ["media-browser", "todo"]
    fam = (await async_user_store(hass, family.id)).data["sidebar"]
    assert fam["panelOrder"] == ["slimhuis-start", "energy", "slimhuis-systeem"]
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
