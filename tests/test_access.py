"""Beheer op afstand: de gebruiker 'admin' echt op local_only zetten, zonder token."""
from datetime import timedelta

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import setup


def eid(hass, domain, uid):
    return er.async_get(hass).async_get_entity_id(domain, "mijnslimhuis", uid)


async def press(hass, uid):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", uid)}, blocking=True)


async def toggle(hass, on):
    await hass.services.async_call(
        "switch", "turn_on" if on else "turn_off", {"entity_id": eid(hass, "switch", "msh_switch_remote_access")}, blocking=True
    )


async def test_default_is_allowed_and_never_locks_out(hass, entry, admin):
    admin.local_only = True            # zo stond hij misschien nog van vroeger
    await setup(hass, entry)
    assert admin.local_only is False   # nieuwe/verloren stand: toegang AAN
    assert hass.states.get(eid(hass, "switch", "msh_switch_remote_access")).state == "on"


async def test_switch_blocks_and_allows(hass, entry, admin):
    await setup(hass, entry)
    await toggle(hass, False)
    assert admin.local_only is True
    assert hass.states.get(eid(hass, "switch", "msh_switch_remote_access")).state == "off"
    await toggle(hass, True)
    assert admin.local_only is False


async def test_temporary_access_opens_then_expires(hass, entry, admin):
    await setup(hass, entry)
    await toggle(hass, False)
    assert admin.local_only is True

    await press(hass, "msh_button_temp_access_start")
    assert admin.local_only is False
    # de vaste schakelaar blijft uit: tijdelijk staat apart
    assert hass.states.get(eid(hass, "switch", "msh_switch_remote_access")).state == "off"
    until = hass.states.get(eid(hass, "sensor", "msh_temp_access_until"))
    assert until.state != "unknown"

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=23))
    await hass.async_block_till_done()
    assert admin.local_only is False   # nog niet verlopen

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=25))
    await hass.async_block_till_done()
    assert admin.local_only is True    # verlopen: weer alleen lokaal
    assert hass.states.get(eid(hass, "sensor", "msh_temp_access_until")).state == "unknown"


async def test_stop_temporary_access_now(hass, entry, admin):
    await setup(hass, entry)
    await toggle(hass, False)
    await press(hass, "msh_button_temp_access_start")
    await press(hass, "msh_button_temp_access_stop")
    assert admin.local_only is True


async def test_state_survives_restart(hass, entry, admin):
    await setup(hass, entry)
    await toggle(hass, False)
    assert await hass.config_entries.async_unload(entry.entry_id)
    admin.local_only = False           # iets anders zette hem tussendoor weer aan
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert admin.local_only is True    # opgeslagen stand wordt hersteld


async def test_temporary_access_that_expired_during_restart_is_closed(hass, entry, admin, hass_storage):
    hass_storage["mijnslimhuis.access"] = {
        "version": 1, "minor_version": 1, "key": "mijnslimhuis.access",
        "data": {"mode": "temporary", "until": (dt_util.utcnow() - timedelta(hours=1)).isoformat()},
    }
    await setup(hass, entry)
    assert admin.local_only is True


async def test_missing_admin_user_makes_switch_fail_and_raises_repair(hass, entry):
    # geen gebruiker 'admin' aangemaakt
    await setup(hass, entry)
    assert ir.async_get(hass).async_get_issue("mijnslimhuis", "admin_user_missing") is not None
    assert hass.states.get(eid(hass, "switch", "msh_switch_remote_access")).state == "unavailable"
    with pytest.raises(ServiceValidationError):
        await press(hass, "msh_button_temp_access_start")


async def test_username_from_credentials_is_found(hass, entry):
    """Het account heet niet 'admin' als weergavenaam, maar wel zo als inlognaam."""
    from homeassistant.auth.models import Credentials

    user = await hass.auth.async_create_user("Johan", group_ids=["system-admin"])
    cred = Credentials(auth_provider_type="homeassistant", auth_provider_id=None, data={"username": "Admin"}, is_new=True)
    await hass.auth.async_link_user(user, cred)
    await setup(hass, entry)
    await toggle(hass, False)
    assert user.local_only is True


async def test_removing_the_integration_unlocks_the_admin(hass, entry, admin):
    await setup(hass, entry)
    await toggle(hass, False)
    assert admin.local_only is True
    assert await hass.config_entries.async_remove(entry.entry_id) is not None
    await hass.async_block_till_done()
    assert admin.local_only is False
