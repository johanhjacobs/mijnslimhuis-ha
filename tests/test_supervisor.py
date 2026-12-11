"""Systeemstatus via de Supervisor-client van Home Assistant (geen SUPERVISOR_TOKEN meer)."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from custom_components.mijnslimhuis.coordinator import SystemCoordinator


def fake_client(*, state="started", hosts=("app-test.mijnslimhuis.nl",), reboot=False, fail=False):
    async def boom(*a, **k):
        raise RuntimeError("supervisor weg")

    async def addons():
        return [NS(slug="9074a9a4_cloudflared"), NS(slug="core_ssh")]

    async def info(slug):
        assert slug == "9074a9a4_cloudflared"
        return NS(state=NS(value=state), options={"additional_hosts": [{"hostname": h} for h in hosts]})

    async def backups():
        return [NS(date=datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc), name="oud"),
                NS(date=datetime(2026, 12, 9, 3, 57, tzinfo=timezone.utc), name="Automatic backup")]

    async def resolution():
        issues = [NS(type=NS(value="reboot_required"))] if reboot else [NS(type="free_space")]
        return NS(issues=issues, suggestions=[])

    if fail:
        return NS(addons=NS(list=boom, addon_info=boom), backups=NS(list=boom), resolution=NS(info=boom))
    return NS(addons=NS(list=addons, addon_info=info), backups=NS(list=backups), resolution=NS(info=resolution))


async def _data(hass, entry, client):
    coord = SystemCoordinator(hass, entry)
    with patch.object(coord, "_client", return_value=client):
        return await coord._async_update_data()


async def test_status_comes_from_the_supervisor_client(hass, entry):
    d = await _data(hass, entry, fake_client())
    assert d["cloudflared"] == "started" and d["tunnel_host"] == "app-test.mijnslimhuis.nl"
    assert d["tunnel"] == "onbekend" and "niet gecontroleerd" in d["tunnel_detail"]
    assert d["backup_count"] == 2 and d["last_backup_name"] == "Automatic backup"
    assert d["last_backup"] == datetime(2026, 12, 9, 3, 57, tzinfo=timezone.utc)
    assert d["restart_required"] is False


async def test_restart_required_and_stopped_addon(hass, entry):
    d = await _data(hass, entry, fake_client(state="stopped", reboot=True))
    assert d["tunnel"] == "uit" and d["restart_required"] is True


async def test_supervisor_errors_never_crash_the_coordinator(hass, entry):
    d = await _data(hass, entry, fake_client(fail=True))
    assert d["cloudflared"] == "onbekend" and d["backup_count"] is None and d["restart_required"] is None


async def test_without_supervisor_everything_stays_empty(hass, entry):
    coord = SystemCoordinator(hass, entry)
    assert coord._client() is None          # hassio niet geladen
    d = await coord._async_update_data()
    assert d["cloudflared"] is None and d["restart_required"] is None


def test_integration_never_uses_the_supervisor_token_again():
    root = Path(__file__).parent.parent / "custom_components" / "mijnslimhuis"
    for f in root.rglob("*.py"):
        text = f.read_text()
        assert "SUPERVISOR_TOKEN" not in text.replace("SUPERVISOR_TOKEN over het netwerk", ""), f
        assert "http://supervisor" not in text, f
