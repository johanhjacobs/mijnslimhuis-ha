"""Updates uitvoeren: knop, 's nachts, doorgaan na herstart, vangnet tegen een herstartlus."""
import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from .conftest import setup

CORE = "update.home_assistant_core_update"
ADDON = "update.some_addon_update"
MARKET = "update.marketplace_thing_update"


def _on(hass, eid, latest="2026.12.2", installed="2026.11.3"):
    hass.states.async_set(eid, "on", {"installed_version": installed, "latest_version": latest,
                                      "friendly_name": eid, "in_progress": False})


def _off(hass, eid):
    hass.states.async_set(eid, "off", {"installed_version": "2", "latest_version": "2", "friendly_name": eid})


@pytest.fixture
async def ready(hass, entry, admin):
    await setup(hass, entry)
    installs = async_mock_service(hass, "update", "install")
    restarts = async_mock_service(hass, "homeassistant", "restart")
    return entry.runtime_data.updater, installs, restarts


async def test_now_installs_addons_first_then_core_with_backup(hass, ready):
    up, installs, restarts = ready
    _on(hass, CORE)
    _on(hass, ADDON, "2", "1")
    await up.async_run("nu")
    assert [c.data["entity_id"] for c in installs] == [ADDON, CORE]
    assert installs[1].data["backup"] is True and "backup" not in installs[0].data
    assert up.busy is True          # Core herstart: de ronde gaat daarna verder
    assert not restarts


async def test_continue_after_restart_finishes_and_clears_busy(hass, ready):
    up, installs, restarts = ready
    _on(hass, CORE)
    await up.async_run("nu")
    assert up.busy and up.rounds == 1
    _off(hass, CORE)                      # Core is bijgewerkt
    await up.async_run("verder", delay=0)
    assert up.busy is False and up.rounds == 2
    assert len(installs) == 1             # niets meer te installeren


async def test_marketplace_update_restarts_home_assistant_once(hass, entry, admin):
    reg = er.async_get(hass)
    reg.async_get_or_create("update", "marketplace", "m1", suggested_object_id="marketplace_thing_update")
    await setup(hass, entry)
    installs = async_mock_service(hass, "update", "install")
    restarts = async_mock_service(hass, "homeassistant", "restart")
    _on(hass, MARKET, "2", "1")
    await entry.runtime_data.updater.async_run("nu")
    assert [c.data["entity_id"] for c in installs] == [MARKET]
    assert len(restarts) == 1
    assert entry.runtime_data.updater.busy is False


async def test_stops_after_five_rounds_to_prevent_restart_loop(hass, ready):
    up, installs, restarts = ready
    _on(hass, CORE)                        # blijft "on": de update lukt nooit
    await up.async_run("nu")
    for _ in range(4):
        await up.async_run("verder", delay=0)
    assert up.rounds == 5 and len(installs) == 5
    await up.async_run("verder", delay=0)  # zesde ronde: stoppen
    assert up.busy is False and len(installs) == 5


async def test_failed_update_does_not_stop_the_rest(hass, ready):
    up, _installs, _ = ready
    calls = []

    async def boom(call):
        calls.append(call.data["entity_id"])
        if call.data["entity_id"] == ADDON:
            raise RuntimeError("kapot")

    hass.services.async_register("update", "install", boom)
    _on(hass, ADDON, "2", "1")
    _on(hass, CORE)
    await up.async_run("nu")
    assert calls == [ADDON, CORE]


async def test_night_run_only_when_auto_is_on(hass, ready):
    up, installs, _ = ready
    _on(hass, ADDON, "2", "1")
    await up._night_update(None)
    assert not installs
    await up.async_set_auto(True)
    await up._night_update(None)
    assert [c.data["entity_id"] for c in installs] == [ADDON]


async def test_night_restart_only_when_needed_auto_and_idle(hass, ready):
    up, _, _ = ready
    reboots = async_mock_service(hass, "hassio", "host_reboot")
    up._restart_required = lambda: True
    await up._night_restart(None)
    assert not reboots                       # automatisch staat uit
    await up.async_set_auto(True)
    up.busy = True
    await up._night_restart(None)
    assert not reboots                       # er wordt bijgewerkt
    up.busy = False
    await up._night_restart(None)
    assert len(reboots) == 1


async def test_button_refuses_while_busy_and_switch_persists(hass, ready, entry):
    up, installs, _ = ready
    up.busy = True
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button", "press", {"entity_id": er.async_get(hass).async_get_entity_id("button", "mijnslimhuis", "msh_button_updates_now")},
            blocking=True)
    up.busy = False
    await up.async_set_auto(True)
    stored = await up._store.async_load()
    assert stored["auto"] is True
