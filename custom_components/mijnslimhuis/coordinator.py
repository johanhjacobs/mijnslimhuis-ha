"""Systeemstatus via de Supervisor (vervangt msh_systeem.py + command_line-sensor)."""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SUPERVISOR_URL, SYSTEM_SCAN_INTERVAL
from .system import local_stats

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=10)


class SystemCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=SYSTEM_SCAN_INTERVAL, config_entry=entry
        )
        self._session = async_get_clientsession(hass)
        self._token = os.environ.get("SUPERVISOR_TOKEN", "")

    async def _sup(self, path: str, *, raw: bool = False) -> Any:
        async with self._session.get(
            f"{SUPERVISOR_URL}{path}",
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=_TIMEOUT,
        ) as resp:
            resp.raise_for_status()
            text = await resp.text()
        return text if raw else json.loads(text).get("data", {})

    async def _async_update_data(self) -> dict[str, Any]:
        data: dict[str, Any] = await self.hass.async_add_executor_job(
            local_stats, self.hass.config.config_dir
        )
        data |= {
            "cloudflared": None,
            "tunnel": None,
            "tunnel_host": None,
            "last_backup": None,
            "last_backup_name": None,
            "backup_count": None,
            "restart_required": None,
        }
        if not self._token:  # geen Supervisor (bv. Container-installatie)
            return data
        data |= await self._cloudflare()
        data |= await self._backups()
        data["restart_required"] = await self._restart_required()
        return data

    async def _cloudflare(self) -> dict[str, Any]:
        res: dict[str, Any] = {"cloudflared": "onbekend", "tunnel": "onbekend", "tunnel_host": None}
        try:
            addons = (await self._sup("/addons")).get("addons", [])
        except Exception:  # noqa: BLE001
            return res
        addon = next((a for a in addons if a.get("slug", "").endswith("cloudflared")), None)
        if addon is None:
            res["cloudflared"] = "niet geïnstalleerd"
            return res
        slug = addon["slug"]
        try:
            info = await self._sup(f"/addons/{slug}/info")
        except Exception:  # noqa: BLE001
            return res
        res["cloudflared"] = info.get("state", "onbekend")
        if res["cloudflared"] != "started":
            res["tunnel"] = "uit"
            return res

        # 1) app-hostname (zonder Cloudflare Access) van buiten opvragen
        hosts = [h.get("hostname", "") for h in (info.get("options", {}).get("additional_hosts") or [])]
        app = next((h for h in hosts if h.startswith("app-")), None)
        if app:
            res["tunnel_host"] = app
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

        # 2) anders de laatste verbindingsregel in de add-on-log
        try:
            log = (await self._sup(f"/addons/{slug}/logs", raw=True)).lower()
            goed = max(log.rfind("registered tunnel connection"), log.rfind("connection registered"))
            fout = max(
                log.rfind("unregistered tunnel connection"),
                log.rfind("connection terminated"),
                log.rfind("failed to connect"),
            )
            if goed > fout and goed >= 0:
                res["tunnel"] = "verbonden"
            elif fout >= 0:
                res["tunnel"] = "niet bereikbaar"
        except Exception:  # noqa: BLE001
            pass
        return res

    async def _backups(self) -> dict[str, Any]:
        res: dict[str, Any] = {"last_backup": None, "last_backup_name": None, "backup_count": None}
        try:
            backups = (await self._sup("/backups")).get("backups", [])
        except Exception:  # noqa: BLE001
            return res
        res["backup_count"] = len(backups)
        dated = [(dt_util.parse_datetime(b.get("date", "")), b) for b in backups]
        dated = [(d, b) for d, b in dated if d is not None]
        if dated:
            d, b = max(dated, key=lambda x: x[0])
            res["last_backup"] = dt_util.as_utc(d)
            res["last_backup_name"] = b.get("name")
        return res

    async def _restart_required(self) -> bool | None:
        try:
            info = await self._sup("/resolution/info")
        except Exception:  # noqa: BLE001
            return None
        return any(i.get("type") == "reboot_required" for i in info.get("issues", [])) or any(
            s.get("type") == "execute_reboot" for s in info.get("suggestions", [])
        )
