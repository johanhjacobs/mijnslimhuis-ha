"""Nord Pool komt er altijd bij, ook zonder dynamische prijzen."""
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from pynordpool import NordPoolConnectionError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.nordpool import RETRY

from .conftest import setup

API = "homeassistant.components.nordpool.config_flow.NordPoolClient.async_get_delivery_period"

# nieuwere Home Assistant-versies willen hier niets terug, oudere True
KLAAR = None if hasattr(config_entries, "_async_process_entry_method_result") else True


@pytest.fixture
def add_nordpool():
    """Overschrijft de rem uit conftest: hier loopt de echte configuratiestap van Nord Pool."""


@pytest.fixture(autouse=True)
def np_setup():
    with patch("homeassistant.components.nordpool.async_setup_entry", return_value=KLAAR):
        yield


def _issue(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, "nordpool_missing")


async def test_added_without_dynamic_prices(hass, admin, entry):
    with patch(API, AsyncMock()):
        await setup(hass, entry)
    [np] = hass.config_entries.async_entries("nordpool")
    assert np.data == {"areas": ["NL"], "currency": "EUR"} and np.state is ConfigEntryState.LOADED
    assert _issue(hass) is None


async def test_offline_keeps_working_and_retries(hass, admin, entry, freezer):
    with patch(API, AsyncMock(side_effect=NordPoolConnectionError)):
        await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED and _issue(hass) is not None
    assert hass.config_entries.async_entries("nordpool") == []
    assert hass.config_entries.flow.async_progress_by_handler("nordpool") == []   # geen open venster achtergelaten

    with patch(API, AsyncMock()):
        freezer.tick(RETRY)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(hass.config_entries.async_entries("nordpool")) == 1 and _issue(hass) is None


async def test_comes_back_after_removal(hass, admin, entry, freezer):
    with patch(API, AsyncMock()):
        await setup(hass, entry)
        await hass.config_entries.async_remove(hass.config_entries.async_entries("nordpool")[0].entry_id)
        freezer.tick(RETRY)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(hass.config_entries.async_entries("nordpool")) == 1


@pytest.mark.parametrize("disabled", [None, ConfigEntryDisabler.USER])
async def test_existing_is_left_alone(hass, admin, entry, disabled):
    np = MockConfigEntry(domain="nordpool", data={"areas": ["BE"], "currency": "EUR"}, disabled_by=disabled)
    np.add_to_hass(hass)
    with patch(API, AsyncMock()) as api:
        await setup(hass, entry)
    api.assert_not_called()
    assert hass.config_entries.async_entries("nordpool") == [np]
    assert np.data["areas"] == ["BE"] and np.disabled_by is disabled
    assert (_issue(hass) is not None) is (disabled is not None)
