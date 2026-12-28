"""Systeemstatus via de Supervisor (vervangt msh_systeem.py + command_line-sensor)."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import CONF_TUNNEL_EXTERNAL_CHECK, DOMAIN, SYSTEM_SCAN_INTERVAL
from .system import local_stats, schijf

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=10)


class SystemCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Systeemstatus. De Supervisor wordt aangesproken via de client van Home Assistant
    (aiohasupervisor, via de socket), niet meer met SUPERVISOR_TOKEN over het netwerk:
    dat laatste stopt in Home Assistant 2027.6.0."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=SYSTEM_SCAN_INTERVAL, config_entry=entry
        )
        self._session = async_get_clientsession(hass)

    def _client(self) -> Any | None:
        """De Supervisor-client van Home Assistant, of None zonder Supervisor (bv. Container)."""
        if "hassio" not in self.hass.config.components:
            return None
        from homeassistant.components.hassio import get_supervisor_client  # noqa: PLC0415

        return get_supervisor_client(self.hass)

    async def _async_update_data(self) -> dict[str, Any]:
        data: dict[str, Any] = await self.hass.async_add_executor_job(
            local_stats, self.hass.config.config_dir
        )
        data["schijf"] = await self.hass.async_add_executor_job(schijf, dt_util.utcnow())
        data |= {
            "cloudflared": None,
            "tunnel": None,
            "tunnel_host": None,
            "last_backup": None,
            "last_backup_name": None,
            "backup_count": None,
            "restart_required": None,
        }
        client = self._client()
        if client is None:  # geen Supervisor
            return data
        data |= await self._cloudflare(client)
        data |= await self._backups(client)
        data["restart_required"] = await self._restart_required(client)
        return data

    async def _cloudflare(self, client: Any) -> dict[str, Any]:
        res: dict[str, Any] = {"cloudflared": "onbekend", "tunnel": "onbekend", "tunnel_host": None}
        try:
            addons = await client.addons.list()
        except Exception:  # noqa: BLE001
            return res
        addon = next((a for a in addons if str(a.slug).endswith("cloudflared")), None)
        if addon is None:
            res["cloudflared"] = "niet geïnstalleerd"
            return res
        try:
            info = await client.addons.addon_info(addon.slug)
        except Exception:  # noqa: BLE001
            return res
        res["cloudflared"] = str(getattr(info.state, "value", info.state))
        if res["cloudflared"] != "started":
            res["tunnel"] = "uit"
            return res

        hosts = [h.get("hostname", "") for h in ((info.options or {}).get("additional_hosts") or [])]
        app = next((h for h in hosts if h.startswith("app-")), None)
        if app:
            res["tunnel_host"] = app
        if not (self.config_entry.options.get(CONF_TUNNEL_EXTERNAL_CHECK) and app):
            # Standaard: de add-on draait. De verbinding zelf lezen we niet meer uit het log,
            # want dat kan alleen nog met het oude Supervisor-token.
            res["tunnel_detail"] = "add-on draait (verbinding niet gecontroleerd)"
            return res

        # Optioneel: de app-hostname van buiten opvragen
        try:
            async with self._session.get(
                f"https://{app}/manifest.json",
                headers={"User-Agent": "MijnSlimHuis-status/1.0"},
                timeout=_TIMEOUT,
            ) as r:
                res["tunnel"] = "verbonden" if r.status == 200 else "niet bereikbaar"
                res["tunnel_detail"] = f"HTTP {r.status}" + (f", doorgestuurd naar {r.url.host}" if r.history else "")
        except Exception as err:  # noqa: BLE001
            res["tunnel"] = "niet bereikbaar"
            res["tunnel_detail"] = f"{type(err).__name__}: {err}"[:200]
        return res

    async def _backups(self, client: Any) -> dict[str, Any]:
        res: dict[str, Any] = {"last_backup": None, "last_backup_name": None, "backup_count": None}
        try:
            backups = await client.backups.list()
        except Exception:  # noqa: BLE001
            return res
        res["backup_count"] = len(backups)
        if backups:
            newest = max(backups, key=lambda b: b.date)
            res["last_backup"] = dt_util.as_utc(newest.date)
            res["last_backup_name"] = newest.name
        return res

    async def _restart_required(self, client: Any) -> bool | None:
        try:
            info = await client.resolution.info()
        except Exception:  # noqa: BLE001
            return None
        kind = lambda x: str(getattr(x, "value", x))  # noqa: E731
        return any(kind(i.type) == "reboot_required" for i in info.issues) or any(
            kind(s.type) == "execute_reboot" for s in info.suggestions
        )
