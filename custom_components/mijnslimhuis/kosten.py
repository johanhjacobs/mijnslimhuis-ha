"""Wat de stroom kost: per kwartier, dag en maand, uit de bewaarde kwartieren (kwartieren.py).

Welke prijs geldt, staat in een lijst contracten met elk een ingangsdatum. Een nieuw tarief of een overstap is een
nieuwe regel, dus de kosten van eerdere dagen veranderen niet mee. Er zijn twee soorten:

- vast: vast of variabel tarief, met door de klant ingevulde prijzen per kWh (enkel, of normaal en dal);
- dynamisch: de prijs die bij elk kwartier bewaard is.

In het contract staat alleen wat de leverancier bepaalt. Wat voor elke leverancier gelijk is, staat apart (Overig):
netbeheerkosten, vermindering energiebelasting en energiebelasting per kWh. Ook dat gaat per ingangsdatum. De bewoner
kiest zijn netbeheerder, de bedragen komen dan uit netbeheer.py; zelf invullen kan ook.

Is er nog niets ingevuld, dan rekenen we met de bewaarde prijzen: wie dynamische stroomprijzen aan heeft staan, ziet
zo meteen kosten. Vóór de eerste ingangsdatum weten we het tarief niet, en dan zeggen we dat ook.

Alle bedragen zijn in euro, inclusief btw en energiebelasting. Er wordt niet gesaldeerd: dat stopt op 1-1-2027.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, time, timedelta, tzinfo
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_COSTS, CONF_DYNAMIC_PRICE, CONF_PRICE_SUPPLIER, DEFAULT_ENERGY_TAX, DOMAIN
from .kwartieren import KWARTIER, Kwartieren
from .netbeheer import AANSLUITINGEN, NAMEN, VERMINDERING, netbeheer_maand, per_datum, vermindering_maand

_LOGGER = logging.getLogger(__name__)

VAST, DYNAMISCH = "vast", "dynamisch"
MAX_DAGEN = 370
MAX_CONTRACTEN = 100
UUR = 3600


def _datum(waarde: Any) -> str:
    try:
        return date.fromisoformat(waarde).isoformat()
    except (TypeError, ValueError) as err:
        raise vol.Invalid("geen datum") from err


def _bedrag(laag: float, hoog: float) -> Any:
    return vol.All(vol.Coerce(float), vol.Range(min=laag, max=hoog))


_KWH = _bedrag(-2, 5)
_MAAND = vol.Any(None, _bedrag(0, 1000))
CONTRACT = vol.Schema({
    vol.Required("vanaf"): _datum,
    vol.Required("soort"): vol.In([VAST, DYNAMISCH]),
    vol.Optional("naam", default=""): vol.All(str, vol.Length(max=60)),
    # EUR/kWh, incl. btw en zonder energiebelasting; bij twee tarieven: normaal
    vol.Optional("inkoop", default=None): vol.Any(None, _KWH),
    vol.Optional("inkoop_dal", default=None): vol.Any(None, _KWH),          # None = enkeltarief
    vol.Optional("verkoop", default=None): vol.Any(None, _KWH),             # vergoeding, EUR/kWh
    vol.Optional("verkoop_dal", default=None): vol.Any(None, _KWH),         # None = gelijk aan verkoop
    vol.Optional("verkoopkosten", default=None): vol.Any(None, _bedrag(0, 5)),   # terugleverkosten, EUR/kWh
    vol.Optional("vast_maand", default=None): _MAAND,                       # vaste leveringskosten
})
NETBEHEER = vol.Schema({
    vol.Required("vanaf"): _datum,
    vol.Optional("netbeheerder", default=None): vol.Any(None, vol.In(NAMEN)),
    vol.Optional("aansluiting", default="3x25"): vol.In(AANSLUITINGEN),
    vol.Optional("netbeheer_maand", default=None): _MAAND,                  # zelf ingevuld; alleen zonder netbeheerder
    vol.Optional("vermindering_maand", default=None): _MAAND,               # None = het bedrag van de overheid
})


def controleer(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Op volgorde van ingangsdatum. Gooit vol.Invalid als er iets niet klopt."""
    uit = sorted((CONTRACT(c) for c in lijst), key=lambda c: c["vanaf"])
    if len({c["vanaf"] for c in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee contracten met dezelfde ingangsdatum.")
    if any(c["soort"] == VAST and c["inkoop"] is None for c in uit):
        raise vol.Invalid("Vul de inkoopprijs per kWh in.")
    return uit


def controleer_netbeheer(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    uit = sorted((NETBEHEER(n) for n in lijst), key=lambda n: n["vanaf"])
    if len({n["vanaf"] for n in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee regels met dezelfde ingangsdatum.")
    for n in uit:
        if n["netbeheerder"]:
            n["netbeheer_maand"] = None
        elif n["netbeheer_maand"] is None and n["vermindering_maand"] is None:
            raise vol.Invalid("Kies je netbeheerder of vul de netbeheerkosten in.")
    return uit


class Overig:
    """Wat niet van de leverancier afhangt, per dag. lijst: wat de bewoner invulde (NETBEHEER)."""

    def __init__(self, lijst: list[dict[str, Any]] | None = None, belasting: dict[int, float] | None = None) -> None:
        self.lijst, self.belasting = lijst or [], belasting or DEFAULT_ENERGY_TAX

    def netbeheer(self, dag: date) -> float | None:
        """EUR per maand; None als het niet is ingevuld."""
        n = contract_op(self.lijst, dag)
        if n is None or not n["netbeheerder"]:
            return n and n["netbeheer_maand"]
        return netbeheer_maand(n["netbeheerder"], n["aansluiting"], dag)

    def vermindering(self, dag: date) -> float:
        n = contract_op(self.lijst, dag)
        return vermindering_maand(dag) if n is None or n["vermindering_maand"] is None else n["vermindering_maand"]

    def energiebelasting(self, jaar: int) -> float:
        """EUR per kWh; ontbreekt het jaar, dan het laatst bekende ervoor."""
        return self.belasting[max((j for j in self.belasting if j <= jaar), default=min(self.belasting))]


def zet_om(lijst: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """T/m 0.23.34 stonden netbeheerkosten en vermindering in het contract, en zat de energiebelasting in de vaste
    prijs per kWh. Geeft de contracten en de lijst voor Overig, met dezelfde datums en bedragen.

    Alleen een lege vermindering, of een die een paar cent afwijkt, wordt het bedrag van de overheid."""
    oud, contracten, overig = sorted(lijst, key=lambda c: str(c.get("vanaf"))), [], []
    netbeheer = None
    for c in oud:
        n = {k: v for k, v in c.items() if k not in ("netbeheer_maand", "vermindering_maand", "vermindering_jaar")}
        dag = date.fromisoformat(_datum(c.get("vanaf")))
        if n.get("soort") == VAST:
            for k in ("inkoop", "inkoop_dal"):
                if n.get(k) is not None:
                    n[k] = round(float(n[k]) - Overig().energiebelasting(dag.year), 6)
        contracten.append(n)
        korting = c.get("vermindering_maand")
        if c.get("vermindering_jaar") is not None:       # zo bewaarden 0.23.32-beta.39 en beta.40 het
            korting = float(c["vermindering_jaar"]) / 12
        if korting is not None:
            korting = None if abs(float(korting) - vermindering_maand(dag)) < 0.05 else round(float(korting), 2)
        netbeheer = netbeheer if c.get("netbeheer_maand") is None else c["netbeheer_maand"]
        nieuw = {"netbeheer_maand": netbeheer, "vermindering_maand": korting}
        vorige = {k: overig[-1][k] for k in nieuw} if overig else dict.fromkeys(nieuw)
        if nieuw != vorige:
            overig.append({"vanaf": n["vanaf"], **nieuw})
    contracten = controleer(contracten)
    # een contract dat er alleen was om een nieuw bedrag voor netbeheer of belasting, is niet meer nodig
    samen = [c for i, c in enumerate(contracten) if not i or {**c, "vanaf": ""} != {**contracten[i - 1], "vanaf": ""}]
    return samen, controleer_netbeheer(overig)


def contract_op(contracten: list[dict[str, Any]], dag: date) -> dict[str, Any] | None:
    i = bisect_right([c["vanaf"] for c in contracten], dag.isoformat())
    return contracten[i - 1] if i else None


def dal_volgens_klok(moment: datetime) -> bool:
    """Alleen als de meter geen aparte tellers voor dal en normaal doorgeeft."""
    return moment.weekday() >= 5 or moment.hour >= 23 or moment.hour < 7


def vaste_kosten(c: dict[str, Any] | None, overig: Overig, dag: date) -> float:
    """Vaste kosten van één dag, na aftrek van de vermindering energiebelasting."""
    if c is None:
        return 0.0
    volgende = (dag.replace(day=1) + timedelta(days=32)).replace(day=1)
    dagen_maand = (volgende - dag.replace(day=1)).days
    return ((c["vast_maand"] or 0) + (overig.netbeheer(dag) or 0) - overig.vermindering(dag)) / dagen_maand


def _deel_dal(r: dict[str, Any], soort: str, moment: datetime) -> tuple[float, bool]:
    """Welk deel van dit kwartier op dal viel (0 tot 1), en of dat van de klok komt in plaats van de meter."""
    kwh, dal = r[soort] or 0, r[f"{soort}_dal"]
    if not kwh:
        return 0.0, False
    if dal is None:
        return float(dal_volgens_klok(moment)), True
    return min(max(dal / kwh, 0.0), 1.0), False


def reken(r: dict[str, Any], c: dict[str, Any] | None, overig: Overig, leeg: bool, moment: datetime) -> dict[str, Any]:
    """Prijzen en bedragen van één kwartier. leeg: de klant heeft nog geen enkel contract ingevuld."""
    klok = False
    if c is not None and c["soort"] == VAST:
        inkoop, verkoop = c["inkoop"], c["verkoop"] or 0
        if c["inkoop_dal"] is not None:
            deel, klok = _deel_dal(r, "inkoop", moment)
            inkoop += deel * (c["inkoop_dal"] - inkoop)
        inkoop += overig.energiebelasting(moment.year)
        if c["verkoop_dal"] is not None:
            deel, k = _deel_dal(r, "verkoop", moment)
            verkoop, klok = verkoop + deel * (c["verkoop_dal"] - verkoop), klok or k
        verkoop -= c["verkoopkosten"] or 0
    elif leeg or c is not None:
        inkoop, verkoop = r["inkoopprijs"], r["verkoopprijs"]
    else:
        inkoop = verkoop = None                          # vóór de eerste ingangsdatum
    bekend = inkoop is not None and verkoop is not None
    return {
        "inkoopprijs": inkoop, "verkoopprijs": verkoop, "bekend": bekend, "klok": klok,
        "inkoop_eur": (r["inkoop"] or 0) * inkoop if bekend else 0.0,
        "verkoop_eur": (r["verkoop"] or 0) * verkoop if bekend else 0.0,
    }


def _middernacht(dag: date, zone: tzinfo) -> int:
    return int(datetime.combine(dag, time(), zone).timestamp())


SOMMEN = ("inkoop", "verkoop", "inkoop_eur", "verkoop_eur", "vast_eur", "kwartieren", "ontbreekt", "geschat",
          "zonder_tarief", "klok", "voor_contract", "inkoop_zonder", "verkoop_zonder", "zonder_netbeheer")


def per_dag(rijen: list[dict[str, Any]], contracten: list[dict[str, Any]], overig: Overig, van: date, tot: date,
            zone: tzinfo, eerste: int | None, einde: int) -> list[dict[str, Any]]:
    """Kosten per dag, van (t/m) tot (niet meer). Alleen dagen waarop er al gemeten werd.

    eerste: begin van het allereerste bewaarde kwartier; einde: tot waar er nu gegevens horen te zijn."""
    uit: list[dict[str, Any]] = []
    i, dag = 0, van
    while dag < tot:
        a, b = _middernacht(dag, zone), _middernacht(dag + timedelta(days=1), zone)
        if eerste is None or b <= eerste or a >= einde:
            dag += timedelta(days=1)
            continue
        c = contract_op(contracten, dag)
        d: dict[str, Any] = {**dict.fromkeys(SOMMEN, 0), "begin": dag.isoformat(),
                             "vast_eur": vaste_kosten(c, overig, dag),
                             "zonder_netbeheer": int(c is not None and overig.netbeheer(dag) is None)}
        while i < len(rijen) and rijen[i]["start"] < b:
            r = rijen[i]
            i += 1
            if r["start"] < a:
                continue
            k = reken(r, c, overig, not contracten, datetime.fromtimestamp(r["start"], zone))
            d["inkoop"] += r["inkoop"] or 0
            d["verkoop"] += r["verkoop"] or 0
            d["inkoop_eur"] += k["inkoop_eur"]
            d["verkoop_eur"] += k["verkoop_eur"]
            d["kwartieren"] += 1
            d["geschat"] += "inkoop" in r["geschat"]
            if not k["bekend"]:                          # deze kWh horen niet bij het bedrag
                d["zonder_tarief"] += 1
                d["voor_contract"] += bool(contracten) and c is None
                d["inkoop_zonder"] += r["inkoop"] or 0
                d["verkoop_zonder"] += r["verkoop"] or 0
            d["klok"] += k["klok"]
        d["ontbreekt"] = max((min(b, einde) - max(a, eerste)) // KWARTIER - d["kwartieren"], 0)
        uit.append(d)
        dag += timedelta(days=1)
    return uit


def per_maand(dagen: list[dict[str, Any]]) -> list[dict[str, Any]]:
    uit: dict[str, dict[str, Any]] = {}
    for d in dagen:
        begin = f"{d['begin'][:7]}-01"
        m = uit.setdefault(begin, {**dict.fromkeys(SOMMEN, 0), "begin": begin})
        for s in SOMMEN:
            m[s] += d[s]
    return list(uit.values())


class Kosten:
    """Bewaart de contracten en rekent de kosten uit."""

    def __init__(self, hass: HomeAssistant, entry: Any, kwartieren: Kwartieren) -> None:
        self.hass, self.entry, self.kwartieren = hass, entry, kwartieren
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.contracten")
        self.contracten: list[dict[str, Any]] = []
        self.netbeheer: list[dict[str, Any]] = []

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        try:
            if data and "netbeheer" not in data:         # t/m 0.23.34
                await self._schrijf(*zet_om(data.get("contracten", [])))
                return
            netbeheer = controleer_netbeheer(data.get("netbeheer", []))
            self.contracten, self.netbeheer = controleer(data.get("contracten", [])), netbeheer
        except (vol.Invalid, TypeError, ValueError) as err:   # bv. bewaard door een nieuwere versie
            _LOGGER.warning("De bewaarde stroomcontracten zijn onleesbaar: %s", err)

    async def async_bewaar(self, lijst: list[dict[str, Any]]) -> None:
        await self._schrijf(controleer(lijst), self.netbeheer)

    async def async_bewaar_netbeheer(self, lijst: list[dict[str, Any]]) -> None:
        await self._schrijf(self.contracten, controleer_netbeheer(lijst))

    async def _schrijf(self, contracten: list[dict[str, Any]], netbeheer: list[dict[str, Any]]) -> None:
        await self._store.async_save({"contracten": contracten, "netbeheer": netbeheer})
        self.contracten, self.netbeheer = contracten, netbeheer

    @property
    def overig(self) -> Overig:
        prices = self.entry.runtime_data.prices
        return Overig(self.netbeheer, {**DEFAULT_ENERGY_TAX, **prices.catalog.catalog.energy_tax} if prices else None)

    def bekend(self) -> dict[str, Any]:
        """Voor het formulier: tarieven per netbeheerder (EUR per maand, per ingangsdatum) en de belasting per jaar."""
        overig = Overig(None, self.overig.belasting)
        return {
            "netbeheerders": [{"id": i, "naam": naam, "tarieven": {
                a: [[d, b / 12] for d, b in sorted(per_datum(i, a).items())] for a in AANSLUITINGEN}}
                for i, naam in NAMEN.items()],
            "belasting": [{"vanaf": d, "vermindering_maand": VERMINDERING[d] / 12,
                           "energiebelasting": overig.energiebelasting(int(d[:4]))} for d in sorted(VERMINDERING)]}

    @property
    def dynamisch_aan(self) -> bool:
        return bool(self.entry.options.get(CONF_DYNAMIC_PRICE))

    def voorstel(self) -> dict[str, Any]:
        """Wat we vast kunnen invullen in een nieuw contract."""
        vandaag = dt_util.now().date()
        prices = self.entry.runtime_data.prices
        s = prices.catalog.catalog.supplier(self.entry.options.get(CONF_PRICE_SUPPLIER), vandaag) if prices else None
        return {"soort": DYNAMISCH if self.dynamisch_aan else VAST, "leverancier": s.naam if s else "",
                "vast_maand": s.vaste_kosten_maand if s else None}

    async def async_vul_aan(self) -> None:
        """De knop Tarieven invullen op Systeem: ook lege vaste leveringskosten invullen in het contract
        dat nu geldt. Alleen bij een dynamisch contract, en wat er al staat (ook een nul) blijft staan."""
        c = contract_op(self.contracten, dt_util.now().date())
        if c is None or c["soort"] != DYNAMISCH or not self.entry.options.get(CONF_COSTS):
            return
        v = self.voorstel()
        zelfde = c["naam"].strip().casefold() in ("", v["leverancier"].casefold())
        # niet de kosten van een andere leverancier
        if c["vast_maand"] is None and v["vast_maand"] is not None and v["leverancier"] and zelfde:
            nieuw = {**c, "vast_maand": v["vast_maand"]}
            await self.async_bewaar([nieuw if x is c else x for x in self.contracten])

    async def _lees(self, van: date, tot: date) -> tuple[list[dict[str, Any]], int | None, int]:
        zone = dt_util.get_default_time_zone()

        def lees() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            o = self.kwartieren.opslag
            return o.lees(_middernacht(van, zone), _middernacht(tot, zone)), o.overzicht()

        rijen, o = await self.hass.async_add_executor_job(lees)
        nu = int(dt_util.utcnow().timestamp()) // KWARTIER * KWARTIER
        # het laatste kwartier komt een minuut later binnen: pas na een uur stilte ontbreekt er iets
        klaar = nu if o["laatste"] is None else o["laatste"] + KWARTIER
        return rijen, o["eerste"], klaar if nu - klaar < UUR else nu

    async def async_periode(self, van: date, tot: date, per: str) -> dict[str, Any]:
        rijen, eerste, einde = await self._lees(van, tot)
        zone = dt_util.get_default_time_zone()
        contracten, overig = self.contracten, self.overig

        def werk() -> list[dict[str, Any]]:
            dagen = per_dag(rijen, contracten, overig, van, tot, zone, eerste, einde)
            return per_maand(dagen) if per == "maand" else dagen

        items = await self.hass.async_add_executor_job(werk)
        return {"items": items, "eerste": None if eerste is None else datetime.fromtimestamp(eerste, zone).date().isoformat(),
                "contracten": len(contracten), "vanaf": contracten[0]["vanaf"] if contracten else None,
                "dynamisch_aan": self.dynamisch_aan}

    async def async_dag(self, dag: date) -> dict[str, Any]:
        rijen, eerste, einde = await self._lees(dag, dag + timedelta(days=1))
        zone = dt_util.get_default_time_zone()
        c, overig = contract_op(self.contracten, dag), self.overig
        dagen = per_dag(rijen, self.contracten, overig, dag, dag + timedelta(days=1), zone, eerste, einde)
        return {
            "dag": dagen[0] if dagen else None, "contract": c, "contracten": len(self.contracten),
            "vanaf": self.contracten[0]["vanaf"] if self.contracten else None, "dynamisch_aan": self.dynamisch_aan,
            "van": _middernacht(dag, zone), "tot": _middernacht(dag + timedelta(days=1), zone),
            "kwartieren": [{
                "start": r["start"], **{s: r[s] for s in ("inkoop", "verkoop", "zon", "batterij_uit", "batterij_in")},
                **reken(r, c, overig, not self.contracten, datetime.fromtimestamp(r["start"], zone)),
                "geschat": "inkoop" in r["geschat"],
            } for r in rijen],
        }


# ---- vanaf het dashboard ----

def _kosten(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Kosten | None:
    kosten = next((e.runtime_data.kosten for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)
    if kosten is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Er worden hier geen kwartieren bewaard")
    return kosten


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/kosten/periode", vol.Required("van"): _datum, vol.Required("tot"): _datum,
    vol.Optional("per", default="dag"): vol.In(["dag", "maand"])})
@websocket_api.async_response
async def ws_periode(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (kosten := _kosten(hass, connection, msg)) is None:
        return
    van, tot = date.fromisoformat(msg["van"]), date.fromisoformat(msg["tot"])
    if not timedelta(0) < tot - van <= timedelta(days=MAX_DAGEN):
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Kies een periode van hooguit een jaar")
        return
    connection.send_result(msg["id"], await kosten.async_periode(van, tot, msg["per"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kosten/dag", vol.Required("dag"): _datum})
@websocket_api.async_response
async def ws_dag(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (kosten := _kosten(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], await kosten.async_dag(date.fromisoformat(msg["dag"])))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/contracten/lees"})
@callback
def ws_lees(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (kosten := _kosten(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], {"contracten": kosten.contracten, "voorstel": kosten.voorstel(),
                                           "netbeheer": kosten.netbeheer, **kosten.bekend(),
                                           "dynamisch_aan": kosten.dynamisch_aan})


def _mag_wijzigen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Kosten | None:
    """Bewoners vullen dit zelf in, dus geen beheerder nodig. Alleen de kiosk mag niets wijzigen."""
    from .kiosk import is_kiosk  # noqa: PLC0415

    if is_kiosk(connection.user):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Dit mag niet vanaf dit scherm")
        return None
    return _kosten(hass, connection, msg)


async def _bewaar(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], wat: str) -> None:
    if (kosten := _mag_wijzigen(hass, connection, msg)) is None:
        return
    try:
        await (kosten.async_bewaar if wat == "contracten" else kosten.async_bewaar_netbeheer)(msg[wat])
    except vol.Invalid as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, err.msg)
        return
    connection.send_result(msg["id"], {wat: getattr(kosten, wat)})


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


@callback
def async_setup_kosten_ws(hass: HomeAssistant) -> None:
    for opdracht in (ws_periode, ws_dag, ws_lees, ws_bewaar, ws_bewaar_netbeheer):
        websocket_api.async_register_command(hass, opdracht)
