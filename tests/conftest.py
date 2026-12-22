"""Gedeelde testopzet: een echte Home Assistant met deze integratie beschikbaar."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mijnslimhuis.const import DOMAIN

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def add_nordpool():
    """Geen echte Nord Pool-aanvraag in de andere tests; test_nordpool.py overschrijft dit."""
    with patch("custom_components.mijnslimhuis.nordpool._async_add", AsyncMock()):
        yield


@pytest.fixture
async def admin(hass):
    """Het beheer-account uit de golden machine: naam 'admin', beheerder."""
    return await hass.auth.async_create_user("admin", group_ids=["system-admin"])


@pytest.fixture
def entry(hass) -> MockConfigEntry:
    e = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={})
    e.add_to_hass(hass)
    return e


async def setup(hass, entry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
