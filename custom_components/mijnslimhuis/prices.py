"""Dynamische stroomprijs: beursprijs uit de Nord Pool-integratie, opslag en btw erbij.

De beursprijzen (day-ahead, Nederland) komen van de ingebouwde Nord Pool-integratie van
Home Assistant, via haar actie nordpool.get_prices_for_date. Die integratie moet dus
zijn ingesteld; ontbreekt ze, dan komt er een reparatiemelding. Sinds oktober 2025 zijn
het kwartierprijzen; uurprijzen werken net zo.

De opslagen, de energiebelasting en de standaard-btw komen uit stroomtarieven.json op
mijnslimhuis.nl (zie tarieven.py), of uit wat de klant zelf invult:

    inkoop  = beursprijs x (1 + btw/100) + inkoopopslag + energiebelasting
    verkoop = beursprijs x (1 + btw/100) + terugleveropslag    btw alleen als de leverancier die betaalt

De beursprijs is zonder btw; opslagen en energiebelasting zijn inclusief btw.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_PRICE_AUTO,
    CONF_PRICE_FILLED,
    CONF_PRICE_MARKUP,
    CONF_PRICE_MARKUP_SELL,
    CONF_PRICE_RESOLUTION,
    CONF_PRICE_SAVED,
    CONF_PRICE_SUPPLIER,
    CONF_PRICE_VAT,
    CONF_PRICE_VAT_SELL,
    DEFAULT_PRICE_VAT,
    DOMAIN,
    PRICE_SCAN_INTERVAL,
    RES_HOUR,
    RES_QUARTER,
    SUPPLIER_OWN,
)
from .tarieven import CatalogManager, Tariffs, buy_price, catalog_values, resolve, sell_price, supplier_resolution

_LOGGER = logging.getLogger(__name__)

NORDPOOL = "nordpool"
AREA = "NL"
TIMEZONE = "Europe/Amsterdam"     # Nord Pool levert per leverdag in CET/CEST
TOMORROW_FROM_HOUR = 12           # de prijzen voor morgen komen rond 13:00
ISSUE_NO_NORDPOOL = "nordpool_missing"


@dataclass(frozen=True)
class Slot:
    """Eén prijsperiode (kwartier of uur), beursprijs in EUR/kWh exclusief btw."""

    start: datetime
    end: datetime
    market: float


def parse(rows: Any) -> list[Slot]:
    """Antwoord van nordpool.get_prices_for_date voor één gebied (EUR/MWh) naar EUR/kWh."""
    slots: list[Slot] = []
    for e in rows or []:
        try:
            start = dt_util.parse_datetime(str(e["start"]))
            end = dt_util.parse_datetime(str(e["end"]))
            value = e["price"]
        except (KeyError, TypeError):
            continue
        if start is None or end is None or value is None:
            continue
        slots.append(Slot(dt_util.as_utc(start), dt_util.as_utc(end), round(float(value) / 1000, 6)))
    return sorted(slots, key=lambda s: s.start)


def local_today(now: datetime | None = None) -> date:
    return (now or dt_util.utcnow()).astimezone(dt_util.get_time_zone(TIMEZONE)).date()


def nordpool_entry(hass: HomeAssistant) -> ConfigEntry | None:
    """De geladen Nord Pool-integratie, bij voorkeur een met gebied NL."""
    loaded = [e for e in hass.config_entries.async_entries(NORDPOOL) if e.state is ConfigEntryState.LOADED]
    return next((e for e in loaded if AREA in (e.data.get("areas") or [])), loaded[0] if loaded else None)


def hourly(slots: list[Slot], price: Any) -> list[tuple[datetime, float]]:
    """Gemiddelde prijs per heel uur (voor 'goedkoopste uur')."""
    hours: dict[datetime, list[float]] = {}
    for s in slots:
        hours.setdefault(s.start.replace(minute=0, second=0, microsecond=0), []).append(price(s))
    return [(h, round(sum(v) / len(v), 5)) for h, v in sorted(hours.items())]


def per_hour(slots: list[Slot]) -> list[Slot]:
    """Kwartieren samengevoegd tot uren met de gemiddelde beursprijs (zoals uur-leveranciers afrekenen)."""
    hours: dict[datetime, list[Slot]] = {}
    for s in slots:
        hours.setdefault(s.start.replace(minute=0, second=0, microsecond=0), []).append(s)
    return [
        Slot(h, max(q.end for q in qs), round(sum(q.market for q in qs) / len(qs), 6))
        for h, qs in sorted(hours.items())
    ]


BLOCK_HOURS = (1, 2, 3, 4, 6)
CHEAP, EXPENSIVE = "goedkoop", "duur"


@dataclass(frozen=True)
class Block:
    """Aaneengesloten blok van een aantal uren; gemiddelde inkoopprijs in EUR/kWh."""

    start: datetime
    end: datetime
    average: float


def best_block(
    points: list[tuple[datetime, datetime, float]], hours: int, cheap: bool, now: datetime,
    not_before: datetime | None = None, avoid: Block | None = None,
) -> Block | None:
    """Goedkoopste (of duurste) aaneengesloten blok van `hours` uur dat nog niet voorbij is.

    points: (begin, eind, prijs) per periode, op volgorde. Een blok mag al begonnen zijn
    (eind na nu), maar niet vóór not_before (het eind van het vorige blok).
    Bij gelijke prijs wint het vroegste blok. avoid: een blok waar dit blok niet mee mag overlappen.
    """
    span = timedelta(hours=hours)
    best: Block | None = None
    for i, (start, _end, _p) in enumerate(points):
        if not_before is not None and start < not_before:
            continue
        total, j, last = 0.0, i, start
        while j < len(points) and points[j][0] < start + span:
            if points[j][0] != last:          # gat in de prijzen: geen aaneengesloten blok
                break
            total += points[j][2] * (points[j][1] - points[j][0]).total_seconds()
            last = points[j][1]
            j += 1
        if last != start + span or last <= now:
            continue
        if avoid is not None and start < avoid.end and last > avoid.start:
            continue
        avg = round(total / span.total_seconds(), 6)
        if best is None or (avg < best.average if cheap else avg > best.average):
            best = Block(start, last, avg)
    return best


class PriceCoordinator(DataUpdateCoordinator[dict[date, list[Slot]]]):
    """Haalt de beursprijzen van vandaag en (vanaf de middag) morgen op en onthoudt ze.

    Een dag die al binnen is wordt niet opnieuw gevraagd; morgen wordt elk half uur
    opnieuw geprobeerd tot hij er is. stroomtarieven.json wordt één keer per dag ververst.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_prices", update_interval=PRICE_SCAN_INTERVAL, config_entry=entry
        )
        self.catalog = CatalogManager(hass)
        self._cache: dict[date, list[Slot]] = {}
        # gekozen blokken per (soort, uren): een lopend blok ligt vast tot het afgelopen is
        self._blocks: dict[tuple[str, int], Block] = {}
        self._after: dict[tuple[str, int], datetime] = {}
        self._yesterday_tried: date | None = None   # eind van het laatst afgelopen blok

    async def async_setup(self) -> None:
        await self.catalog.async_load()

    def _fix_resolution(self) -> None:
        """De keuze "zoals de leverancier afrekent" bestaat niet meer: vastleggen als uur of kwartier."""
        opts = self.config_entry.options
        if opts.get(CONF_PRICE_RESOLUTION) not in (RES_HOUR, RES_QUARTER):
            self.hass.config_entries.async_update_entry(self.config_entry, options={
                **opts, CONF_PRICE_RESOLUTION: self.tariffs().resolution})

    def _fill_once(self) -> None:
        """Oudere versies namen de opslagen van een gekozen leverancier niet over in de opties: één keer doen."""
        opts = self.config_entry.options
        if opts.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN) != SUPPLIER_OWN and not opts.get(CONF_PRICE_FILLED) \
                and self.catalog.catalog.supplier(opts[CONF_PRICE_SUPPLIER], local_today()):
            self.apply_catalog()

    def _auto(self, opts: dict[str, Any], supplier: str, values: dict[str, Any]) -> dict[str, Any]:
        """Onthoud welke waarden van mijnslimhuis.nl komen: die mogen later automatisch mee veranderen."""
        auto = {k: dict(v) for k, v in (opts.get(CONF_PRICE_AUTO) or {}).items() if isinstance(v, dict)}
        auto[supplier] = dict(values)
        return auto

    def apply_catalog(self, everything: bool = False) -> None:
        """Opslagen van de gekozen leverancier (of de standaard) invullen; de klant kan ze daarna aanpassen.
        everything: ook het btw-percentage (standaard uit het bestand) en uur/kwartier zoals de
        leverancier afrekent (de knoppen "invullen" en "ophalen")."""
        entry = self.config_entry
        supplier = entry.options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
        values = catalog_values(self.catalog.catalog, supplier, local_today())
        extra = {CONF_PRICE_VAT: float(self.catalog.catalog.default("btw", DEFAULT_PRICE_VAT)),
                 CONF_PRICE_RESOLUTION: supplier_resolution(self.catalog.catalog, supplier, local_today())
                 } if everything else {}
        self.hass.config_entries.async_update_entry(entry, options={
            **entry.options, **values, **extra, CONF_PRICE_FILLED: True,
            CONF_PRICE_AUTO: self._auto(dict(entry.options), supplier, values),
        })
        self.async_update_listeners()

    def _follow_catalog(self) -> None:
        """Nieuwe tarieven van mijnslimhuis.nl (kwartaalupdate, of een nieuw tarief per 1 januari)
        doorvoeren, maar alleen voor waarden die de klant niet zelf heeft aangepast."""
        entry = self.config_entry
        opts = dict(entry.options)
        supplier = opts.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
        if supplier == SUPPLIER_OWN or not self.catalog.catalog.supplier(supplier, local_today()):
            return
        last = (opts.get(CONF_PRICE_AUTO) or {}).get(supplier)
        if not isinstance(last, dict):
            return                                       # herkomst onbekend: niets aanraken
        new = catalog_values(self.catalog.catalog, supplier, local_today())
        if new == last:
            return
        changed = {k: v for k, v in new.items() if k in last and opts.get(k) == last[k]}
        self.hass.config_entries.async_update_entry(entry, options={
            **opts, **changed, CONF_PRICE_AUTO: self._auto(opts, supplier, new),
        })

    def switch_supplier(self, supplier: str) -> None:
        """Andere leverancier kiezen. De opslagen van de vorige worden bewaard; is deze al eens
        gekozen, dan komen diens eerder ingevulde opslagen terug, anders die van mijnslimhuis.nl."""
        entry = self.config_entry
        opts = dict(entry.options)
        old = opts.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
        if supplier == old:
            return
        current = self.tariffs()
        saved = {k: dict(v) for k, v in (opts.get(CONF_PRICE_SAVED) or {}).items() if isinstance(v, dict)}
        saved[old] = {CONF_PRICE_MARKUP: current.markup_buy, CONF_PRICE_MARKUP_SELL: current.markup_sell,
                      CONF_PRICE_VAT_SELL: current.vat_sell, CONF_PRICE_RESOLUTION: current.resolution}
        auto = opts.get(CONF_PRICE_AUTO) or {}
        if supplier in saved:
            values = saved[supplier]
        elif supplier != SUPPLIER_OWN:
            values = catalog_values(self.catalog.catalog, supplier, local_today())
            auto = self._auto(opts, supplier, values)
            values = {**values, CONF_PRICE_RESOLUTION: supplier_resolution(self.catalog.catalog, supplier, local_today())}
        else:
            values = {}                                  # eigen opslag voor het eerst: huidige getallen houden
        self.hass.config_entries.async_update_entry(entry, options={
            **opts, **values, CONF_PRICE_SUPPLIER: supplier, CONF_PRICE_SAVED: saved, CONF_PRICE_FILLED: True,
            CONF_PRICE_AUTO: auto,
        })
        self.async_update_listeners()

    def tariffs(self, day: date | None = None) -> Tariffs:
        return resolve(dict(self.config_entry.options), self.catalog.catalog, day or local_today())

    async def _fetch(self, np_entry: ConfigEntry, day: date) -> list[Slot]:
        response = await self.hass.services.async_call(
            NORDPOOL, "get_prices_for_date",
            {"config_entry": np_entry.entry_id, "date": day.isoformat(), "areas": [AREA], "currency": "EUR"},
            blocking=True, return_response=True,
        )
        return parse((response or {}).get(AREA))

    async def _async_update_data(self) -> dict[date, list[Slot]]:
        now = dt_util.utcnow()
        today = local_today(now)
        await self.catalog.async_refresh(today)
        self._fill_once()
        self._fix_resolution()
        self._follow_catalog()
        np_entry = nordpool_entry(self.hass)
        if np_entry is None:
            ir.async_create_issue(
                self.hass, DOMAIN, ISSUE_NO_NORDPOOL, is_fixable=False,
                severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_NO_NORDPOOL,
            )
            raise UpdateFailed("De Nord Pool-integratie is niet ingesteld")
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_NORDPOOL)

        # gisteren bewaren: de grafieken kijken na middernacht een paar uur terug, en een lopend blok
        # kan voor middernacht begonnen zijn
        yesterday = today - timedelta(days=1)
        self._cache = {d: s for d, s in self._cache.items() if d >= yesterday}
        wanted = [today, yesterday]
        if now.astimezone(dt_util.get_time_zone(TIMEZONE)).hour >= TOMORROW_FROM_HOUR:
            wanted.append(today + timedelta(days=1))
        for day in wanted:
            if self._cache.get(day) or (day == yesterday and self._yesterday_tried == yesterday):
                continue
            if day == yesterday:            # één poging per dag: lukt het niet, dan zonder gisteren
                self._yesterday_tried = yesterday
            try:
                slots = await self._fetch(np_entry, day)
            except HomeAssistantError as err:
                if day == today:
                    raise UpdateFailed(f"Nord Pool-prijzen niet op te halen: {err}") from err
                _LOGGER.debug("Prijzen voor %s nog niet op te halen: %s", day, err)
                continue
            if slots:
                self._cache[day] = slots
        if not self._cache.get(today):
            raise UpdateFailed("Nord Pool heeft nog geen prijzen voor vandaag")
        return dict(self._cache)

    # ---- voor de sensoren ----
    def current(self, now: datetime | None = None) -> Slot | None:
        now = now or dt_util.utcnow()
        for which in (self.data or {}):
            for s in self.day(which):
                if s.start <= now < s.end:
                    return s
        return None

    def day(self, which: date) -> list[Slot]:
        """De prijsperiodes van die dag: per kwartier, of per uur als de klant zo afrekent."""
        slots = (self.data or {}).get(which, [])
        if slots and self.tariffs(which).resolution == RES_HOUR:
            return per_hour(slots)
        return slots

    def block(self, kind: str, hours: int, now: datetime | None = None) -> Block | None:
        """Goedkoopste of duurste aaneengesloten blok op inkoopprijs, van vandaag en morgen.

        Is het gekozen blok bezig, dan blijft het staan tot het voorbij is, ook als er intussen
        (prijzen van morgen) een beter blok bij komt: anders gaan automatiseringen halverwege
        wisselen. Een blok dat nog moet beginnen mag nog wel verschuiven.
        """
        now = now or dt_util.utcnow()
        key = (kind, hours)
        locked = self._blocks.get(key)
        if locked and locked.start <= now < locked.end:
            return locked
        if locked and locked.end <= now:          # afgelopen: het volgende blok begint pas daarna
            self._after[key] = locked.end
        slots = [s for d in sorted(self.data or {}) for s in self.day(d)]
        points = [(s.start, s.end, self.buy(s)) for s in slots]
        # eerst groen; rood alleen daarbuiten. Een lopend rood blok ligt vast, dus groen ook niet daarin.
        if kind == CHEAP:
            red = self._blocks.get((EXPENSIVE, hours))
            avoid = red if red and red.start <= now < red.end else None
        else:
            avoid = self.block(CHEAP, hours, now)
        found = best_block(points, hours, kind == CHEAP, now, not_before=self._after.get(key), avoid=avoid)
        if found:
            self._blocks[key] = found
        else:
            self._blocks.pop(key, None)
        return found

    def buy(self, slot: Slot) -> float:
        return buy_price(slot.market, self.tariffs(local_today(slot.start)))

    def sell(self, slot: Slot) -> float:
        return sell_price(slot.market, self.tariffs(local_today(slot.start)))
