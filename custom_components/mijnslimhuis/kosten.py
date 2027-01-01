"""Wat de stroom en het gas kosten: per kwartier, dag en maand, uit de bewaarde kwartieren (kwartieren.py).

Welke prijs geldt, staat in het contract van die dag (contracten.py). Een dynamisch contract rekent met de bewaarde
beursprijs en de opslagen uit het contract; ontbreekt een van beide, dan met de prijs die bij het kwartier bewaard is.

Is er nog niets ingevuld, dan rekenen we met de bewaarde prijzen: wie dynamische stroomprijzen aan heeft staan, ziet
zo meteen kosten. Vóór de eerste ingangsdatum weten we het tarief niet, en dan zeggen we dat ook.

Gas telt mee zodra de bewoner een gasprijs invult. Het verbruik komt per uur uit de statistiek van Home Assistant, van
de gasmeter in het Energiedashboard; daar bewaren we dus zelf niets van.

Alle bedragen zijn in euro, inclusief btw en energiebelasting. Er wordt niet gesaldeerd: dat stopt op 1-1-2027.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .battery import async_energy_sources
from .const import CONF_DYNAMIC_PRICE, DOMAIN, RES_HOUR
from .contracten import DYNAMISCH, VAST, Contracten, Overig, als_datum, contract_op
from .kwartieren import KWARTIER, Kwartieren
from .tarieven import Tariffs, buy_price, sell_price

MAX_DAGEN = 370
UUR = 3600
MAX_GAS = 50                     # m³ per uur; meer is een meterwissel
KWH_PER_M3 = 9.769               # sommige meters tellen gas in kWh


def dal_volgens_klok(moment: datetime) -> bool:
    """Alleen als de meter geen aparte tellers voor dal en normaal doorgeeft."""
    return moment.weekday() >= 5 or moment.hour >= 23 or moment.hour < 7


def _dagen_maand(dag: date) -> int:
    volgende = (dag.replace(day=1) + timedelta(days=32)).replace(day=1)
    return (volgende - dag.replace(day=1)).days


def vaste_kosten(c: dict[str, Any] | None, overig: Overig, dag: date) -> float:
    """Vaste kosten van één dag, na aftrek van de vermindering energiebelasting."""
    if c is None:
        return 0.0
    return ((c["vast_maand"] or 0) + (overig.netbeheer(dag) or 0) - overig.vermindering(dag)) / _dagen_maand(dag)


def _deel_dal(r: dict[str, Any], soort: str, moment: datetime) -> tuple[float, bool]:
    """Welk deel van dit kwartier op dal viel (0 tot 1), en of dat van de klok komt in plaats van de meter."""
    kwh, dal = r[soort] or 0, r[f"{soort}_dal"]
    if not kwh:
        return 0.0, False
    if dal is None:
        return float(dal_volgens_klok(moment)), True
    return min(max(dal / kwh, 0.0), 1.0), False


def dynamische_prijs(r: dict[str, Any], c: dict[str, Any], overig: Overig, jaar: int) -> tuple[float | None, float | None]:
    """Inkoop en verkoop: beursprijs plus de opslagen van het contract. Wie per uur afrekent betaalt het uurgemiddelde;
    is dat uur nog niet compleet, dan geldt de prijs die bij het kwartier bewaard is."""
    bewaard, markt = (r["inkoopprijs"], r["verkoopprijs"]), r.get("beursprijs")
    if c["opslag_inkoop"] is None or c["opslag_verkoop"] is None or markt is None:
        return bewaard
    if c["afrekening"] == RES_HOUR:
        if r["beurs_n"] < 4 and None not in bewaard:
            return bewaard
        markt = round(r["beurs_uur"], 6)
    t = Tariffs(c["opslag_inkoop"], c["opslag_verkoop"], overig.energiebelasting(jaar),
                overig.btw if c["btw"] is None else c["btw"], bool(c["btw_verkoop"]), None)
    return buy_price(markt, t), sell_price(markt, t)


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
    elif c is not None:
        inkoop, verkoop = dynamische_prijs(r, c, overig, moment.year)
    elif leeg:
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


def gasprijs(gas: list[dict[str, Any]], overig: Overig, dag: date) -> float | None:
    """EUR per m³ met energiebelasting; None vóór de eerste ingangsdatum."""
    g = contract_op(gas, dag)
    return None if g is None else g["prijs"] + overig.gasbelasting(dag.year)


def met_gas(dagen: list[dict[str, Any]], uren: dict[int, float], gas: list[dict[str, Any]], overig: Overig,
            zone: tzinfo) -> list[dict[str, Any]]:
    """Gas bij de dagen van per_dag optellen. Vaste kosten van gas komen bij de vaste kosten van stroom."""
    per: dict[str, float] = {}
    for start, m3 in uren.items():
        dag = datetime.fromtimestamp(start, zone).date().isoformat()
        per[dag] = per.get(dag, 0.0) + m3
    for d in dagen:
        dag = date.fromisoformat(d["begin"])
        d["gas"], prijs = per.get(d["begin"], 0.0), gasprijs(gas, overig, dag)
        if prijs is None:
            d["gas_zonder"] = d["gas"]
            continue
        g = contract_op(gas, dag)
        d["gas_eur"] = d["gas"] * prijs
        d["vast_eur"] += ((g["vast_maand"] or 0) + overig.gas_netbeheer(g, dag)) / _dagen_maand(dag)
    return dagen


SOMMEN = ("inkoop", "verkoop", "inkoop_eur", "verkoop_eur", "vast_eur", "kwartieren", "ontbreekt", "geschat",
          "zonder_tarief", "klok", "voor_contract", "inkoop_zonder", "verkoop_zonder", "zonder_netbeheer", "gas", "gas_eur", "gas_zonder")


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
    """Rekent de kosten uit, met de contracten van die dagen."""

    def __init__(self, hass: HomeAssistant, entry: Any, kwartieren: Kwartieren, contracten: Contracten) -> None:
        self.hass, self.entry, self.kwartieren, self._c = hass, entry, kwartieren, contracten

    @property
    def dynamisch_aan(self) -> bool:
        return bool(self.entry.options.get(CONF_DYNAMIC_PRICE))

    async def _lees(self, van: date, tot: date) -> tuple[list[dict[str, Any]], int | None, int]:
        zone = dt_util.get_default_time_zone()

        def lees() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            o = self.kwartieren.opslag
            return o.lees(_middernacht(van, zone), _middernacht(tot, zone), uur=True), o.overzicht()

        rijen, o = await self.hass.async_add_executor_job(lees)
        nu = int(dt_util.utcnow().timestamp()) // KWARTIER * KWARTIER
        # het laatste kwartier komt een minuut later binnen: pas na een uur stilte ontbreekt er iets
        klaar = nu if o["laatste"] is None else o["laatste"] + KWARTIER
        return rijen, o["eerste"], klaar if nu - klaar < UUR else nu

    async def _gasmeters(self) -> set[str]:
        return {sid for bron in await async_energy_sources(self.hass) or []
                if bron.get("type") == "gas" and isinstance(sid := bron.get("stat_energy_from"), str)}

    async def _gas(self, meters: set[str], van: int, tot: int) -> dict[int, float]:
        """Begin van het uur -> m³, zoals het Energiedashboard het telt."""
        if not meters or not self._c.gas:
            return {}
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415
        from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period  # noqa: PLC0415

        def lees() -> dict[int, float]:
            eenheid = {i: m["unit_of_measurement"] for i, (_, m) in get_metadata(self.hass, statistic_ids=meters).items()}
            rijen = statistics_during_period(
                self.hass, dt_util.utc_from_timestamp(van - UUR), dt_util.utc_from_timestamp(tot), set(eenheid), "hour",
                {"volume": "m³", "energy": "kWh"}, {"change"}) if eenheid else {}
            uit: dict[int, float] = {}
            for i, reeks in rijen.items():
                deel = KWH_PER_M3 if eenheid[i] in EnergyConverter.VALID_UNITS else 1
                # het eerste uur van een nieuwe meter is vaak de hele meterstand
                for r in reeks[1:]:
                    m3 = (r.get("change") or 0) / deel
                    if r["start"] >= van and 0 < m3 <= MAX_GAS:
                        uit[int(r["start"])] = uit.get(int(r["start"]), 0.0) + m3
            return uit

        return await get_instance(self.hass).async_add_executor_job(lees)

    def _over_gas(self, meters: set[str]) -> dict[str, Any]:
        gas = self._c.gas
        return {"gas": bool(gas), "gasmeter": bool(meters), "gas_vanaf": gas[0]["vanaf"] if gas else None}

    async def async_periode(self, van: date, tot: date, per: str) -> dict[str, Any]:
        rijen, eerste, einde = await self._lees(van, tot)
        zone = dt_util.get_default_time_zone()
        contracten, overig, prijzen = self._c.contracten, self._c.overig, self._c.gas
        meters = await self._gasmeters()
        uren = await self._gas(meters, _middernacht(van, zone), _middernacht(tot, zone))

        def werk() -> list[dict[str, Any]]:
            dagen = met_gas(per_dag(rijen, contracten, overig, van, tot, zone, eerste, einde), uren, prijzen, overig, zone)
            return per_maand(dagen) if per == "maand" else dagen

        items = await self.hass.async_add_executor_job(werk)
        return {**self._over_gas(meters), "items": items, "eerste": None if eerste is None else datetime.fromtimestamp(eerste, zone).date().isoformat(),
                "contracten": len(contracten), "vanaf": contracten[0]["vanaf"] if contracten else None,
                "dynamisch_aan": self.dynamisch_aan, "meter": self.kwartieren.hub.p1 is not None,
                "opslag_leeg": any(c["soort"] == DYNAMISCH and c["opslag_inkoop"] is None for c in contracten)}

    async def async_inkoopprijzen(self, uren: int) -> list[list[float]]:
        """Inkoopprijs per kwartier [begin, euro per kWh], voor wat een wasbeurt kost. Zonder bekende prijs geen regel."""
        zone, nu = dt_util.get_default_time_zone(), int(dt_util.utcnow().timestamp())
        rijen = await self.hass.async_add_executor_job(self.kwartieren.opslag.lees, (nu // UUR - uren) * UUR, nu, True)
        contracten, uit = self._c.contracten, []
        for r in rijen:
            moment = datetime.fromtimestamp(r["start"], zone)
            if not r["inkoop"]:                          # alles van de zon: dan zegt de meter niet of het dal is
                r = {**r, "inkoop": 1, "inkoop_dal": None}
            prijs = reken(r, contract_op(contracten, moment.date()), self._c.overig, not contracten, moment)["inkoopprijs"]
            if prijs is not None:
                uit.append([r["start"], prijs])
        return uit

    async def async_dag(self, dag: date) -> dict[str, Any]:
        rijen, eerste, einde = await self._lees(dag, dag + timedelta(days=1))
        zone = dt_util.get_default_time_zone()
        c, overig = contract_op(self._c.contracten, dag), self._c.overig
        dagen = per_dag(rijen, self._c.contracten, overig, dag, dag + timedelta(days=1), zone, eerste, einde)
        meters = await self._gasmeters()
        uren = await self._gas(meters, _middernacht(dag, zone), _middernacht(dag + timedelta(days=1), zone))
        met_gas(dagen, uren, self._c.gas, overig, zone)
        prijs = gasprijs(self._c.gas, overig, dag)
        return {
            **self._over_gas(meters), "gasprijs": prijs,
            "gasuren": [{"start": t, "gas": m3, "gas_eur": m3 * (prijs or 0)} for t, m3 in sorted(uren.items())],
            "dag": dagen[0] if dagen else None, "contract": c, "contracten": len(self._c.contracten),
            "vanaf": self._c.contracten[0]["vanaf"] if self._c.contracten else None, "dynamisch_aan": self.dynamisch_aan,
            "meter": self.kwartieren.hub.p1 is not None,
            "van": _middernacht(dag, zone), "tot": _middernacht(dag + timedelta(days=1), zone),
            "kwartieren": [{
                "start": r["start"], **{s: r[s] for s in ("inkoop", "verkoop", "zon", "batterij_uit", "batterij_in")},
                **reken(r, c, overig, not self._c.contracten, datetime.fromtimestamp(r["start"], zone)),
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
    vol.Required("type"): f"{DOMAIN}/kosten/periode", vol.Required("van"): als_datum, vol.Required("tot"): als_datum,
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


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kosten/dag", vol.Required("dag"): als_datum})
@websocket_api.async_response
async def ws_dag(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (kosten := _kosten(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], await kosten.async_dag(date.fromisoformat(msg["dag"])))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kosten/inkoopprijzen",
                                  vol.Required("uren"): vol.All(int, vol.Range(min=1, max=168))})
@websocket_api.async_response
async def ws_inkoopprijzen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (kosten := _kosten(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], await kosten.async_inkoopprijzen(msg["uren"]))


@callback
def async_setup_kosten_ws(hass: HomeAssistant) -> None:
    for opdracht in (ws_periode, ws_dag, ws_inkoopprijzen):
        websocket_api.async_register_command(hass, opdracht)
