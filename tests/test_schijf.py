"""Schijfgezondheid uit het bestand van de app Mijn Slim Huis."""
import json
from datetime import timedelta
from unittest.mock import patch

import pytest

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.mijnslimhuis import system

from .conftest import setup

METING = {"status": "ok", "redenen": [], "model": "TEST SSD", "serienummer": "GEHEIM123", "firmware": "1",
          "apparaat": "/dev/sda", "resterend_procent": 98, "geschreven_tb": 3.86, "draaiuren": 5209,
          "temperatuur": 29, "reallocated": 0, "pending": None, "uncorrectable": 0}


def schrijf(pad, uren=49, **anders):
    nu = dt_util.utcnow()
    pad.write_text(json.dumps({**METING, "gemeten_op": nu.isoformat(),
                               "geldig_tot": (nu + timedelta(hours=uren)).isoformat(), **anders}))


@pytest.fixture
def bestand(tmp_path):
    pad = tmp_path / "schijf.json"
    with patch.object(system, "SCHIJF_BESTAND", pad):
        yield pad


def _staat(hass, sleutel):
    eid = er.async_get(hass).async_get_entity_id("sensor", "mijnslimhuis", f"msh_{sleutel}")
    return hass.states.get(eid) if eid else None


async def test_zonder_app_geen_sensoren_en_later_wel(hass, entry, admin, bestand):
    await setup(hass, entry)
    assert _staat(hass, "disk_health") is None
    schrijf(bestand)
    coordinator = entry.runtime_data.coordinator
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    s = _staat(hass, "disk_health")
    assert s.state == "ok" and s.attributes["draaiuren"] == 5209
    assert "GEHEIM123" not in str(s.attributes)
    assert _staat(hass, "disk_life_left").state == "98"
    assert _staat(hass, "disk_written").state == "3.86"
    # app weg: niet blijven hangen op ok
    bestand.unlink()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _staat(hass, "disk_health").state == "unavailable"


def test_verouderd_kapot_en_onbekende_status(bestand):
    nu = dt_util.utcnow()
    assert system.schijf(nu) is None
    schrijf(bestand, uren=-1)
    assert system.schijf(nu)["status"] == "verouderd"
    schrijf(bestand, status="iets nieuws")
    assert system.schijf(nu)["status"] == "onbekend"
    schrijf(bestand, geldig_tot=None)
    assert system.schijf(nu)["status"] == "verouderd"
    for kapot in ("", "{", "[]"):
        bestand.write_text(kapot)
        assert system.schijf(nu)["status"] == "onbekend"
