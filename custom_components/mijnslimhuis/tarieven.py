"""Standaardtarieven en leveranciers van mijnslimhuis.nl (stroomtarieven.json).

Mijn Slim Huis zet op de website één JSON-bestand met de energiebelasting per jaar, de
standaardopslagen en de opslagen van de bekendste leveranciers met een dynamisch
contract. De integratie haalt het één keer per dag op en bewaart de laatste versie,
zodat alles ook zonder internet of na een herstart blijft werken. Lukt ophalen nooit,
dan gelden de waarden uit const.py.

Formaat (alle bedragen in EUR per kWh, inclusief btw; alleen de beursprijs is zonder btw):

    {
      "versie": 1,
      "bijgewerkt": "2026-12-13",
      "peildatum": "2026-12-13",          # datum waarop Mijn Slim Huis de tarieven heeft gecontroleerd
      "energiebelasting": {"2026": 0.11085, "2027": 0.1...},
      "netbeheer": {"2027-01-01": {"enexis": {"3x25": 550.16, ...}, ...}},     # EUR per jaar, per ingangsdatum
      "vermindering_energiebelasting": {"2027-01-01": 628.69},                 # idem, per aansluiting
      "energiebelasting_gas": {"2027": 0.74569},                               # EUR per m³, per jaar
      "netbeheer_gas": {"2027-01-01": {"enexis": {"500-4000": 314.19, ...}, ...}},   # EUR per jaar, per m³ per jaar
      "standaard": {"inkoopopslag": 0.02, "terugleveropslag": 0.0, "btw": 21, "btw_teruglevering": true,
                    "resolutie": "uur"},
      "leveranciers": [
        {"id": "voorbeeld", "naam": "Voorbeeld Energie", "inkoopopslag": 0.0218,
         "terugleveropslag": -0.0139, "btw_teruglevering": true, "resolutie": "kwartier",
         "geldig_vanaf": "2026-01-01", "bron": "https://..."}
      ]
    }

"resolutie" is "uur" (de leverancier rekent het uurgemiddelde van de kwartierprijzen) of
"kwartier" (elk kwartier een eigen prijs).

Een leverancier mag vaker voorkomen met een ander "geldig_vanaf": dan geldt de nieuwste
die al is ingegaan. Zo kan een tariefwijziging per 1 januari vooraf klaarstaan. Zet een wijziging altijd zo neer en
laat de oude regel staan: alleen dan kan het stroomcontract van de klant (kosten.py) op die datum meegaan.
Netbeheer: zie netbeheer.py voor wat erin zit en welke netbeheerders en aansluitingen er zijn.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .const import (
    CONF_PRICE_MARKUP,
    CONF_PRICE_MARKUP_SELL,
    CONF_PRICE_RESOLUTION,
    CONF_PRICE_SUPPLIER,
    CONF_PRICE_VAT,
    CONF_PRICE_VAT_SELL,
    DEFAULT_ENERGY_TAX,
    DEFAULT_PRICE_MARKUP,
    DEFAULT_PRICE_MARKUP_SELL,
    DEFAULT_PRICE_RESOLUTION,
    DEFAULT_PRICE_VAT,
    DEFAULT_PRICE_VAT_SELL,
    DOMAIN,
    RES_HOUR,
    RES_QUARTER,
    RES_SUPPLIER,
    STROOMTARIEVEN_URL,
    SUPPLIER_OWN,
)
from .netbeheer import AANSLUITINGEN, GASVERBRUIK, NAMEN

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=15)
STORE_KEY = f"{DOMAIN}.stroomtarieven"


@dataclass(frozen=True)
class Supplier:
    id: str
    naam: str
    inkoopopslag: float
    terugleveropslag: float
    btw_teruglevering: bool
    geldig_vanaf: date | None = None
    bron: str | None = None
    resolutie: str | None = None    # "uur" of "kwartier"; None = onbekend
    vaste_kosten_maand: float | None = None   # vaste leveringskosten, EUR per maand incl. btw; None = onbekend


@dataclass
class Catalog:
    energy_tax: dict[int, float] = field(default_factory=lambda: dict(DEFAULT_ENERGY_TAX))
    defaults: dict[str, Any] = field(default_factory=dict)
    suppliers: list[Supplier] = field(default_factory=list)
    netbeheer: dict[str, dict[str, dict[str, float]]] = field(default_factory=dict)   # datum -> id -> aansluiting
    vermindering: dict[str, float] = field(default_factory=dict)                      # datum -> EUR per jaar
    gas_tax: dict[int, float] = field(default_factory=dict)                           # jaar -> EUR per m³
    gas_netbeheer: dict[str, dict[str, dict[str, float]]] = field(default_factory=dict)   # datum -> id -> verbruik
    bijgewerkt: str | None = None
    peildatum: date | None = None

    def energy_tax_for(self, day: date) -> float:
        """Energiebelasting van dat jaar; ontbreekt het jaar, dan het laatst bekende ervoor."""
        years = sorted(y for y in self.energy_tax if y <= day.year) or sorted(self.energy_tax)
        return self.energy_tax[years[-1]] if years else 0.0

    def supplier(self, supplier_id: str | None, day: date) -> Supplier | None:
        valid = [
            s for s in self.suppliers
            if s.id == supplier_id and (s.geldig_vanaf is None or s.geldig_vanaf <= day)
        ]
        return max(valid, key=lambda s: s.geldig_vanaf or date.min) if valid else None

    def choices(self) -> dict[str, str]:
        """id -> naam, één keer per leverancier, op naam gesorteerd."""
        names: dict[str, str] = {}
        for s in self.suppliers:
            names.setdefault(s.id, s.naam)
        return dict(sorted(names.items(), key=lambda kv: kv[1].lower()))

    def default(self, key: str, fallback: Any) -> Any:
        value = self.defaults.get(key)
        return fallback if value is None else value


def _num(value: Any) -> float | None:
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return None


def _resolution(value: Any) -> str | None:
    return value if value in (RES_HOUR, RES_QUARTER) else None


def _per_datum(raw: Any) -> dict[str, Any]:
    uit = {}
    for datum, waarde in raw.items() if isinstance(raw, dict) else ():
        try:
            uit[date.fromisoformat(datum).isoformat()] = waarde
        except (TypeError, ValueError):
            continue
    return uit


def _netbeheer(raw: Any, soorten: tuple[str, ...] = AANSLUITINGEN) -> dict[str, dict[str, dict[str, float]]]:
    """Alleen netbeheerders en aansluitingen die we kennen, met een bedrag dat kan kloppen."""
    uit: dict[str, dict[str, dict[str, float]]] = {}
    for datum, lijst in _per_datum(raw).items():
        for i, t in lijst.items() if isinstance(lijst, dict) else ():
            goed = {a: v for a in soorten if isinstance(t, dict) and (v := _num(t.get(a))) is not None and 0 < v < 12000}
            if i in NAMEN and goed:
                uit.setdefault(datum, {})[i] = goed
    return uit


def parse_catalog(raw: Any) -> Catalog:
    """Leest stroomtarieven.json; onbruikbare delen worden overgeslagen, nooit een fout."""
    cat = Catalog()
    if not isinstance(raw, dict):
        return cat
    for year, value in (raw.get("energiebelasting") or {}).items():
        if (v := _num(value)) is not None and str(year).isdigit():
            cat.energy_tax[int(year)] = v
    cat.netbeheer = _netbeheer(raw.get("netbeheer"))
    cat.gas_netbeheer = _netbeheer(raw.get("netbeheer_gas"), GASVERBRUIK)
    gas = raw.get("energiebelasting_gas")
    cat.gas_tax = {int(j): v for j, w in (gas.items() if isinstance(gas, dict) else ())
                   if str(j).isdigit() and (v := _num(w)) is not None and 0 <= v < 5}
    cat.vermindering = {d: v for d, w in _per_datum(raw.get("vermindering_energiebelasting")).items()
                        if (v := _num(w)) is not None and 0 <= v < 5000}
    std = raw.get("standaard") or {}
    if isinstance(std, dict):
        for key in ("inkoopopslag", "terugleveropslag", "btw"):
            if (v := _num(std.get(key))) is not None:
                cat.defaults[key] = v
        if isinstance(std.get("btw_teruglevering"), bool):
            cat.defaults["btw_teruglevering"] = std["btw_teruglevering"]
        if (res := _resolution(std.get("resolutie"))) is not None:
            cat.defaults["resolutie"] = res
    for e in raw.get("leveranciers") or []:
        if not isinstance(e, dict) or not e.get("id") or not e.get("naam"):
            continue
        buy = _num(e.get("inkoopopslag"))
        if buy is None:
            continue
        try:
            since = date.fromisoformat(e["geldig_vanaf"]) if e.get("geldig_vanaf") else None
        except (TypeError, ValueError):
            continue
        cat.suppliers.append(Supplier(
            id=str(e["id"]), naam=str(e["naam"]), inkoopopslag=buy,
            terugleveropslag=_num(e.get("terugleveropslag")) or 0.0,
            btw_teruglevering=bool(e.get("btw_teruglevering", True)),
            geldig_vanaf=since, bron=e.get("bron"), resolutie=_resolution(e.get("resolutie")),
            vaste_kosten_maand=_num(e.get("vaste_kosten_maand")),
        ))
    cat.bijgewerkt = raw.get("bijgewerkt")
    try:
        cat.peildatum = date.fromisoformat(str(raw["peildatum"])) if raw.get("peildatum") else None
    except ValueError:
        cat.peildatum = None
    return cat


class CatalogManager:
    """Houdt stroomtarieven.json bij: bewaard in .storage, één keer per dag ververst."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, STORE_KEY)
        self._raw: dict[str, Any] | None = None
        self.catalog = Catalog()
        self.fetched: date | None = None

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if stored and isinstance(stored.get("data"), dict):
            self._raw = stored["data"]
            self.catalog = parse_catalog(self._raw)

    async def async_refresh(self, today: date, force: bool = False) -> bool:
        """Haal het bestand opnieuw op (hooguit één keer per dag, tenzij force); True als het lukte."""
        if self.fetched == today and not force:
            return True
        try:
            async with async_get_clientsession(self.hass).get(
                STROOMTARIEVEN_URL, timeout=_TIMEOUT, headers={"User-Agent": "MijnSlimHuis/1.0"}
            ) as r:
                r.raise_for_status()
                raw = await r.json(content_type=None)
        except Exception as err:  # noqa: BLE001 - best effort: dan gelden de bewaarde waarden
            _LOGGER.debug("stroomtarieven.json niet op te halen: %s", err)
            return False
        if not isinstance(raw, dict):
            return False
        self.fetched = today
        if raw != self._raw:
            self._raw = raw
            self.catalog = parse_catalog(raw)
            await self._store.async_save({"data": raw})
        return True


@dataclass(frozen=True)
class Tariffs:
    """Alles wat nodig is om van beursprijs naar eindprijs te gaan (opslagen en energiebelasting in EUR/kWh incl. btw)."""

    markup_buy: float
    markup_sell: float
    energy_tax: float
    vat: float
    vat_sell: bool
    supplier: str | None   # naam, of None bij zelf ingevuld
    resolution: str = RES_QUARTER   # "uur": uurgemiddelde van de beursprijs, "kwartier": per kwartier


def catalog_values(catalog: Catalog, supplier_id: str | None, day: date) -> dict[str, Any]:
    """Opslagen en btw-keuze van de leverancier (of de standaard), als opties om in te vullen."""
    s = catalog.supplier(supplier_id, day) if supplier_id and supplier_id != SUPPLIER_OWN else None
    if s:
        return {CONF_PRICE_MARKUP: s.inkoopopslag, CONF_PRICE_MARKUP_SELL: s.terugleveropslag,
                CONF_PRICE_VAT_SELL: s.btw_teruglevering}
    return {
        CONF_PRICE_MARKUP: catalog.default("inkoopopslag", DEFAULT_PRICE_MARKUP),
        CONF_PRICE_MARKUP_SELL: catalog.default("terugleveropslag", DEFAULT_PRICE_MARKUP_SELL),
        CONF_PRICE_VAT_SELL: catalog.default("btw_teruglevering", DEFAULT_PRICE_VAT_SELL),
    }


def supplier_resolution(catalog: Catalog, supplier_id: str | None, day: date) -> str:
    """Uur of kwartier zoals de leverancier afrekent (veld resolutie), anders de standaard."""
    s = catalog.supplier(supplier_id, day) if supplier_id and supplier_id != SUPPLIER_OWN else None
    return (s.resolutie if s else None) or catalog.default("resolutie", DEFAULT_PRICE_RESOLUTION)


def resolve(options: dict[str, Any], catalog: Catalog, day: date) -> Tariffs:
    """Tarieven voor die dag. Wat de klant heeft ingevuld (of de knop/keuze heeft overgenomen)
    gaat voor; ontbreekt een waarde, dan die van de gekozen leverancier, anders de standaard."""
    vat = float(options.get(CONF_PRICE_VAT, catalog.default("btw", DEFAULT_PRICE_VAT)))
    tax = catalog.energy_tax_for(day)
    chosen = options.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
    s = catalog.supplier(chosen, day) if chosen != SUPPLIER_OWN else None
    res = options.get(CONF_PRICE_RESOLUTION, RES_SUPPLIER)
    if res not in (RES_HOUR, RES_QUARTER):            # oude keuze "leverancier" of nog niets: volgens de leverancier
        res = supplier_resolution(catalog, chosen, day)
    base = catalog_values(catalog, chosen, day)
    v = {k: options.get(k, base[k]) for k in base}
    name = s.naam if s else (catalog.choices().get(chosen) if chosen != SUPPLIER_OWN else None)
    return Tariffs(
        markup_buy=float(v[CONF_PRICE_MARKUP]),
        markup_sell=float(v[CONF_PRICE_MARKUP_SELL]),
        energy_tax=tax,
        vat=vat,
        vat_sell=bool(v[CONF_PRICE_VAT_SELL]),
        supplier=name,
        resolution=res,
    )


def buy_price(market: float, t: Tariffs) -> float:
    """Wat de klant per kWh betaalt (EUR, incl. btw): btw over de beursprijs, opslagen zijn al incl. btw."""
    return round(market * (1 + t.vat / 100) + t.markup_buy + t.energy_tax, 5)


def sell_price(market: float, t: Tariffs) -> float:
    """Wat de klant per teruggeleverde kWh krijgt (EUR); zonder salderen, zonder energiebelasting.
    Btw alleen over de beursprijs, en alleen als de leverancier die betaalt."""
    return round(market * ((1 + t.vat / 100) if t.vat_sell else 1) + t.markup_sell, 5)
