"""Dynamische stroomprijs: beursprijs uit de Nord Pool-integratie, opslag en btw erbij.

De beursprijzen (day-ahead, Nederland) komen van de ingebouwde Nord Pool-integratie van
Home Assistant, via haar actie nordpool.get_prices_for_date. Die integratie zet
nordpool.py er altijd bij. Sinds oktober 2025 zijn
het kwartierprijzen; uurprijzen werken net zo.

De opslagen, de energiebelasting en de standaard-btw komen uit stroomtarieven.json op
mijnslimhuis.nl (zie tarieven.py), of uit wat de klant zelf invult. Staat Kosten aan, dan staan ze in het
stroomcontract van die dag (contracten.py); anders in de opties:

    inkoop  = beursprijs x (1 + btw/100) + inkoopopslag + energiebelasting
    verkoop = beursprijs x (1 + btw/100) + terugleveropslag    btw alleen als de leverancier die betaalt

De beursprijs is zonder btw; opslagen en energiebelasting zijn inclusief btw.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .blokken import GROEN, KWARTIER, REGELS, ROOD, Planner, eenheden
from .const import (
    CONF_AUTO_TARIFFS,
    CONF_BLOCK_RULE,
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
from .contracten import Contracten
from .tarieven import Tariffs, buy_price, catalog_values, resolve, sell_price, supplier_resolution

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


async def async_fetch_day(hass: HomeAssistant, np_entry: ConfigEntry, day: date) -> list[Slot]:
    """De beursprijzen van één dag uit de Nord Pool-integratie."""
    response = await hass.services.async_call(
        NORDPOOL, "get_prices_for_date",
        {"config_entry": np_entry.entry_id, "date": day.isoformat(), "areas": [AREA], "currency": "EUR"},
        blocking=True, return_response=True,
    )
    return parse((response or {}).get(AREA))


def slot_at(slots: list[Slot], when: datetime) -> Slot | None:
    return next((s for s in slots if s.start <= when < s.end), None)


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
CHEAP, EXPENSIVE = GROEN, ROOD


@dataclass(frozen=True)
class Block:
    """Aaneengesloten blok van een aantal uren; gemiddelde inkoopprijs in EUR/kWh."""

    start: datetime
    end: datetime
    average: float
    expected: bool = False            # ligt nog niet vast: wacht op de prijzen van de dag erna


def quarters(slots: list[Slot], day: date) -> dict[int, int] | None:
    """Beursprijs per kwartier van een hele dag, voor de planner. None als er een stuk ontbreekt."""
    out: dict[int, int] = {}
    for s in slots:
        first = int(s.start.timestamp()) // KWARTIER
        for q in range(first, int(s.end.timestamp()) // KWARTIER):
            out[q] = eenheden(s.market)
    zone = dt_util.get_time_zone(TIMEZONE)
    begin, end = (int(datetime.combine(d, time(), zone).timestamp()) // KWARTIER for d in (day, day + timedelta(days=1)))
    return out if set(out) == set(range(begin, end)) else None


class PriceCoordinator(DataUpdateCoordinator[dict[date, list[Slot]]]):
    """Haalt de beursprijzen van vandaag en (vanaf de middag) morgen op en onthoudt ze.

    Een dag die al binnen is wordt niet opnieuw gevraagd; morgen wordt elk half uur
    opnieuw geprobeerd tot hij er is. stroomtarieven.json wordt één keer per dag ververst.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, contracten: Contracten) -> None:
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN}_prices", update_interval=PRICE_SCAN_INTERVAL, config_entry=entry
        )
        self.contracten, self.catalog = contracten, contracten.catalogus
        contracten.gewijzigd = self.async_update_listeners
        self._cache: dict[date, list[Slot]] = {}
        # groene en rode blokken, per (regel, prijs per uur, blokduur); wat gekozen is ligt vast, ook na een herstart
        self._planners = self._new_planners()
        self._older: dict[date, list[Slot]] = {}         # dagen van voor gisteren, alleen om op gang te komen
        self._yesterday_tried: date | None = None
        self._store: Store | None = Store(hass, 1, f"{DOMAIN}_blocks")

    async def async_setup(self) -> None:
        await self._load_blocks()

    @staticmethod
    def _new_planners() -> dict[tuple[str, bool, int], Planner]:
        """Alle regels en allebei de afrekeningen lopen altijd mee. Wisselen toont dus meteen de blokken die daar al
        vastlagen, en terugwisselen precies weer dezelfde als eerst."""
        zone = dt_util.get_time_zone(TIMEZONE)
        return {(rule, per_hour, h): cls(h, per_hour, zone)
                for rule, cls in REGELS.items() for per_hour in (True, False) for h in BLOCK_HOURS}

    @staticmethod
    def _planner_key(rule: str, per_hour: bool, hours: int) -> str:
        return f"{rule}_{RES_HOUR if per_hour else RES_QUARTER}_{hours}"

    @property
    def block_rule(self) -> str:
        """Hoe blokken gekozen worden: keuze van de klant op Systeem."""
        rule = self.config_entry.options.get(CONF_BLOCK_RULE)
        return rule if rule in REGELS else next(iter(REGELS))

    async def _load_blocks(self) -> None:
        """Gekozen blokken van voor de herstart terugzetten. Het formaat van voor 0.23.28b3 (een andere regel,
        zonder "planners") telt niet meer mee."""
        stored = await self._store.async_load()
        stored = stored.get("planners") if isinstance(stored, dict) else None
        if not isinstance(stored, dict):
            return
        # 0.23.28b3 kende alleen de golf, zonder naam ervoor
        stored = {k if k.split("_")[0] in REGELS else f"golf_{k}": v for k, v in stored.items()}
        for key, planner in self._planners.items():
            if (d := stored.get(self._planner_key(*key))) is None:
                continue
            try:
                planner.lees(d)
            except (ValueError, KeyError, TypeError, AttributeError) as err:
                _LOGGER.warning("Opgeslagen prijsblokken (%s) onleesbaar, ze worden opnieuw gekozen: %s", key, err)

    def _blocks_to_save(self) -> dict[str, Any]:
        return {"planners": {self._planner_key(*key): p.naar_dict() for key, p in self._planners.items()}}

    async def _plan_blocks(self, np_entry: ConfigEntry, today: date) -> None:
        """Blokken kiezen zodra de prijzen van morgen er zijn; gemiste dagen (herstart, storing) eerst inhalen.

        Een planner die nog niets weet, of te veel dagen gemist heeft, begint een paar dagen terug (AANLOOP) en
        kijkt daarvoor ook naar de prijzen van de dag ervoor.
        """
        one = timedelta(days=1)
        last = today if self._cache.get(today + one) else today - one
        changed = False
        for planner in self._planners.values():
            done = planner.laatste
            if planner.zonder_net and done >= today - one:
                # net bijgewerkt van een versie zonder vangnet: dat geldt meteen, niet pas vanaf de volgende 13:00
                known = {d: q for d in (done, done + one) if (q := quarters(await self._slots_for(np_entry, d), d))}
                if len(known) == 2:
                    planner.haal_net_in(known)
                    changed = True
            if done is not None and done >= last:
                continue
            start = today - planner.AANLOOP * one
            fresh = done is None or done < start - one
            day = start if fresh else done + one
            need = [day - one] if fresh else []
            need += [day + i * one for i in range((last - day).days + 2)]
            prices: dict[date, dict[int, int]] = {}
            for d in need:
                if (q := quarters(await self._slots_for(np_entry, d), d)) is None:
                    # niets half kiezen: een gekozen blok ligt vast. Over een half uur opnieuw.
                    _LOGGER.debug("Blokken nog niet te kiezen: prijzen van %s ontbreken", d)
                    break
                prices[d] = q
            while day <= last and day in prices and day + one in prices:
                planner.stap(day, prices)
                changed = True
                day += one
        if changed:
            self._store.async_delay_save(self._blocks_to_save, 1)

    async def _slots_for(self, np_entry: ConfigEntry, day: date) -> list[Slot]:
        if slots := self._cache.get(day):
            return slots
        if day in self._older:                           # ook als hij leeg was: per ronde één keer vragen
            return self._older[day]
        try:
            self._older[day] = await self._fetch(np_entry, day)
        except HomeAssistantError as err:
            _LOGGER.debug("Prijzen van %s niet op te halen: %s", day, err)
            self._older[day] = []
        return self._older[day]

    # ---- leverancier en opslagen in de opties: zonder datum en los van het stroomcontract ----
    def _fix_resolution(self) -> None:
        """De keuze "zoals de leverancier afrekent" bestaat niet meer: vastleggen als uur of kwartier."""
        opts = self.config_entry.options
        if opts.get(CONF_PRICE_RESOLUTION) not in (RES_HOUR, RES_QUARTER):
            self.hass.config_entries.async_update_entry(self.config_entry, options={
                **opts, CONF_PRICE_RESOLUTION: resolve(dict(opts), self.catalog.catalog, local_today()).resolution})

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
        if not opts.get(CONF_AUTO_TARIFFS, True):
            return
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
        current = resolve(opts, self.catalog.catalog, local_today())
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
        return self.contracten.tariffs(day or local_today())

    async def _fetch(self, np_entry: ConfigEntry, day: date) -> list[Slot]:
        return await async_fetch_day(self.hass, np_entry, day)

    async def _async_update_data(self) -> dict[date, list[Slot]]:
        now = dt_util.utcnow()
        today = local_today(now)
        await self.contracten.async_werk_bij()           # tarieven van mijnslimhuis.nl
        self._fill_once()
        self._fix_resolution()
        self._follow_catalog()
        np_entry = nordpool_entry(self.hass)
        if np_entry is None:
            # toevoegen en de reparatiemelding: zie nordpool.py
            raise UpdateFailed("De Nord Pool-integratie is niet (goed) geladen")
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
        # wat niet lukte opnieuw proberen, en oude dagen vergeten
        self._older = {d: s for d, s in self._older.items() if s and d >= today - timedelta(days=10)}
        await self._plan_blocks(np_entry, today)
        return dict(self._cache)

    async def async_kwartierprijs(self, start: datetime) -> dict[str, Any] | None:
        """Beursprijs en eindprijzen van het kwartier dat dan begint, om te bewaren. None als de beursprijs ontbreekt."""
        self._follow_catalog()                           # een nieuw tarief per 1 januari geldt meteen om middernacht
        if (slots := self._cache.get(local_today(start))) is None:
            if (np_entry := nordpool_entry(self.hass)) is None:
                return None
            slots = await self._slots_for(np_entry, local_today(start))
        tariffs = self.tariffs(local_today(start))
        billed = per_hour(slots) if tariffs.resolution == RES_HOUR else slots
        market, slot = slot_at(slots, start), slot_at(billed, start)
        if market is None or slot is None:
            return None
        return {"beursprijs": market.market, "inkoopprijs": self.buy(slot), "verkoopprijs": self.sell(slot),
                "leverancier": tariffs.supplier, "afrekening": tariffs.resolution}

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

    def blocks(self, kind: str, hours: int, now: datetime | None = None) -> list[Block]:
        """Alle lopende en komende blokken van deze kleur en duur op volgorde, ook wat nog verwacht wordt.
        De regel staat in blokken.py."""
        now = now or dt_util.utcnow()
        planner = self._planners.get((self.block_rule, self.tariffs().resolution == RES_HOUR, hours))
        if planner is None:
            return []
        out = []
        for b in planner.komend(kind, now.timestamp() / KWARTIER):
            start, end = (dt_util.utc_from_timestamp(q * KWARTIER) for q in (b.begin, b.eind))
            price = round(buy_price(b.prijs, self.tariffs(local_today(start))), 6)
            out.append(Block(start, end, price, b.verwacht))
        return out

    async def async_reset_blocks(self) -> None:
        """Alles vergeten en opnieuw kiezen (zoals bij een eerste start)."""
        self._planners = self._new_planners()
        await self.async_refresh()

    def block(self, kind: str, hours: int, now: datetime | None = None) -> Block | None:
        """Het lopende of eerstvolgende blok dat vastligt: daar stuurt een automation op."""
        return next((b for b in self.blocks(kind, hours, now) if not b.expected), None)

    def buy(self, slot: Slot) -> float:
        return buy_price(slot.market, self.tariffs(local_today(slot.start)))

    def sell(self, slot: Slot) -> float:
        return sell_price(slot.market, self.tariffs(local_today(slot.start)))
