"""Stroomcontracten van de bewoner, per ingangsdatum: alles wat nodig is om de kosten te laten zien.

Alleen als Kosten aan staat; de stroomprijs volgt dan ook het contract. Wie alleen de stroomprijs van nu wil zien, vult
leverancier en opslagen in bij de stroomprijzen, zonder datum (opties, zie prices.py). Die twee staan los van elkaar:
elk bewaart zijn eigen bedragen, ook als het andere aan staat.

Een nieuw tarief of een overstap is een nieuwe regel, dus eerdere dagen veranderen niet mee. Er zijn twee soorten:

- vast: vast of variabel tarief, met door de klant ingevulde prijzen per kWh (enkel, of normaal en dal);
- dynamisch: de beursprijs met de opslagen van de leverancier. De bewoner kiest zijn leverancier uit
  stroomtarieven.json en krijgt diens bedragen; aanpassen kan altijd.

Twee gebruikers: de stroomprijzen van nu en morgen (prices.py) en het dashboard Kosten (kosten.py).

In het contract staat alleen wat de leverancier bepaalt. Wat voor elke leverancier gelijk is, staat apart (Overig). De
bewoner kiest alleen zijn netbeheerder en vanaf wanneer (een nieuwe regel is een verhuizing). De bedragen van elk jaar
komen vanzelf uit netbeheer.py, net als de belasting: die is nergens aan te passen (besluit Johan 29-12-2026).
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_TARIFFS, CONF_COSTS, CONF_DYNAMIC_PRICE, CONF_PRICE_AUTO, CONF_PRICE_FILLED, CONF_PRICE_MARKUP, CONF_PRICE_MARKUP_SELL,
    CONF_PRICE_RESOLUTION, CONF_PRICE_SUPPLIER, CONF_PRICE_VAT, CONF_PRICE_VAT_SELL, DEFAULT_ENERGY_TAX, DEFAULT_GAS_TAX,
    DEFAULT_PRICE_VAT,
    DOMAIN, RES_HOUR, RES_QUARTER, SUPPLIER_OWN)
from .netbeheer import AANSLUITINGEN, GASVERBRUIK, NAMEN, VERMINDERING, Tarieven
from .tarieven import Catalog, CatalogManager, Supplier, Tariffs, resolve, supplier_resolution

_LOGGER = logging.getLogger(__name__)

VAST, DYNAMISCH = "vast", "dynamisch"
MAX_CONTRACTEN = 100


def als_datum(waarde: Any) -> str:
    try:
        return date.fromisoformat(waarde).isoformat()
    except (TypeError, ValueError) as err:
        raise vol.Invalid("geen datum") from err


def _bedrag(laag: float, hoog: float) -> Any:
    return vol.All(vol.Coerce(float), vol.Range(min=laag, max=hoog))


_KWH = _bedrag(-2, 5)
_MAAND = vol.Any(None, _bedrag(0, 1000))
CONTRACT = vol.Schema({
    vol.Required("vanaf"): als_datum,
    vol.Required("soort"): vol.In([VAST, DYNAMISCH]),
    vol.Optional("naam", default=""): vol.All(str, vol.Length(max=60)),
    # EUR/kWh, incl. btw en zonder energiebelasting; bij twee tarieven: normaal
    vol.Optional("inkoop", default=None): vol.Any(None, _KWH),
    vol.Optional("inkoop_dal", default=None): vol.Any(None, _KWH),          # None = enkeltarief
    vol.Optional("verkoop", default=None): vol.Any(None, _KWH),             # vergoeding, EUR/kWh
    vol.Optional("verkoop_dal", default=None): vol.Any(None, _KWH),         # None = gelijk aan verkoop
    vol.Optional("verkoopkosten", default=None): vol.Any(None, _bedrag(0, 5)),   # terugleverkosten, EUR/kWh
    vol.Optional("vast_maand", default=None): _MAAND,                       # vaste leveringskosten
    # alleen dynamisch; opslagen in EUR/kWh incl. btw en zonder energiebelasting, leeg = de prijs die bewaard is
    vol.Optional("leverancier", default=None): vol.Any(None, vol.All(str, vol.Length(min=1, max=60))),   # id in de lijst
    vol.Optional("opslag_inkoop", default=None): vol.Any(None, _bedrag(-1, 1)),
    vol.Optional("opslag_verkoop", default=None): vol.Any(None, _bedrag(-1, 1)),
    vol.Optional("btw_verkoop", default=None): vol.Any(None, bool),         # btw ook over de beursprijs bij verkoop
    vol.Optional("afrekening", default=None): vol.Any(None, vol.In([RES_HOUR, RES_QUARTER])),
    vol.Optional("btw", default=None): vol.Any(None, _bedrag(0, 100)),      # procent; None = het gewone tarief
    vol.Optional("lijst", default=None): vol.Any(None, dict),               # wat de lijst zei, zie volg()
})
_DYNAMISCH = ("leverancier", "opslag_inkoop", "opslag_verkoop", "btw_verkoop", "afrekening", "btw", "lijst")
NETBEHEER = vol.Schema({
    vol.Required("vanaf"): als_datum,
    vol.Optional("netbeheerder", default=None): vol.Any(None, vol.In(NAMEN)),
    vol.Optional("aansluiting", default="3x25"): vol.In(AANSLUITINGEN),
    vol.Optional("netbeheer_maand", default=None): _MAAND,                  # ooit zelf ingevuld, zie met_netbeheerder()
}, extra=vol.REMOVE_EXTRA)                                                  # t/m 0.23.35-beta.6 ook een eigen belastingkorting


GAS = vol.Schema({
    vol.Required("vanaf"): als_datum,
    vol.Optional("naam", default=""): vol.All(str, vol.Length(max=60)),
    vol.Required("prijs", msg="Vul de gasprijs in."): _bedrag(0, 10),       # EUR/m³, incl. btw en zonder energiebelasting
    vol.Optional("vast_maand", default=None): _MAAND,                       # vaste leveringskosten
    vol.Optional("verbruik", default="500-4000"): vol.In(GASVERBRUIK),
    vol.Optional("netbeheerder", default=None): vol.Any(None, vol.In(NAMEN)),   # None = dezelfde als voor stroom
}, extra=vol.REMOVE_EXTRA)


def controleer_gas(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(g.get("prijs") is None for g in lijst):
        raise vol.Invalid("Vul de gasprijs in.")
    uit = sorted((GAS(g) for g in lijst), key=lambda g: g["vanaf"])
    if len({g["vanaf"] for g in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee gasprijzen met dezelfde ingangsdatum.")
    return uit


def controleer(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Op volgorde van ingangsdatum. Gooit vol.Invalid als er iets niet klopt."""
    uit = sorted((CONTRACT(c) for c in lijst), key=lambda c: c["vanaf"])
    if len({c["vanaf"] for c in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee contracten met dezelfde ingangsdatum.")
    if any(c["soort"] == VAST and c["inkoop"] is None for c in uit):
        raise vol.Invalid("Vul de inkoopprijs per kWh in.")
    return [{**c, **dict.fromkeys(_DYNAMISCH)} if c["soort"] == VAST else c for c in uit]


# Zolang de bewoner niets koos: Enexis, want het werkgebied is Brabant (Johan, 29-12-2026)
STANDAARD = {"netbeheerder": "enexis", "aansluiting": "3x25"}


def standaard_netbeheer() -> list[dict[str, Any]]:
    return [NETBEHEER({"vanaf": min(VERMINDERING), **STANDAARD})]


def controleer_netbeheer(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    uit = sorted((NETBEHEER(n) for n in lijst), key=lambda n: n["vanaf"])
    if len({n["vanaf"] for n in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee regels met dezelfde ingangsdatum.")
    for n in uit:
        if n["netbeheerder"]:
            n["netbeheer_maand"] = None
        elif n["netbeheer_maand"] is None:
            raise vol.Invalid("Kies je netbeheerder.")
    # een regel die niets verandert, is er geen
    return [n for i, n in enumerate(uit) if not i or {**n, "vanaf": ""} != {**uit[i - 1], "vanaf": ""}]


def met_netbeheerder(lijst: list[dict[str, Any]], tarieven: Tarieven) -> list[dict[str, Any]]:
    """Vroeger kon je zelf een bedrag invullen. Hoort het bij een netbeheerder, dan zetten we die neer, zodat de bedragen
    van elk jaar vanzelf komen. Past het nergens bij, dan blijft het staan tot de bewoner zijn netbeheerder kiest."""
    uit = []
    for n in lijst:
        if not n.get("netbeheerder"):
            bedrag = n.get("netbeheer_maand")
            wie = STANDAARD if bedrag is None else tarieven.herken(float(bedrag), STANDAARD["netbeheerder"])
            n = {**n, **(wie or {})}
        uit.append(n)
    return controleer_netbeheer(uit)


class Overig:
    """Wat niet van de leverancier afhangt, per dag. lijst: wat de bewoner invulde (NETBEHEER)."""

    def __init__(self, lijst: list[dict[str, Any]] | None = None, belasting: dict[int, float] | None = None,
                 tarieven: Tarieven | None = None, btw: float = DEFAULT_PRICE_VAT,
                 gasbelasting: dict[int, float] | None = None) -> None:
        self.lijst, self.belasting = lijst or [], belasting or DEFAULT_ENERGY_TAX
        self.tarieven, self.btw = tarieven or Tarieven(), btw
        self._gasbelasting = gasbelasting or DEFAULT_GAS_TAX

    def netbeheer(self, dag: date) -> float | None:
        """EUR per maand; None als het niet is ingevuld."""
        n = contract_op(self.lijst, dag)
        if n is None or not n["netbeheerder"]:
            return n and n["netbeheer_maand"]
        return self.tarieven.netbeheer_maand(n["netbeheerder"], n["aansluiting"], dag)

    def vermindering(self, dag: date) -> float:
        return self.tarieven.vermindering_maand(dag)

    def energiebelasting(self, jaar: int) -> float:
        """EUR per kWh; ontbreekt het jaar, dan het laatst bekende ervoor."""
        return self._jaar(self.belasting, jaar)

    def gasbelasting(self, jaar: int) -> float:
        """EUR per m³."""
        return self._jaar(self._gasbelasting, jaar)

    @staticmethod
    def _jaar(per_jaar: dict[int, float], jaar: int) -> float:
        return per_jaar[max((j for j in per_jaar if j <= jaar), default=min(per_jaar))]

    def gas_netbeheer(self, g: dict[str, Any], dag: date) -> float:
        """EUR per maand. Zonder eigen keuze de netbeheerder van de stroom."""
        stroom = contract_op(self.lijst, dag) or {}
        wie = g["netbeheerder"] or stroom.get("netbeheerder") or STANDAARD["netbeheerder"]
        return self.tarieven.gas_maand(wie, g["verbruik"], dag)


def zet_om(lijst: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """T/m 0.23.34 stonden netbeheerkosten en vermindering in het contract, en zat de energiebelasting in de vaste
    prijs per kWh. Geeft de contracten en de lijst voor Overig, met dezelfde datums en netbeheerkosten. De vermindering
    is voortaan altijd het bedrag van de overheid."""
    oud, contracten, overig = sorted(lijst, key=lambda c: str(c.get("vanaf"))), [], []
    vast = Overig()
    for c in oud:
        n = {k: v for k, v in c.items() if k not in ("netbeheer_maand", "vermindering_maand", "vermindering_jaar")}
        dag = date.fromisoformat(als_datum(c.get("vanaf")))
        if n.get("soort") == VAST:
            for k in ("inkoop", "inkoop_dal"):
                if n.get(k) is not None:
                    n[k] = round(float(n[k]) - vast.energiebelasting(dag.year), 6)
        contracten.append(n)
        if c.get("netbeheer_maand") is not None:
            overig.append({"vanaf": n["vanaf"], "netbeheer_maand": c["netbeheer_maand"]})
    contracten = controleer(contracten)
    # een contract dat er alleen was om een nieuw bedrag voor netbeheer of belasting, is niet meer nodig
    samen = [c for i, c in enumerate(contracten) if not i or {**c, "vanaf": ""} != {**contracten[i - 1], "vanaf": ""}]
    return samen, met_netbeheerder(overig, vast.tarieven) or standaard_netbeheer()


def contract_op(contracten: list[dict[str, Any]], dag: date) -> dict[str, Any] | None:
    i = bisect_right([c["vanaf"] for c in contracten], dag.isoformat())
    return contracten[i - 1] if i else None


# ---- leverancier uit stroomtarieven.json ----
# deze velden vult de lijst in; wat de bewoner aanpast, volgt de lijst niet meer
VAN_LIJST = ("opslag_inkoop", "opslag_verkoop", "btw_verkoop", "afrekening", "vast_maand")
OPTIES = {"opslag_inkoop": CONF_PRICE_MARKUP, "opslag_verkoop": CONF_PRICE_MARKUP_SELL, "btw_verkoop": CONF_PRICE_VAT_SELL,
          "afrekening": CONF_PRICE_RESOLUTION, "btw": CONF_PRICE_VAT}


def _vanaf(s: Supplier) -> str:
    return s.geldig_vanaf.isoformat() if s.geldig_vanaf else ""


def _regels(cat: Catalog, leverancier: str | None) -> list[Supplier]:
    """Alle tarieven van deze leverancier, oudste eerst."""
    return sorted((s for s in cat.suppliers if s.id == leverancier), key=_vanaf)


def _bedragen(cat: Catalog, s: Supplier) -> dict[str, Any]:
    return dict(zip(VAN_LIJST, (s.inkoopopslag, s.terugleveropslag, s.btw_teruglevering,
                                s.resolutie or supplier_resolution(cat, None, date.max), s.vaste_kosten_maand), strict=True))


def uit_lijst(cat: Catalog, leverancier: str | None, dag: str) -> dict[str, Any] | None:
    """Wat de lijst op die dag zegt, met de datum van die regel ("op"); vóór de eerste datum de eerste regel."""
    if not (regels := _regels(cat, leverancier)):
        return None
    s = next((s for s in reversed(regels) if _vanaf(s) <= dag), regels[0])
    return {"op": _vanaf(s), **_bedragen(cat, s)}


def volg(contracten: list[dict[str, Any]], cat: Catalog, vandaag: date) -> list[dict[str, Any]]:
    """Nieuwe tarieven overnemen: elk nieuw tarief wordt een nieuwe regel op zijn ingangsdatum, een dag vooraf (dan zijn
    de prijzen van morgen al goed). Alleen bedragen die gelijk waren aan de lijst gaan mee.

    "lijst" in het contract onthoudt wat de lijst zei. Ook de oude regel onthoudt het nieuwe: haalt de bewoner de nieuwe
    regel weg, dan komt hij niet terug."""
    nu, morgen = vandaag.isoformat(), (vandaag + timedelta(days=1)).isoformat()
    geldt, uit = contract_op(contracten, vandaag), []
    for i, c in enumerate(contracten):
        volgende = contracten[i + 1]["vanaf"] if i + 1 < len(contracten) else "9999"
        if c["lijst"] and (c is geldt or c["vanaf"] > nu):

            def stap(lijst: dict[str, Any], dag: str) -> None:
                nonlocal c
                anders = {k: lijst[k] for k in VAN_LIJST if c[k] == c["lijst"].get(k) and lijst[k] not in (None, c[k])}
                c = {**c, "lijst": lijst}
                if anders and dag > c["vanaf"]:
                    uit.append(c)
                    c = {**c, "vanaf": dag}
                c = {**c, **anders}

            for s in _regels(cat, c["leverancier"]):
                if max(c["vanaf"], c["lijst"]["op"]) < _vanaf(s) <= morgen and _vanaf(s) < volgende:
                    stap({"op": _vanaf(s), **_bedragen(cat, s)}, _vanaf(s))
            dag = max(c["vanaf"], nu)
            nieuw = uit_lijst(cat, c["leverancier"], dag)       # zelfde regel, ander bedrag: geldt vanaf vandaag
            if nieuw and nieuw != c["lijst"] and nieuw["op"] == c["lijst"]["op"]:
                stap(nieuw, dag)
        uit.append(c)
    return uit


def _op_naam(cat: Catalog, naam: str) -> str | None:
    """Leverancier bij een zelf getypte naam: "zonneplan", "Zonneplan BV" en "ANWB", als het er maar één kan zijn."""
    naam = naam.strip().casefold()
    past = [i for i, n in cat.choices().items() if len(naam) > 3 and (naam in n.casefold() or n.casefold() in naam)]
    return past[0] if len(past) == 1 else None


def _opties_gevuld(opties: dict[str, Any]) -> bool:
    return opties.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN) != SUPPLIER_OWN or any(
        k in opties for k in (CONF_PRICE_MARKUP, CONF_PRICE_MARKUP_SELL, CONF_PRICE_VAT_SELL))


def met_opslagen(contracten: list[dict[str, Any]], opties: dict[str, Any], cat: Catalog, vandaag: date) -> list[dict[str, Any]]:
    """T/m 0.23.35-beta.3 stonden leverancier en opslagen bij Stroomprijzen, zonder datum. Zet ze bij het bijwerken
    één keer in het dynamische contract dat nu geldt, want met Kosten aan rekent de stroomprijs daarmee.

    Een contract bij een andere leverancier (een overstap die al klaarstaat) krijgt de bedragen van die leverancier.
    Contracten die voorbij zijn blijven leeg: daar geldt de prijs die bij elk kwartier bewaard is."""
    opties, gevuld = dict(opties), _opties_gevuld(opties)
    gekozen = opties.get(CONF_PRICE_SUPPLIER, SUPPLIER_OWN)
    if gekozen != SUPPLIER_OWN and not opties.get(CONF_PRICE_FILLED):     # heel oud: opslagen nog niet overgenomen
        for k in (CONF_PRICE_MARKUP, CONF_PRICE_MARKUP_SELL, CONF_PRICE_VAT_SELL):
            opties.pop(k, None)
    lev = gekozen if gekozen in cat.choices() else None
    t, geldt, uit = resolve(opties, cat, vandaag), contract_op(contracten, vandaag), []
    for c in contracten:
        if c["soort"] == DYNAMISCH and c["opslag_inkoop"] is None and (c is geldt or c["vanaf"] > vandaag.isoformat()):
            eigen = _op_naam(cat, c["naam"]) if c["naam"].strip() else lev
            lijst = uit_lijst(cat, eigen, c["vanaf"])
            # eigen opslagen horen bij het contract van nu, die van een gekozen leverancier alleen bij die leverancier
            if lijst and (not gevuld or (gekozen != SUPPLIER_OWN or c is not geldt) and eigen != lev):
                nieuw = {k: lijst[k] for k in VAN_LIJST if k != "vast_maand"}
            else:
                nieuw = {"opslag_inkoop": t.markup_buy, "opslag_verkoop": t.markup_sell, "btw_verkoop": t.vat_sell,
                         "afrekening": t.resolution}
            btw = None if t.vat == cat.default("btw", DEFAULT_PRICE_VAT) else t.vat
            c = {**c, **nieuw, "btw": btw, "leverancier": eigen, "naam": cat.choices().get(eigen, c["naam"]), "lijst": lijst}
        uit.append(c)
    return uit


class Contracten:
    """Bewaart de contracten en netbeheer, en houdt de tarieven bij."""

    def __init__(self, hass: HomeAssistant, entry: Any, catalogus: CatalogManager) -> None:
        self.hass, self.entry, self.catalogus = hass, entry, catalogus
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.contracten")
        self.contracten: list[dict[str, Any]] = []
        self.netbeheer: list[dict[str, Any]] = []
        self.gas: list[dict[str, Any]] = []              # gasprijs per ingangsdatum; leeg = gas telt niet mee
        # wat we van mijnslimhuis.nl overnamen; blijft staan, want eerdere kosten worden ermee berekend
        self._tarieven: dict[str, Any] = {}
        self._opslagen = False                           # bewaard door beta.4: opslagen staan alleen in het contract
        self._los = False                                # beide delen hebben hun eigen bedragen (omzetten is klaar)
        self._leesbaar = True                            # onleesbaar: dan niet uit onszelf eroverheen schrijven
        self.gewijzigd: Callable[[], None] | None = None  # de stroomprijzen rekenen dan meteen opnieuw

    async def async_load(self) -> None:
        await self.catalogus.async_load()
        data = await self._store.async_load()
        if not data:
            self.netbeheer = standaard_netbeheer()
        else:
            try:
                if "netbeheer" not in data:              # t/m 0.23.34
                    await self._schrijf(*zet_om(data.get("contracten", [])))
                else:
                    self._tarieven, self._opslagen = data.get("tarieven") or {}, bool(data.get("opslagen"))
                    self._los = bool(data.get("los"))
                    netbeheer = met_netbeheerder(data.get("netbeheer", []), self.overig.tarieven)
                    gas = controleer_gas(data.get("gas", []))
                    self.contracten, self.netbeheer, self.gas = controleer(data.get("contracten", [])), netbeheer, gas
            except (vol.Invalid, TypeError, ValueError) as err:   # bv. bewaard door een nieuwere versie
                self._leesbaar = False
                _LOGGER.warning("De bewaarde stroomcontracten zijn onleesbaar: %s", err)
        await self._maak_los()

    @property
    def eenvoudig(self) -> bool:
        """Kosten uit: de stroomprijs rekent met de opties. Kosten aan: met het contract."""
        return not self.entry.options.get(CONF_COSTS)

    async def _maak_los(self) -> None:
        """Eén keer na het bijwerken: zorg dat de stroomprijzen én het contract hun bedragen hebben. Daarna nemen ze
        niets meer van elkaar over."""
        cat, opties, vandaag = self.catalogus.catalog, self.entry.options, dt_util.now().date()
        if self._los or not self._leesbaar:
            return
        contracten = self.contracten
        if self._opslagen:                               # 0.23.35-beta.4
            if (c := self._dynamisch(vandaag)) is not None and c["opslag_inkoop"] is not None:
                t, auto = self._tarief(c, vandaag), dict(opties.get(CONF_PRICE_AUTO) or {})
                if c["lijst"]:                           # zo blijven nieuwe tarieven ook daar vanzelf ingaan
                    auto[c["leverancier"]] = {OPTIES[k]: c["lijst"][k] for k in ("opslag_inkoop", "opslag_verkoop", "btw_verkoop")}
                self.hass.config_entries.async_update_entry(self.entry, options={
                    **opties, CONF_PRICE_SUPPLIER: c["leverancier"] or SUPPLIER_OWN, CONF_PRICE_MARKUP: t.markup_buy,
                    CONF_PRICE_MARKUP_SELL: t.markup_sell, CONF_PRICE_VAT_SELL: t.vat_sell, CONF_PRICE_VAT: t.vat,
                    CONF_PRICE_RESOLUTION: t.resolution, CONF_PRICE_FILLED: True, CONF_PRICE_AUTO: auto})
        elif any(c["soort"] == DYNAMISCH for c in contracten):
            if not cat.suppliers:                        # wacht op de lijst; tot dan gelden de opties
                return
            contracten = controleer(met_opslagen(contracten, opties, cat, vandaag))
        self._los = True
        if contracten:
            await self._schrijf(contracten, self.netbeheer)

    async def async_bewaar(self, lijst: list[dict[str, Any]]) -> None:
        """Zoals ingevuld op Systeem. Onthoudt per contract wat de lijst zegt, zodat nieuwe tarieven mee kunnen."""
        cat, uit = self.catalogus.catalog, []
        for c in controleer(lijst):
            oud = next((o for o in self.contracten if o["vanaf"] == c["vanaf"] and o["leverancier"] == c["leverancier"]), None)
            nu = uit_lijst(cat, c["leverancier"], c["vanaf"])
            bekend = oud and oud["lijst"]
            # een regel die de bewoner weghaalde mag niet terugkomen
            c["lijst"] = bekend if bekend and (nu is None or bekend["op"] > nu["op"]) else nu
            c["naam"] = cat.choices().get(c["leverancier"], c["naam"])
            uit.append(c)
        await self._schrijf(uit, self.netbeheer)

    async def async_bewaar_netbeheer(self, lijst: list[dict[str, Any]]) -> None:
        await self._schrijf(self.contracten, controleer_netbeheer(lijst))

    async def async_bewaar_gas(self, lijst: list[dict[str, Any]]) -> None:
        self.gas = controleer_gas(lijst)
        await self._schrijf(self.contracten, self.netbeheer)

    async def _schrijf(self, contracten: list[dict[str, Any]], netbeheer: list[dict[str, Any]]) -> None:
        self.contracten, self.netbeheer, self._leesbaar = contracten, netbeheer, True
        await self._store.async_save({"contracten": contracten, "netbeheer": netbeheer, "gas": self.gas,
                                      "tarieven": self._tarieven, "opslagen": self._opslagen, "los": self._los})
        if self.gewijzigd is not None:
            self.gewijzigd()

    @property
    def overig(self) -> Overig:
        t = self._tarieven
        return Overig(self.netbeheer, {**DEFAULT_ENERGY_TAX, **{int(j): b for j, b in t.get("belasting", {}).items()}},
                      Tarieven(t.get("netbeheer"), t.get("vermindering"), t.get("gas_netbeheer")),
                      float(self.catalogus.catalog.default("btw", DEFAULT_PRICE_VAT)),
                      {**DEFAULT_GAS_TAX, **{int(j): b for j, b in t.get("gasbelasting", {}).items()}})

    def _dynamisch(self, dag: date) -> dict[str, Any] | None:
        """Het dynamische contract van die dag, anders het eerstvolgende of het vorige."""
        c = contract_op(self.contracten, dag)
        if c is None or c["soort"] != DYNAMISCH:
            dyn = [x for x in self.contracten if x["soort"] == DYNAMISCH]
            c = next((x for x in dyn if x["vanaf"] > dag.isoformat()), dyn[-1] if dyn else None)
        return c

    def _tarief(self, c: dict[str, Any], dag: date) -> Tariffs:
        opties = {optie: c[k] for k, optie in OPTIES.items() if c[k] is not None}
        t = resolve({**opties, CONF_PRICE_SUPPLIER: c["leverancier"] or SUPPLIER_OWN}, self.catalogus.catalog, dag)
        return replace(t, supplier=t.supplier or c["naam"] or None)

    def tariffs(self, dag: date) -> Tariffs:
        """Opslagen voor de stroomprijs van die dag: uit het contract als Kosten aan staat, anders uit de opties. Ook
        uit de opties zolang er met Kosten aan nog geen dynamisch contract is ingevuld."""
        c = None if self.eenvoudig else self._dynamisch(dag)
        if c is None or (not self._los and c["opslag_inkoop"] is None):
            return resolve(dict(self.entry.options), self.catalogus.catalog, dag)
        return self._tarief(c, dag)

    def async_start(self) -> None:
        """Nieuwe tarieven van mijnslimhuis.nl, ook zonder dynamische stroomprijzen (die halen ze zelf al op)."""
        if not self.entry.options.get(CONF_COSTS) or self.entry.options.get(CONF_DYNAMIC_PRICE):
            return

        async def werk_bij(_nu: datetime | None = None) -> None:
            await self.async_werk_bij()

        self.entry.async_on_unload(async_track_time_interval(self.hass, werk_bij, timedelta(hours=1)))
        self.entry.async_create_background_task(self.hass, werk_bij(), "mijnslimhuis_tarieven")

    async def async_werk_bij(self) -> None:
        """Lijst ophalen (hooguit één keer per dag). Netbeheer en belasting gaan altijd vanzelf; nieuwe tarieven van de
        leverancier alleen als de bewoner dat aan heeft staan."""
        vandaag = dt_util.now().date()
        await self.catalogus.async_refresh(vandaag)
        await self._maak_los()
        if not self._leesbaar:
            return
        cat, t = self.catalogus.catalog, self._tarieven

        def samen(oud: dict[str, Any], erbij: dict[str, Any]) -> dict[str, Any]:
            uit = {d: dict(lijst) for d, lijst in oud.items()}
            for d, lijst in erbij.items():
                for i, bedragen in lijst.items():
                    uit.setdefault(d, {})[i] = {**uit.get(d, {}).get(i, {}), **bedragen}
            return uit

        nieuw = {"netbeheer": samen(t.get("netbeheer", {}), cat.netbeheer),
                 "gas_netbeheer": samen(t.get("gas_netbeheer", {}), cat.gas_netbeheer),
                 "gasbelasting": {**t.get("gasbelasting", {}), **{str(j): b for j, b in cat.gas_tax.items()}},
                 "vermindering": {**t.get("vermindering", {}), **cat.vermindering},
                 "belasting": {**t.get("belasting", {}), **{str(j): b for j, b in cat.energy_tax.items()}}}
        contracten = volg(self.contracten, cat, vandaag) if self.entry.options.get(CONF_AUTO_TARIFFS, True) else self.contracten
        if nieuw != t or contracten != self.contracten:
            self._tarieven = nieuw
            await self._schrijf(contracten, self.netbeheer)

    def bekend(self) -> dict[str, Any]:
        """Voor het formulier: tarieven per netbeheerder (EUR per maand, per ingangsdatum) en de belasting per jaar."""
        overig = self.overig
        t = overig.tarieven
        return {
            "netbeheerders": [{"id": i, "naam": naam, "tarieven": {
                a: [[d, b / 12] for d, b in sorted(t.per_datum(i, a).items())] for a in AANSLUITINGEN}, "gas": {
                v: [[d, b / 12] for d, b in sorted(t.gas_per_datum(i, v).items())] for v in GASVERBRUIK}}
                for i, naam in NAMEN.items()],
            "belasting": [{"vanaf": d, "vermindering_maand": t.vermindering[d] / 12,
                           "energiebelasting": overig.energiebelasting(int(d[:4])), "gasbelasting": overig.gasbelasting(int(d[:4]))} for d in sorted(t.vermindering)]}

    def leveranciers(self) -> list[dict[str, Any]]:
        """Voor het formulier: per leverancier de tarieven, oudste eerst."""
        cat = self.catalogus.catalog
        return [{"id": i, "naam": naam, "tarieven": [{"vanaf": _vanaf(s), **_bedragen(cat, s)} for s in _regels(cat, i)]}
                for i, naam in cat.choices().items()]


# ---- vanaf het dashboard ----

def _contracten(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Contracten | None:
    contracten = next((e.runtime_data.contracten for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)
    if contracten is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Mijn Slim Huis is nog niet gestart")
    return contracten


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/contracten/lees"})
@callback
def ws_lees(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (c := _contracten(hass, connection, msg)) is not None:
        aan = bool(c.entry.options.get(CONF_DYNAMIC_PRICE))
        connection.send_result(msg["id"], {
            "contracten": c.contracten, "netbeheer": c.netbeheer, "gas": c.gas, **c.bekend(), "leveranciers": c.leveranciers(),
            "btw": c.overig.btw, "voorstel": {"soort": DYNAMISCH if aan else VAST}, "dynamisch_aan": aan})


async def _bewaar(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], wat: str) -> None:
    """Bewoners vullen dit zelf in, dus geen beheerder nodig. Alleen de kiosk mag niets wijzigen."""
    from .kiosk import is_kiosk  # noqa: PLC0415

    if is_kiosk(connection.user):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Dit mag niet vanaf dit scherm")
        return
    if (c := _contracten(hass, connection, msg)) is None:
        return
    try:
        await {"contracten": c.async_bewaar, "netbeheer": c.async_bewaar_netbeheer, "gas": c.async_bewaar_gas}[wat](msg[wat])
    except vol.Invalid as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, err.msg)
        return
    connection.send_result(msg["id"], {wat: getattr(c, wat)})


_LIJST = vol.All([dict], vol.Length(max=MAX_CONTRACTEN))


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/contracten/bewaar", vol.Required("contracten"): _LIJST})
@websocket_api.async_response
async def ws_bewaar(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _bewaar(hass, connection, msg, "contracten")


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/netbeheer/bewaar", vol.Required("netbeheer"): _LIJST})
@websocket_api.async_response
async def ws_bewaar_netbeheer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _bewaar(hass, connection, msg, "netbeheer")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/gas/bewaar", vol.Required("gas"): _LIJST})
@websocket_api.async_response
async def ws_bewaar_gas(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    await _bewaar(hass, connection, msg, "gas")


@callback
def async_setup_contracten_ws(hass: HomeAssistant) -> None:
    for opdracht in (ws_lees, ws_bewaar, ws_bewaar_netbeheer, ws_bewaar_gas):
        websocket_api.async_register_command(hass, opdracht)
