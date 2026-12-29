"""Inkoop en verkoop per kwartier, met de prijs van dat kwartier, blijvend bewaard.

Home Assistant bewaart details maar een dag of tien en daarna alleen uurtotalen. Wie per kwartier afrekent, kan
zijn kosten dan niet meer narekenen. Daarom bewaren we per kwartier de kWh en de prijzen in een eigen bestandje:
.storage/mijnslimhuis.kwartieren.db. Dat gaat mee in de backup en blijft staan als de integratie wordt verwijderd.

De kWh komen uit de 5-minutenstatistiek van Home Assistant, niet uit een eigen teller. Na een herstart of update
halen we zo vanzelf in wat gemist is, en de eerste keer alles wat Home Assistant nog heeft. Een teller die opnieuw
begint en dubbele tarieftellers heeft de statistiek al goed.

Dit gebeurt bij iedereen met een slimme meter (besluit Johan 27-12-2026), ook zonder dynamisch contract. Staan de
dynamische stroomprijzen uit, dan bewaren we alleen de kale beursprijs: de eigen prijs kennen we dan niet. De gegevens
blijven in Home Assistant bij de klant.

Lag Home Assistant of de slimme meter eruit, dan is alleen het totaal over die tijd bekend. Dat verdelen we gelijk
over de gemiste kwartieren, die dan als geschat gemarkeerd staan. De tijd is UTC, dus ook bij de overgang
naar zomer- of wintertijd heeft elk kwartier zijn eigen regel.
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime, timedelta
import logging
from pathlib import Path
import sqlite3
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .battery import async_energy_sources
from .const import DOMAIN
from .hub import MshHub
from .prices import PriceCoordinator, Slot, async_fetch_day, local_today, nordpool_entry, slot_at

_LOGGER = logging.getLogger(__name__)

SIGNAL_KWARTIEREN = f"{DOMAIN}_kwartieren"
KWARTIER = 900
VENSTER = 300                       # de statistiek van Home Assistant gaat per 5 minuten
MAX_KWH = 14.0                      # per kwartier; 3x80 A is 13,8 kWh, meer is een sprong in de meterstand
STIL = 86400                        # seconden; langer niets van één omvormer of batterij: niet op hem wachten
MAX_DAGEN = 32                      # zoveel tegelijk op te vragen
# *_dal is het deel van inkoop en verkoop dat de meter op daltarief telde (al meegeteld in inkoop en verkoop)
SOORTEN = ("inkoop", "verkoop", "zon", "batterij_uit", "batterij_in", "inkoop_dal", "verkoop_dal")
PRIJZEN = ("beursprijs", "inkoopprijs", "verkoopprijs", "leverancier", "afrekening")

Kwh = dict[int, tuple[float, bool]]  # begin van het kwartier -> (kWh, geschat)


def verdeel(standen: dict[int, tuple[float, ...]]) -> Kwh:
    """Van tellerstanden op kwartiergrenzen naar kWh per kwartier.

    standen: tijd -> stand per teller. Ontbreken er grenzen, dan wordt het verbruik ertussen gelijk verdeeld.
    Een stap terug of een onmogelijk grote sprong slaan we over: liever een gat dan een verzonnen getal.
    """
    uit: Kwh = {}
    tijden = sorted(standen)
    for a, b in zip(tijden, tijden[1:], strict=False):
        n = (b - a) // KWARTIER
        stappen = [y - x for x, y in zip(standen[a], standen[b], strict=True)]
        if min(stappen) < -0.001 or sum(stappen) > MAX_KWH * n:
            continue
        for i in range(n):
            uit[a + i * KWARTIER] = (round(max(sum(stappen), 0.0) / n, 6), n > 1)
    return uit


def vul_aan(standen: dict[int, float], grenzen: set[int], tot: int) -> dict[int, float]:
    """Eén omvormer of batterij die er (nog) niet is, mag de andere niet ophouden: zijn stand blijft dan gelijk.
    's Nachts zwijgt een omvormer gewoon, dus na de laatste stand geldt dat pas als hij langer dan een dag stil is."""
    if not standen:
        return dict.fromkeys(grenzen, 0.0) if grenzen and tot - min(grenzen) > STIL else {}
    eerst, laatst = min(standen), max(standen)
    voor = {t: standen[eerst] for t in grenzen if t < eerst}
    return {**voor, **standen, **({t: standen[laatst] for t in grenzen if t > laatst} if tot - laatst > STIL else {})}


class Opslag:
    """Het bestand. Alles hier blokkeert, dus aanroepen buiten de event loop."""

    def __init__(self, pad: str) -> None:
        self.pad = pad

    def _open(self) -> closing[sqlite3.Connection]:
        Path(self.pad).parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.pad, timeout=10)
        db.row_factory = sqlite3.Row
        kwh = ", ".join(f"{s} REAL" for s in SOORTEN)
        db.execute(
            f"CREATE TABLE IF NOT EXISTS kwartier (start INTEGER PRIMARY KEY, {kwh}, beursprijs REAL, "
            "inkoopprijs REAL, verkoopprijs REAL, leverancier TEXT, afrekening TEXT, geschat TEXT NOT NULL DEFAULT '')"
        )
        kolommen = {r["name"] for r in db.execute("PRAGMA table_info(kwartier)")}
        for soort in SOORTEN:                            # bestand van een oudere versie: nieuwe kolommen erbij
            if soort not in kolommen:
                db.execute(f"ALTER TABLE kwartier ADD COLUMN {soort} REAL")
        return closing(db)

    def laatste(self, soorten: Iterable[str]) -> dict[str, int | None]:
        """Per soort het laatste kwartier dat al bewaard is."""
        with self._open() as db:
            return {s: r[0] if (r := db.execute(
                f"SELECT start FROM kwartier WHERE {s} IS NOT NULL ORDER BY start DESC LIMIT 1").fetchone()) else None
                for s in soorten}

    def bewaar_kwh(self, per_soort: dict[str, Kwh]) -> None:
        """Wat er al staat blijft staan."""
        with self._open() as db, db:
            for soort, kwartieren in per_soort.items():
                for start, (kwh, geschat) in kwartieren.items():
                    db.execute("INSERT OR IGNORE INTO kwartier (start) VALUES (?)", (start,))
                    db.execute(
                        f"UPDATE kwartier SET {soort} = ?, geschat = trim(geschat || ?) WHERE start = ? AND {soort} IS NULL",
                        (kwh, f" {soort}" if geschat and not soort.endswith("_dal") else "", start))

    def zonder_prijs(self, vanaf: int) -> list[int]:
        with self._open() as db:
            return [r[0] for r in db.execute(
                "SELECT start FROM kwartier WHERE start >= ? AND beursprijs IS NULL ORDER BY start", (vanaf,))]

    def bewaar_prijzen(self, prijzen: dict[int, dict[str, Any]]) -> None:
        """De prijs van het moment zelf blijft staan, ook als de opslag later wijzigt."""
        zet = ", ".join(f"{p} = :{p}" for p in PRIJZEN)
        with self._open() as db, db:
            for start, p in prijzen.items():
                db.execute("INSERT OR IGNORE INTO kwartier (start) VALUES (?)", (start,))
                db.execute(f"UPDATE kwartier SET {zet} WHERE start = :start AND beursprijs IS NULL", {**p, "start": start})

    def lees(self, van: int, tot: int, uur: bool = False) -> list[dict[str, Any]]:
        """uur: ook de gemiddelde beursprijs van het hele uur (beurs_uur), en van hoeveel kwartieren (beurs_n)."""
        sql, waarden = "SELECT * FROM kwartier WHERE start >= ? AND start < ? AND inkoop IS NOT NULL ORDER BY start", (van, tot)
        if uur:
            sql = ("SELECT k.*, u.beurs_uur, u.beurs_n FROM kwartier k JOIN (SELECT start / 3600 AS uur, avg(beursprijs) AS "
                   "beurs_uur, count(beursprijs) AS beurs_n FROM kwartier WHERE start >= ? AND start < ? GROUP BY 1) u "
                   "ON u.uur = k.start / 3600 WHERE k.start >= ? AND k.start < ? AND k.inkoop IS NOT NULL ORDER BY k.start")
            waarden *= 2
        with self._open() as db:
            return [dict(r) for r in db.execute(sql, waarden)]

    def overzicht(self) -> dict[str, Any]:
        with self._open() as db:
            r = db.execute("SELECT count(*), min(start), max(start), sum(geschat LIKE '%inkoop%'), sum(beursprijs IS NULL) "
                           "FROM kwartier WHERE inkoop IS NOT NULL").fetchone()
        return {"aantal": r[0], "eerste": r[1], "laatste": r[2], "geschat": r[3] or 0, "zonder_prijs": r[4] or 0}


class Kwartieren:
    """Vult het bestand elk kwartier aan."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, hub: MshHub, prices: PriceCoordinator | None) -> None:
        self.hass, self.entry, self.hub, self.prices = hass, entry, hub, prices
        self.opslag = Opslag(hass.config.path(".storage", f"{DOMAIN}.kwartieren.db"))
        self.stand: dict[str, Any] | None = None       # overzicht voor de sensor; None = nog niets of niet gelukt
        self._slot = asyncio.Lock()
        self._beurs: dict[date, list[Slot]] = {}       # alleen gebruikt zonder dynamische stroomprijzen
        self._fout = False

    @callback
    def async_start(self) -> None:
        """Na het opstarten, en daarna een minuut na elk kwartier: dan is de statistiek van Home Assistant klaar."""
        @callback
        def ronde(_nu: HomeAssistant | datetime) -> None:
            self.entry.async_create_background_task(self.hass, self.async_bijwerken(), f"{DOMAIN}_kwartieren")

        self.entry.async_on_unload(async_at_started(self.hass, ronde))
        self.entry.async_on_unload(async_track_time_change(self.hass, ronde, minute=(1, 16, 31, 46), second=0))

    async def async_bijwerken(self) -> None:
        async with self._slot:
            try:
                if self.hub.p1:
                    await self._prijs_van_nu()
                    await self._kwh()
                    await self._prijzen()
                self.stand = await self.hass.async_add_executor_job(self.opslag.overzicht)
                self._fout = False
            except Exception:  # noqa: BLE001 - de volgende ronde haalt het in
                self.stand = None
                _LOGGER.log(logging.DEBUG if self._fout else logging.WARNING,
                            "Kwartieren bewaren lukte niet, over een kwartier opnieuw", exc_info=True)
                self._fout = True
        async_dispatcher_send(self.hass, SIGNAL_KWARTIEREN)

    # ---- kWh ----
    async def _bronnen(self) -> dict[str, list[str]]:
        """De tellers per soort: het net van de slimme meter, zon en batterij zoals ze in Energie staan."""
        uit: dict[str, list[str]] = {s: [] for s in SOORTEN}
        if self.hub.p1:
            uit["inkoop"], uit["verkoop"] = list(self.hub.p1.energy_import), list(self.hub.p1.energy_export)
            uit["inkoop_dal"], uit["verkoop_dal"] = list(self.hub.p1.dal_import), list(self.hub.p1.dal_export)
        for bron in await async_energy_sources(self.hass) or []:
            for soort, veld, sleutel in (("zon", "solar", "stat_energy_from"), ("batterij_uit", "battery", "stat_energy_from"),
                                         ("batterij_in", "battery", "stat_energy_to")):
                if bron.get("type") == veld and isinstance(sid := bron.get(sleutel), str) and sid not in uit[soort]:
                    uit[soort].append(sid)
        return {s: ids for s, ids in uit.items() if ids}

    async def _kwh(self) -> None:
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415

        recorder = get_instance(self.hass)
        bronnen = await self._bronnen()
        laatste = await self.hass.async_add_executor_job(self.opslag.laatste, list(bronnen))
        nu = int(dt_util.utcnow().timestamp())
        oudst = -(-(nu - recorder.keep_days * 86400) // KWARTIER) * KWARTIER
        vanaf = {s: max(oudst, t + KWARTIER) if (t := laatste[s]) is not None else oudst for s in bronnen}
        tot = nu // KWARTIER * KWARTIER
        per_soort = await recorder.async_add_executor_job(self._lees_statistiek, bronnen, vanaf, tot)
        await self.hass.async_add_executor_job(self.opslag.bewaar_kwh, per_soort)

    def _lees_statistiek(self, bronnen: dict[str, list[str]], vanaf: dict[str, int], tot: int) -> dict[str, Kwh]:
        """Tellerstanden op de kwartiergrenzen uit de statistiek van Home Assistant."""
        from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period  # noqa: PLC0415

        alle = {i for ids in bronnen.values() for i in ids}
        bekend = set(get_metadata(self.hass, statistic_ids=alle))
        # een teller die (nog) niets in de statistiek heeft, mag niet elke ronde alles opnieuw laten lezen
        begin = min((vanaf[s] for s, ids in bronnen.items() if bekend.intersection(ids)), default=tot)
        rijen = statistics_during_period(
            self.hass, dt_util.utc_from_timestamp(begin - VENSTER), dt_util.utc_from_timestamp(tot), bekend, "5minute",
            {"energy": "kWh"}, {"sum"}) if bekend else {}
        standen = {i: {int(r["start"]) + VENSTER: r["sum"] for r in rijen.get(i, []) if r.get("sum") is not None}
                   for i in bekend}
        grenzen = self._meter_leefde({t for s in standen.values() for t in s if t % KWARTIER == 0})
        uit: dict[str, Kwh] = {}
        for soort, ids in bronnen.items():
            if tellers := [standen[i] for i in ids if i in bekend]:
                if len(tellers) > 1 and soort not in ("inkoop", "verkoop"):    # tarief 1 en 2 komen altijd samen
                    binnen = {t for t in grenzen if t >= vanaf[soort]}
                    tellers = [vul_aan(s, binnen, tot) for s in tellers]
                uit[soort] = verdeel({t: tuple(s[t] for s in tellers) for t in grenzen
                                      if t >= vanaf[soort] and all(t in s for s in tellers)})
        return uit

    def _meter_leefde(self, grenzen: set[int]) -> set[int]:
        """Alleen grenzen waar de slimme meter vlak ervoor echt iets meldde. Stond Home Assistant uit, dan vult hij
        de statistiek achteraf met de oude stand. Zonder deze controle zou alles in het eerste kwartier erna vallen."""
        from homeassistant.components.recorder.db_schema import States, StatesMeta  # noqa: PLC0415
        from homeassistant.components.recorder.util import session_scope  # noqa: PLC0415
        from sqlalchemy import select  # noqa: PLC0415

        with session_scope(hass=self.hass, read_only=True) as sessie:
            meters = list(sessie.execute(select(StatesMeta.metadata_id).where(
                StatesMeta.entity_id.in_(self.hub.p1.watched))).scalars())
            return {t for t in grenzen if sessie.execute(
                select(States.state_id).where(
                    States.metadata_id.in_(meters), States.last_updated_ts >= t - VENSTER, States.last_updated_ts < t,
                    States.state.not_in((STATE_UNAVAILABLE, STATE_UNKNOWN))).limit(1)).first()}

    # ---- prijzen ----
    async def _prijs(self, start: datetime) -> dict[str, Any] | None:
        if self.prices is not None:
            return await self.prices.async_kwartierprijs(start)
        dag = local_today(start)
        if dag not in self._beurs:
            if (np_entry := nordpool_entry(self.hass)) is None:
                return None
            try:
                self._beurs[dag] = await async_fetch_day(self.hass, np_entry, dag)
            except HomeAssistantError as err:
                _LOGGER.debug("Beursprijzen van %s niet op te halen: %s", dag, err)
                self._beurs[dag] = []                    # deze ronde niet nog eens vragen
        slot = slot_at(self._beurs[dag], start)
        return None if slot is None else {**dict.fromkeys(PRIJZEN), "beursprijs": slot.market}

    async def _prijs_van_nu(self) -> None:
        """Aan het begin van het kwartier vastleggen: wijzigt de opslag straks, dan houdt dit kwartier zijn prijs."""
        vandaag = local_today()                          # wat niet lukte opnieuw proberen, en oude dagen vergeten
        self._beurs = {d: s for d, s in self._beurs.items() if s and d >= vandaag - timedelta(days=1)}
        nu = int(dt_util.utcnow().timestamp()) // KWARTIER * KWARTIER
        if prijs := await self._prijs(dt_util.utc_from_timestamp(nu)):
            await self.hass.async_add_executor_job(self.opslag.bewaar_prijzen, {nu: prijs})

    async def _prijzen(self) -> None:
        """Kwartieren zonder prijs alsnog invullen (eerste keer, of toen Nord Pool niet bereikbaar was)."""
        vanaf = int(dt_util.utcnow().timestamp()) - 30 * 86400
        prijzen = {}
        for start in await self.hass.async_add_executor_job(self.opslag.zonder_prijs, vanaf):
            if prijs := await self._prijs(dt_util.utc_from_timestamp(start)):
                prijzen[start] = prijs
        if prijzen:
            await self.hass.async_add_executor_job(self.opslag.bewaar_prijzen, prijzen)


def antwoord(rijen: list[dict[str, Any]], van: int, tot: int) -> dict[str, Any]:
    """Antwoord van de actie: totalen en de kwartieren, met de tijd zoals op de klok."""
    def som(kwh: str, prijs: str | None = None) -> float:
        return round(sum((r[kwh] or 0) * (1 if prijs is None else r[prijs] or 0) for r in rijen), 3 if prijs is None else 2)

    return {
        "totaal": {
            "inkoop_kwh": som("inkoop"), "verkoop_kwh": som("verkoop"),
            "inkoop_euro": som("inkoop", "inkoopprijs"), "verkoop_euro": som("verkoop", "verkoopprijs"),
            "kwartieren": len(rijen), "ontbreekt": max((tot - van) // KWARTIER - len(rijen), 0),
            "geschat": sum("inkoop" in r["geschat"] for r in rijen), "zonder_prijs": sum(r["inkoopprijs"] is None for r in rijen),
        },
        "kwartieren": [{**r, "start": dt_util.as_local(dt_util.utc_from_timestamp(r["start"])).isoformat(),
                        "geschat": r["geschat"].split()} for r in rijen],
    }


@callback
def async_setup_kwartieren_actie(hass: HomeAssistant) -> None:
    """Actie mijnslimhuis.kwartieren: de bewaarde kwartieren van een periode opvragen."""
    async def kwartieren(call: ServiceCall) -> dict[str, Any]:
        data = next((e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)
        if data is None or data.kwartieren is None:
            raise ServiceValidationError("Er worden geen kwartieren bewaard: Home Assistant houdt geen geschiedenis bij.")
        nu = dt_util.utcnow()
        van, tot = dt_util.as_utc(call.data["van"]), min(dt_util.as_utc(call.data.get("tot", nu)), nu)
        if not van < tot <= van + timedelta(days=MAX_DAGEN):
            raise ServiceValidationError(f"Kies een periode in het verleden van hooguit {MAX_DAGEN} dagen.")
        # alleen hele kwartieren die voorbij zijn
        a, b = -(-int(van.timestamp()) // KWARTIER) * KWARTIER, int(tot.timestamp()) // KWARTIER * KWARTIER
        return antwoord(await hass.async_add_executor_job(data.kwartieren.opslag.lees, a, b), a, b)

    hass.services.async_register(
        DOMAIN, "kwartieren", kwartieren, supports_response=SupportsResponse.ONLY,
        schema=vol.Schema({vol.Required("van"): cv.datetime, vol.Optional("tot"): cv.datetime}))
