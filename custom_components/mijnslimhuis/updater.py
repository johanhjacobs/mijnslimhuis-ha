"""Updates uitvoeren: de knop "Nu bijwerken", 's nachts automatisch, en doorgaan na een herstart.

Vervangt de automations "Updates uitvoeren" en "Nachtelijke herstart indien nodig" uit de
golden machine. Het is bewust voorzichtig gebouwd, want een fout hier herstart een
klantinstallatie:

- Eén ronde tegelijk (slot), en een "bezig"-vlag die een herstart overleeft.
- Na een herstart gaat het verder (na 3 minuten, zodat Supervisor en Marketplace hun
  update-status kunnen verversen), maar nooit meer dan 5 rondes achter elkaar.
- Core krijgt altijd een back-up vooraf. Add-ons en integraties gaan een voor een, een
  mislukte update stopt de rest niet.
- Automatisch bijwerken staat standaard UIT en is een schakelaar voor de klant of Mijn Slim Huis.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
import logging

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from . import updates as upd
from .const import DOMAIN, NOTIFY_UPDATES, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)

MAX_ROUNDS = 5
CONTINUE_DELAY = 180  # seconden


class UpdateManager:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, collect: Callable[[], list[upd.UpdateInfo]],
                 restart_required: Callable[[], bool]) -> None:
        self.hass = hass
        self._entry = entry
        self._collect = collect
        self._restart_required = restart_required
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.updates")
        self.auto: bool = False
        self.busy: bool = False       # overleeft een herstart
        self.rounds: int = 0
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []

    # ---- staat ----
    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def _save(self) -> None:
        await self._store.async_save({"auto": self.auto, "busy": self.busy, "rounds": self.rounds})

    async def async_set_auto(self, value: bool) -> None:
        self.auto = value
        await self._save()
        self._notify()

    async def _set_busy(self, value: bool) -> None:
        self.busy = value
        await self._save()
        self._notify()

    @property
    def running(self) -> bool:
        return self._lock.locked()

    # ---- levenscyclus ----
    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.auto = bool(data.get("auto", False))
        self.busy = bool(data.get("busy", False))
        self.rounds = int(data.get("rounds", 0))
        self._entry.async_on_unload(
            async_track_time_change(self.hass, self._night_update, hour=3, minute=30, second=0)
        )
        self._entry.async_on_unload(
            async_track_time_change(self.hass, self._night_restart, hour=4, minute=30, second=0)
        )
        if self.busy:
            # Er was een ronde bezig toen Home Assistant (of de computer) herstartte: ga verder.
            async_at_started(self.hass, self._continue_after_start)

    async def _continue_after_start(self, _hass: HomeAssistant) -> None:
        self._entry.async_create_background_task(self.hass, self.async_run("verder"), "mijnslimhuis_updates_verder")

    async def _night_update(self, _now: datetime) -> None:
        if self.auto:
            await self.async_run("nacht")

    async def _night_restart(self, _now: datetime) -> None:
        if self.auto and not self.busy and not self.running and self._restart_required():
            _LOGGER.info("Nachtelijke herstart: de Supervisor vraagt erom")
            await self.hass.services.async_call("hassio", "host_reboot", blocking=False)

    # ---- uitvoeren ----
    @callback
    def async_start_now(self) -> None:
        """Voor de knop: start in de achtergrond zodat de interface niet wacht."""
        self._entry.async_create_background_task(self.hass, self.async_run("nu"), "mijnslimhuis_updates_nu")

    async def async_run(self, kind: str, *, delay: int = CONTINUE_DELAY) -> None:
        if self._lock.locked() or self.hass.state is not CoreState.running:
            return
        async with self._lock:
            if kind == "verder":
                await asyncio.sleep(delay)   # Supervisor en Marketplace de tijd geven om te verversen
            else:
                self.rounds = 0
            self.rounds += 1
            if self.rounds > MAX_ROUNDS:   # vangnet tegen een herstartlus
                await self._set_busy(False)
                persistent_notification.async_create(
                    self.hass, "Een update lukt steeds niet. Neem contact op met Mijn Slim Huis.",
                    "Bijwerken gestopt", NOTIFY_UPDATES,
                )
                return
            todo = upd.installable(self._collect())
            if not todo:
                await self._set_busy(False)
                if kind == "nu":
                    persistent_notification.async_create(
                        self.hass, "Er is nu niets bij te werken.", "Bijwerken", NOTIFY_UPDATES
                    )
                return
            await self._set_busy(True)
            ids = [u.entity_id for u in todo]
            others = [u for u in todo if u.entity_id not in (upd.CORE, upd.OS)]

            # 1) eerst add-ons en integraties, een voor een
            for u in others:
                await self._install(u.entity_id)
            # 2) dan Core (met back-up), anders het besturingssysteem: beide herstarten, de rest volgt daarna
            if upd.CORE in ids:
                await self._install(upd.CORE, backup=True)
            elif upd.OS in ids:
                await self._install(upd.OS)
            else:
                await self._set_busy(False)
                if any(u.custom for u in others):   # Marketplace-integraties werken pas na een herstart
                    await self.hass.services.async_call("homeassistant", "restart", blocking=False)

    async def _install(self, entity_id: str, *, backup: bool = False) -> None:
        data: dict = {"entity_id": entity_id}
        if backup:
            data["backup"] = True
        try:
            await self.hass.services.async_call("update", "install", data, blocking=True)
        except Exception:  # noqa: BLE001  (een mislukte update mag de rest niet tegenhouden)
            _LOGGER.exception("Update %s mislukt", entity_id)
