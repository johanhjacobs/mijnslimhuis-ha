"""Beheer op afstand door Mijn Slim Huis, zonder token.

Vervangt beheer_toegang.py, het token in /config, de input_booleans, de timer en de
automations uit de golden machine. De integratie draait in Home Assistant zelf en kan
daarom de gebruiker "alleen lokaal inloggen" (local_only) laten zijn of niet.

Standaard (en bij een nieuwe of verloren stand) is de toegang AAN: zo sluit Mijn Slim
Huis zichzelf nooit per ongeluk buiten.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging

from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ACCESS_ALLOWED,
    ACCESS_BLOCKED,
    ACCESS_TEMPORARY,
    CONF_ADMIN_USER,
    DEFAULT_ADMIN_USER,
    DOMAIN,
    STORAGE_VERSION,
    TEMP_ACCESS_DURATION,
)

_LOGGER = logging.getLogger(__name__)
ISSUE_ADMIN_MISSING = "admin_user_missing"


class AccessManager:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.access")
        self.mode: str = ACCESS_ALLOWED
        self.until: datetime | None = None
        self.user_found: bool = True
        self._listeners: list[Callable[[], None]] = []
        self._unsub_expiry: Callable[[], None] | None = None

    # ---- publieke staat ----
    @property
    def admin_name(self) -> str:
        return str(self._entry.options.get(CONF_ADMIN_USER) or DEFAULT_ADMIN_USER).strip()

    @property
    def remote_allowed(self) -> bool:
        """Vaste toegang (de schakelaar). Tijdelijke toegang staat apart."""
        return self.mode == ACCESS_ALLOWED

    @property
    def temporary_active(self) -> bool:
        return self.mode == ACCESS_TEMPORARY

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)

        @callback
        def remove() -> None:
            if update in self._listeners:
                self._listeners.remove(update)

        return remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    # ---- levenscyclus ----
    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        mode = data.get("mode", ACCESS_ALLOWED)
        until = dt_util.parse_datetime(data["until"]) if data.get("until") else None
        if mode not in (ACCESS_ALLOWED, ACCESS_BLOCKED, ACCESS_TEMPORARY):
            mode = ACCESS_ALLOWED
        # Tijdelijke toegang die tijdens een herstart afliep: alsnog dichtzetten.
        if mode == ACCESS_TEMPORARY and (until is None or until <= dt_util.utcnow()):
            mode, until = ACCESS_BLOCKED, None
        self.mode, self.until = mode, until
        self._schedule_expiry()
        await self._async_apply()
        await self._async_save()

    @callback
    def async_stop(self) -> None:
        if self._unsub_expiry:
            self._unsub_expiry()
            self._unsub_expiry = None

    async def async_unlock_on_remove(self) -> None:
        """Integratie verwijderd: de beheerder niet buitengesloten laten."""
        self.mode, self.until = ACCESS_ALLOWED, None
        await self._async_apply(flag_missing=False)
        await self._store.async_remove()

    # ---- acties ----
    async def async_set_remote_allowed(self, allowed: bool) -> None:
        await self._async_set_mode(ACCESS_ALLOWED if allowed else ACCESS_BLOCKED, None)

    async def async_start_temporary(self, duration: timedelta = TEMP_ACCESS_DURATION) -> None:
        await self._async_set_mode(ACCESS_TEMPORARY, dt_util.utcnow() + duration)

    async def async_stop_temporary(self) -> None:
        if self.mode == ACCESS_TEMPORARY:
            await self._async_set_mode(ACCESS_BLOCKED, None)

    async def _async_set_mode(self, mode: str, until: datetime | None) -> None:
        if await self._async_find_user() is None:
            self._flag_missing()
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key=ISSUE_ADMIN_MISSING,
                translation_placeholders={"user": self.admin_name},
            )
        self.mode, self.until = mode, until
        self._schedule_expiry()
        await self._async_apply()
        await self._async_save()
        self._notify()

    # ---- intern ----
    def _schedule_expiry(self) -> None:
        self.async_stop()
        if self.mode == ACCESS_TEMPORARY and self.until is not None:
            self._unsub_expiry = async_track_point_in_utc_time(self.hass, self._async_expired, self.until)

    async def _async_expired(self, _now: datetime) -> None:
        self._unsub_expiry = None
        if self.mode == ACCESS_TEMPORARY:
            _LOGGER.info("Tijdelijke toegang van Mijn Slim Huis is verlopen")
            await self._async_set_mode(ACCESS_BLOCKED, None)

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"mode": self.mode, "until": self.until.isoformat() if self.until else None}
        )

    async def async_admin_user_id(self) -> str | None:
        user = await self._async_find_user()
        return user.id if user else None

    async def _async_find_user(self) -> User | None:
        target = self.admin_name.lower()
        for user in await self.hass.auth.async_get_users():
            if user.system_generated:
                continue
            if (user.name or "").lower() == target:
                return user
            for cred in user.credentials:
                if cred.auth_provider_type == "homeassistant" and str(cred.data.get("username", "")).lower() == target:
                    return user
        return None

    @callback
    def _flag_missing(self) -> None:
        self.user_found = False
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_ADMIN_MISSING,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_ADMIN_MISSING,
            translation_placeholders={"user": self.admin_name},
        )

    async def _async_apply(self, *, flag_missing: bool = True) -> None:
        """Zet local_only van het beheer-account volgens de huidige stand."""
        user = await self._async_find_user()
        if user is None:
            if flag_missing:
                self._flag_missing()
            self._notify()
            return
        self.user_found = True
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_ADMIN_MISSING)
        local_only = self.mode == ACCESS_BLOCKED
        if user.local_only != local_only:
            await self.hass.auth.async_update_user(user, local_only=local_only)
            _LOGGER.info("Beheer op afstand: %s", "UIT (alleen lokaal)" if local_only else "AAN")
        self._notify()
