"""Dynamische stroomprijs: Nord Pool day-ahead (NL) met een eigen opslag en btw.

De marktprijzen komen van het openbare dataportaal van Nord Pool (dezelfde bron als de
ingebouwde Nord Pool-integratie van Home Assistant), zonder account of sleutel. Sinds
oktober 2025 zijn dat kwartierprijzen; uurprijzen werken net zo.

Eindprijs per kWh = (marktprijs + opslag) x (1 + btw/100). De opslag is exclusief btw en
bevat alles wat de leverancier en de overheid per kWh rekenen: inkoopvergoeding en
energiebelasting.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_PRICE_MARKUP,
    CONF_PRICE_VAT,
    DEFAULT_PRICE_MARKUP,
    DEFAULT_PRICE_VAT,
    DOMAIN,
    PRICE_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

API_URL = "https://dataportal-api.nordpoolgroup.com/api/DayAheadPrices"
AREA = "NL"
TIMEZONE = "Europe/Amsterdam"     # Nord Pool levert per leverdag in CET/CEST
TOMORROW_FROM_HOUR = 12           # de prijzen voor morgen komen rond 13:00
_TIMEOUT = aiohttp.ClientTimeout(total=20)


@dataclass(frozen=True)
class Slot:
    """Eén prijsperiode (kwartier of uur), marktprijs in EUR/kWh exclusief btw."""

    start: datetime
    end: datetime
    market: float


def parse(payload: dict[str, Any] | None, area: str = AREA) -> list[Slot]:
    """Antwoord van Nord Pool (EUR/MWh) naar perioden in EUR/kWh, op volgorde."""
    slots: list[Slot] = []
    for e in (payload or {}).get("multiAreaEntries") or []:
        try:
            start = dt_util.parse_datetime(str(e["deliveryStart"]))
            end = dt_util.parse_datetime(str(e["deliveryEnd"]))
            value = e["entryPerArea"][area]
        except (KeyError, TypeError):
            continue
        if start is None or end is None or value is None:
            continue
        slots.append(Slot(dt_util.as_utc(start), dt_util.as_utc(end), round(float(value) / 1000, 6)))
    return sorted(slots, key=lambda s: s.start)


def end_price(market: float, markup: float, vat: float) -> float:
    """Wat de klant per kWh betaalt, in EUR."""
    return round((market + markup) * (1 + vat / 100), 5)


def local_today(now: datetime | None = None) -> date:
    tz = dt_util.get_time_zone(TIMEZONE)
    return (now or dt_util.utcnow()).astimezone(tz).date()


class PriceCoordinator(DataUpdateCoordinator[dict[date, list[Slot]]]):
    """Haalt de prijzen van vandaag en (vanaf de middag) morgen op en onthoudt ze.

    Een dag die al binnen is wordt niet opnieuw opgehaald; zo blijft het bij een paar
    verzoeken per dag. Lukt morgen nog niet, dan wordt het een half uur later opnieuw
    geprobeerd.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_prices", update_interval=PRICE_SCAN_INTERVAL, config_entry=entry
        )
        self._session = async_get_clientsession(hass)
        self._cache: dict[date, list[Slot]] = {}

    @property
    def markup(self) -> float:
        return float(self.config_entry.options.get(CONF_PRICE_MARKUP, DEFAULT_PRICE_MARKUP))

    @property
    def vat(self) -> float:
        return float(self.config_entry.options.get(CONF_PRICE_VAT, DEFAULT_PRICE_VAT))

    async def _fetch(self, day: date) -> list[Slot]:
        params = {"date": day.isoformat(), "market": "DayAhead", "deliveryArea": AREA, "currency": "EUR"}
        async with self._session.get(
            API_URL, params=params, timeout=_TIMEOUT, headers={"User-Agent": "MijnSlimHuis/1.0"}
        ) as r:
            if r.status == 204:      # nog niet gepubliceerd
                return []
            r.raise_for_status()
            return parse(await r.json(content_type=None))

    async def _async_update_data(self) -> dict[date, list[Slot]]:
        now = dt_util.utcnow()
        today = local_today(now)
        tomorrow = today + timedelta(days=1)
        self._cache = {d: s for d, s in self._cache.items() if d >= today}
        wanted = [today]
        if now.astimezone(dt_util.get_time_zone(TIMEZONE)).hour >= TOMORROW_FROM_HOUR:
            wanted.append(tomorrow)
        for day in wanted:
            if self._cache.get(day):
                continue
            try:
                slots = await self._fetch(day)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                if day == today and not self._cache.get(today):
                    raise UpdateFailed(f"Nord Pool-prijzen niet op te halen: {err}") from err
                _LOGGER.debug("Prijzen voor %s nog niet op te halen: %s", day, err)
                continue
            if slots:
                self._cache[day] = slots
        if not self._cache.get(today):
            raise UpdateFailed("Nord Pool heeft nog geen prijzen voor vandaag")
        return dict(self._cache)

    # ---- voor de sensor ----
    def current(self, now: datetime | None = None) -> Slot | None:
        now = now or dt_util.utcnow()
        for slots in (self.data or {}).values():
            for s in slots:
                if s.start <= now < s.end:
                    return s
        return None

    def day(self, which: date) -> list[Slot]:
        return (self.data or {}).get(which, [])

    def price(self, slot: Slot) -> float:
        return end_price(slot.market, self.markup, self.vat)
