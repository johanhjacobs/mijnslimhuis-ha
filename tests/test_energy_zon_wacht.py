"""Reparatiemelding 'zonnesensor bestaat niet meer': niet als de omvormer in het donker uit is, wel als hij echt weg is."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.energy_link import ISSUE_SOLAR_DEAD, async_repair_energy_dashboard

URL = "http://symo.local/data"
ZON = "sensor.symo_energie_vandaag"


@pytest.fixture
def kijk(hass):
    """Kijkt Energie na en geeft terug of de melding er staat."""
    hass.config.components.add("energy")
    manager = SimpleNamespace(data={"energy_sources": [{"type": "solar", "stat_energy_from": ZON}]}, async_update=AsyncMock())

    async def _kijk() -> bool:
        with patch("homeassistant.components.energy.data.async_get_manager", AsyncMock(return_value=manager)):
            await async_repair_energy_dashboard(hass)
        return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_SOLAR_DEAD) is not None

    return _kijk


def bewaard(hass, platform, entry=None):
    """Zoals na een herstart: in het register, met alleen een bewaarde toestand."""
    er.async_get(hass).async_get_or_create("sensor", platform, "symo_dag", suggested_object_id="symo_energie_vandaag", config_entry=entry)
    hass.states.async_set(ZON, "unavailable", {"restored": True})


def rest(naam, uid, url=URL):
    return {"platform": "rest", "resource": url, "name": naam, "unique_id": uid, "value_template": "{{ value_json.dag }}"}


async def test_inverter_off_at_restart_gives_no_issue_and_comes_back(hass, aioclient_mock, kijk):
    bewaard(hass, "rest")
    assert await kijk()                                                      # nog geen rest ingesteld: echt weg
    aioclient_mock.get(URL, exc=ClientError)
    assert await async_setup_component(hass, "sensor", {"sensor": [rest("Symo", "symo_dag")]})
    await hass.async_block_till_done()
    assert hass.states.get(ZON).attributes.get("restored")
    assert not await kijk()                                                  # en de melding is vanzelf weg

    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, json={"dag": 5})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=4))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ZON).state == "5"                                 # de zon is op
    assert not await kijk()


async def test_removed_package_next_to_a_working_rest_sensor_still_gives_the_issue(hass, aioclient_mock, kijk):
    bewaard(hass, "rest")
    aioclient_mock.get("http://ander.local", json={"dag": 1})
    assert await async_setup_component(hass, "sensor", {"sensor": [rest("Ander", "ander", "http://ander.local")]})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.ander").state == "1"
    assert async_get_platforms(hass, "rest")
    assert await kijk()


@pytest.mark.parametrize(("stand", "melding"), [
    (ConfigEntryState.SETUP_RETRY, False), (ConfigEntryState.SETUP_ERROR, False), (ConfigEntryState.LOADED, True),
])
async def test_integration_that_waits_is_not_gone(hass, kijk, stand, melding):
    entry = MockConfigEntry(domain="fronius", state=stand)
    entry.add_to_hass(hass)
    bewaard(hass, "fronius", entry)
    assert await kijk() is melding
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)                      # anders wil de test hem afsluiten


async def test_sensor_that_is_nowhere_gives_the_issue(hass, kijk):
    assert await kijk()
