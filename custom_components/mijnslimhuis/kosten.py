"""Wat de stroom kost: per kwartier, dag en maand, uit de bewaarde kwartieren (kwartieren.py).

Welke prijs geldt, staat in een lijst contracten met elk een ingangsdatum. Een nieuw tarief of een overstap is een
nieuwe regel, dus de kosten van eerdere dagen veranderen niet mee. Er zijn twee soorten:

- vast: vast of variabel tarief, met door de klant ingevulde prijzen per kWh (enkel, of normaal en dal);
- dynamisch: de prijs die bij elk kwartier bewaard is.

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

from .const import CONF_COSTS, CONF_DYNAMIC_PRICE, CONF_PRICE_SUPPLIER, DOMAIN
from .kwartieren import KWARTIER, Kwartieren

_LOGGER = logging.getLogger(__name__)

VAST, DYNAMISCH = "vast", "dynamisch"
# vermindering energiebelasting per aansluiting per jaar, incl. btw; als voorstel per maand, zoals op een contract
VERMINDERING = {2026: 628.96, 2027: 628.69}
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
    vol.Optional("inkoop", default=None): vol.Any(None, _KWH),              # EUR/kWh; bij twee tarieven: normaal
    vol.Optional("inkoop_dal", default=None): vol.Any(None, _KWH),          # None = enkeltarief
    vol.Optional("verkoop", default=None): vol.Any(None, _KWH),             # vergoeding, EUR/kWh
    vol.Optional("verkoop_dal", default=None): vol.Any(None, _KWH),         # None = gelijk aan verkoop
    vol.Optional("verkoopkosten", default=None): vol.Any(None, _bedrag(0, 5)),   # terugleverkosten, EUR/kWh
    vol.Optional("vast_maand", default=None): _MAAND,                       # vaste leveringskosten
    vol.Optional("netbeheer_maand", default=None): _MAAND,
    vol.Optional("vermindering_maand", default=None): _MAAND,               # vermindering energiebelasting
})


def controleer(lijst: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Op volgorde van ingangsdatum. Gooit vol.Invalid als er iets niet klopt."""
    def per_maand_(c: dict[str, Any]) -> dict[str, Any]:
        if "vermindering_jaar" not in c:                 # zo bewaarden 0.23.32-beta.39 en beta.40 het
            return c
        jaar = c["vermindering_jaar"]
        return {**{k: v for k, v in c.items() if k != "vermindering_jaar"},
                "vermindering_maand": None if jaar is None else round(float(jaar) / 12, 2)}

    uit = sorted((CONTRACT(per_maand_(c)) for c in lijst), key=lambda c: c["vanaf"])
    if len({c["vanaf"] for c in uit}) != len(uit):
        raise vol.Invalid("Er zijn twee contracten met dezelfde ingangsdatum.")
    if any(c["soort"] == VAST and c["inkoop"] is None for c in uit):
        raise vol.Invalid("Vul de inkoopprijs per kWh in.")
    return uit


def contract_op(contracten: list[dict[str, Any]], dag: date) -> dict[str, Any] | None:
    i = bisect_right([c["vanaf"] for c in contracten], dag.isoformat())
    return contracten[i - 1] if i else None


def dal_volgens_klok(moment: datetime) -> bool:
    """Alleen als de meter geen aparte tellers voor dal en normaal doorgeeft."""
    return moment.weekday() >= 5 or moment.hour >= 23 or moment.hour < 7


def vaste_kosten(c: dict[str, Any] | None, dag: date) -> float:
    """Vaste kosten van één dag, na aftrek van de vermindering energiebelasting."""
    if c is None:
        return 0.0
    volgende = (dag.replace(day=1) + timedelta(days=32)).replace(day=1)
    dagen_maand = (volgende - dag.replace(day=1)).days
    return ((c["vast_maand"] or 0) + (c["netbeheer_maand"] or 0) - (c["vermindering_maand"] or 0)) / dagen_maand


def _deel_dal(r: dict[str, Any], soort: str, moment: datetime) -> tuple[float, bool]:
    """Welk deel van dit kwartier op dal viel (0 tot 1), en of dat van de klok komt in plaats van de meter."""
    kwh, dal = r[soort] or 0, r[f"{soort}_dal"]
    if not kwh:
        return 0.0, False
    if dal is None:
        return float(dal_volgens_klok(moment)), True
    return min(max(dal / kwh, 0.0), 1.0), False


def reken(r: dict[str, Any], c: dict[str, Any] | None, leeg: bool, moment: datetime) -> dict[str, Any]:
    """Prijzen en bedragen van één kwartier. leeg: de klant heeft nog geen enkel contract ingevuld."""
    klok = False
    if c is not None and c["soort"] == VAST:
        inkoop, verkoop = c["inkoop"], c["verkoop"] or 0
        if c["inkoop_dal"] is not None:
            deel, klok = _deel_dal(r, "inkoop", moment)
            inkoop += deel * (c["inkoop_dal"] - inkoop)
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
          "zonder_tarief", "klok", "voor_contract", "inkoop_zonder", "verkoop_zonder")


def per_dag(rijen: list[dict[str, Any]], contracten: list[dict[str, Any]], van: date, tot: date, zone: tzinfo,
            eerste: int | None, einde: int) -> list[dict[str, Any]]:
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
        d: dict[str, Any] = {**dict.fromkeys(SOMMEN, 0), "begin": dag.isoformat(), "vast_eur": vaste_kosten(c, dag)}
        while i < len(rijen) and rijen[i]["start"] < b:
            r = rijen[i]
            i += 1
            if r["start"] < a:
                continue
            k = reken(r, c, not contracten, datetime.fromtimestamp(r["start"], zone))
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

    async def async_load(self) -> None:
        try:
            self.contracten = controleer((await self._store.async_load() or {}).get("contracten", []))
        except vol.Invalid as err:                       # bv. bewaard door een nieuwere versie
            _LOGGER.warning("De bewaarde stroomcontracten zijn onleesbaar: %s", err)

    async def async_bewaar(self, lijst: list[dict[str, Any]]) -> None:
        nieuw = controleer(lijst)
        await self._store.async_save({"contracten": nieuw})
        self.contracten = nieuw

    @property
    def dynamisch_aan(self) -> bool:
        return bool(self.entry.options.get(CONF_DYNAMIC_PRICE))

    def voorstel(self) -> dict[str, Any]:
        """Wat we vast kunnen invullen in een nieuw contract."""
        vandaag = dt_util.now().date()
        prices = self.entry.runtime_data.prices
        s = prices.catalog.catalog.supplier(self.entry.options.get(CONF_PRICE_SUPPLIER), vandaag) if prices else None
        jaar = min(max(vandaag.year, min(VERMINDERING)), max(VERMINDERING))
        return {"soort": DYNAMISCH if self.dynamisch_aan else VAST, "leverancier": s.naam if s else "",
                "vast_maand": s.vaste_kosten_maand if s else None, "vermindering_maand": round(VERMINDERING[jaar] / 12, 2)}

    async def async_vul_aan(self) -> None:
        """De knop Tarieven invullen op Systeem: ook lege vaste kosten invullen in het contract dat nu geldt.
        Alleen bij een dynamisch contract, en wat er al staat (ook een nul) blijft staan. Netbeheerkosten verschillen
        per netbeheerder en aansluiting, die weten we niet."""
        c = contract_op(self.contracten, dt_util.now().date())
        if c is None or c["soort"] != DYNAMISCH or not self.entry.options.get(CONF_COSTS):
            return
        v, nieuw = self.voorstel(), dict(c)
        if c["vermindering_maand"] is None:
            nieuw["vermindering_maand"] = v["vermindering_maand"]
        zelfde = c["naam"].strip().casefold() in ("", v["leverancier"].casefold())
        if c["vast_maand"] is None and v["leverancier"] and zelfde:   # niet de kosten van een andere leverancier
            nieuw["vast_maand"] = v["vast_maand"]
        if nieuw != c:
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
        contracten = self.contracten

        def werk() -> list[dict[str, Any]]:
            dagen = per_dag(rijen, contracten, van, tot, zone, eerste, einde)
            return per_maand(dagen) if per == "maand" else dagen

        items = await self.hass.async_add_executor_job(werk)
        return {"items": items, "eerste": None if eerste is None else datetime.fromtimestamp(eerste, zone).date().isoformat(),
                "contracten": len(contracten), "vanaf": contracten[0]["vanaf"] if contracten else None,
                "dynamisch_aan": self.dynamisch_aan}

    async def async_dag(self, dag: date) -> dict[str, Any]:
        rijen, eerste, einde = await self._lees(dag, dag + timedelta(days=1))
        zone = dt_util.get_default_time_zone()
        c = contract_op(self.contracten, dag)
        dagen = per_dag(rijen, self.contracten, dag, dag + timedelta(days=1), zone, eerste, einde)
        return {
            "dag": dagen[0] if dagen else None, "contract": c, "contracten": len(self.contracten),
            "vanaf": self.contracten[0]["vanaf"] if self.contracten else None, "dynamisch_aan": self.dynamisch_aan,
            "van": _middernacht(dag, zone), "tot": _middernacht(dag + timedelta(days=1), zone),
            "kwartieren": [{
                "start": r["start"], **{s: r[s] for s in ("inkoop", "verkoop", "zon", "batterij_uit", "batterij_in")},
                **reken(r, c, not self.contracten, datetime.fromtimestamp(r["start"], zone)),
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
                                           "dynamisch_aan": kosten.dynamisch_aan})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/contracten/bewaar",
    vol.Required("contracten"): vol.All([dict], vol.Length(max=MAX_CONTRACTEN))})
@websocket_api.async_response
async def ws_bewaar(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Bewoners vullen dit zelf in, dus geen beheerder nodig. Alleen de kiosk mag niets wijzigen."""
    from .kiosk import is_kiosk  # noqa: PLC0415

    if is_kiosk(connection.user):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Dit mag niet vanaf dit scherm")
        return
    if (kosten := _kosten(hass, connection, msg)) is None:
        return
    try:
        await kosten.async_bewaar(msg["contracten"])
    except vol.Invalid as err:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, err.msg)
        return
    connection.send_result(msg["id"], {"contracten": kosten.contracten})


@callback
def async_setup_kosten_ws(hass: HomeAssistant) -> None:
    for opdracht in (ws_periode, ws_dag, ws_lees, ws_bewaar):
        websocket_api.async_register_command(hass, opdracht)
