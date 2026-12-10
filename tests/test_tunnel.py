"""Tunnelstatus: standaard uit het add-on-log, optioneel van buitenaf."""
from unittest.mock import patch

from custom_components.mijnslimhuis.coordinator import SystemCoordinator
from custom_components.mijnslimhuis.system import tunnel_status_from_log


def test_log_parser():
    assert tunnel_status_from_log("INF Registered tunnel connection connIndex=0") == "verbonden"
    assert tunnel_status_from_log("INF Registered tunnel connection\nERR Connection terminated error=x") == "niet bereikbaar"
    assert tunnel_status_from_log("ERR Connection terminated\nINF Registered tunnel connection") == "verbonden"
    assert tunnel_status_from_log("niets bijzonders") is None


async def _run(hass, entry, options, log):
    hass.config_entries.async_update_entry(entry, options=options)
    coord = SystemCoordinator(hass, entry)

    async def fake_sup(path, *, raw=False):
        if path == "/addons":
            return {"addons": [{"slug": "9074a9a4_cloudflared"}]}
        if path.endswith("/info"):
            return {"state": "started", "options": {"additional_hosts": [{"hostname": "app-test.mijnslimhuis.nl"}]}}
        if path.endswith("/logs"):
            return log
        raise AssertionError(path)

    with patch.object(coord, "_sup", fake_sup):
        return await coord._cloudflare()


async def test_default_uses_log_and_makes_no_external_request(hass, entry):
    with patch("aiohttp.ClientSession.get", side_effect=AssertionError("geen extern verzoek verwacht")):
        res = await _run(hass, entry, {}, "INF Registered tunnel connection connIndex=0")
    assert res["tunnel"] == "verbonden"
    assert res["tunnel_detail"] == "add-on-log"
    assert res["tunnel_host"] == "app-test.mijnslimhuis.nl"


async def test_log_without_markers_stays_unknown(hass, entry):
    res = await _run(hass, entry, {}, "alles rustig")
    assert res["tunnel"] == "onbekend"
