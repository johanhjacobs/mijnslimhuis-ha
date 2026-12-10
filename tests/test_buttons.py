"""Backup, herstarten en uitzetten."""
import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from .conftest import setup


def eid(hass, uid):
    return er.async_get(hass).async_get_entity_id("button", "mijnslimhuis", uid)


async def press(hass, uid):
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, uid)}, blocking=True)


async def test_reboot_and_shutdown_call_supervisor(hass, entry, admin):
    reboot = async_mock_service(hass, "hassio", "host_reboot")
    shutdown = async_mock_service(hass, "hassio", "host_shutdown")
    await setup(hass, entry)
    await press(hass, "msh_button_reboot")
    await press(hass, "msh_button_shutdown")
    assert len(reboot) == 1 and len(shutdown) == 1


async def test_reboot_and_shutdown_blocked_while_updating(hass, entry, admin):
    reboot = async_mock_service(hass, "hassio", "host_reboot")
    shutdown = async_mock_service(hass, "hassio", "host_shutdown")
    await setup(hass, entry)
    hass.states.async_set("update.home_assistant_core_update", "on",
                          {"installed_version": "1", "latest_version": "2", "in_progress": True})
    for uid in ("msh_button_reboot", "msh_button_shutdown"):
        with pytest.raises(ServiceValidationError):
            await press(hass, uid)
    assert not reboot and not shutdown


async def test_backup_button_runs_service_and_notifies(hass, entry, admin):
    calls = async_mock_service(hass, "backup", "create_automatic")
    await setup(hass, entry)
    await press(hass, "msh_button_backup")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 1
    notes = hass.data["persistent_notification"]
    assert "msh_backup" in notes
    # zonder echte Supervisor komt er geen nieuwe backup in de lijst: dat is een eerlijke melding
    assert "niet gelukt" in notes["msh_backup"]["message"]
