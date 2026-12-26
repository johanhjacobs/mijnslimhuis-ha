"""Zendure SolarFlow (zenSDK) rechtstreeks over het eigen netwerk: lezen en het vermogen zetten.

Beschrijving van Zendure: https://github.com/Zendure/zenSDK. Het adres geeft alles terug op /properties/report, en neemt
opdrachten aan op /properties/write. Met smartMode 1 bewaart de batterij opdrachten alleen in het werkgeheugen: zo slijt
het vaste geheugen niet van een opdracht per paar seconden. Met smartMode 0 onthoudt hij ze ook na stroomuitval.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

WACHT = ClientTimeout(total=3)
KOP = {"Content-Encoding": "identity"}
LADEN, ONTLADEN = 1, 2                                 # acMode


class ZendureFout(Exception):
    """Niet bereikbaar, of geen Zendure met lokale besturing."""


@dataclass(frozen=True)
class Rapport:
    sn: str
    model: str
    soc: float                                         # %
    vermogen: float                                    # W, positief is ontladen
    zet: int                                           # W die nu is ingesteld, positief is ontladen
    onder: float                                       # %
    boven: float                                       # %
    max_laden: int                                     # W
    max_ontladen: int                                  # W


def lees(data: Any) -> Rapport:
    """Het antwoord van de batterij. minSoc en socSet staan er in tienden van procenten in."""
    try:
        p = data["properties"]
        zet = int(p.get("outputLimit") or 0) if int(p.get("acMode") or 0) == ONTLADEN else -int(p.get("inputLimit") or 0)
        return Rapport(
            str(data["sn"]), str(data.get("product") or "Zendure"), float(p["electricLevel"]),
            float(p.get("outputHomePower") or 0) - float(p.get("gridInputPower") or 0), zet,
            float(p.get("minSoc") or 0) / 10, float(p.get("socSet") or 1000) / 10,
            int(p.get("chargeMaxLimit") or 0), int(p.get("inverseMaxPower") or 0))
    except (KeyError, TypeError, ValueError) as err:
        raise ZendureFout("Dit adres geeft geen gegevens van een Zendure") from err


def opdracht(watt: int) -> dict[str, int]:
    if watt < 0:
        return {"smartMode": 1, "acMode": LADEN, "outputLimit": 0, "inputLimit": -watt}
    if watt > 0:
        return {"smartMode": 1, "acMode": ONTLADEN, "outputLimit": watt, "inputLimit": 0}
    return {"smartMode": 1, "outputLimit": 0, "inputLimit": 0}


RUST = {"smartMode": 0, "outputLimit": 0, "inputLimit": 0}      # blijft ook na stroomuitval stil staan


@dataclass(frozen=True)
class Snelheid:
    """Hoe snel een batterij een opdracht volgt."""

    wacht: float                                       # s tot hij begint
    helling: float                                     # W per seconde daarna


def snelheid(punten: list[tuple[float, float]], doel: float) -> Snelheid | None:
    """Uit (seconden na de opdracht, W) van stil naar doel, allebei positief. None als hij niet ver genoeg kwam."""
    begin = next(((t, w) for t, w in punten if w >= doel * 0.1), None)
    eind = next(((t, w) for t, w in punten if w >= doel * 0.9), None)
    if begin is None or eind is None:
        return None
    if begin == eind:                                  # in één keer op vermogen: reken vanaf het vorige punt
        begin = max((p for p in punten if p[0] < eind[0]), default=(0.0, 0.0))
    helling = (eind[1] - begin[1]) / max(eind[0] - begin[0], 1.0)
    return Snelheid(round(max(0.0, begin[0] - begin[1] / helling), 1), round(helling))


class Zendure:
    def __init__(self, sessie: ClientSession, adres: str) -> None:
        self._sessie, self._url = sessie, f"http://{adres}/properties"

    async def rapport(self) -> Rapport:
        try:
            async with self._sessie.get(f"{self._url}/report", timeout=WACHT) as r:
                r.raise_for_status()
                return lees(await r.json(content_type=None))
        except (ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            raise ZendureFout("De batterij is niet bereikbaar") from err

    async def schrijf(self, sn: str, wat: dict[str, int]) -> None:
        try:
            async with self._sessie.post(f"{self._url}/write", json={"sn": sn, "properties": wat}, headers=KOP, timeout=WACHT) as r:
                r.raise_for_status()
        except (ClientError, asyncio.TimeoutError, OSError) as err:
            raise ZendureFout("De batterij neemt geen opdracht aan") from err
