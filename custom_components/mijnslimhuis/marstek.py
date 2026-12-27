"""Marstek Venus E (versie 1 en 2) via ons eigen kastje: een ESP32 op de RS485-poort, die met ESPHome in Home Assistant zit.

Lezen gaat uit de sensoren van het kastje, sturen met twee acties van het kastje:
- marstek_vermogen: zoveel W, positief is ontladen. Dit moet herhaald worden, ook als het gelijk blijft.
- marstek_teruggeven: de batterij regelt weer zelf, zoals voor het koppelen.
Hoort het kastje 30 seconden niets, dan geeft het de batterij uit zichzelf terug. Een Marstek houdt anders zijn laatste
opdracht vast. Het sjabloon van het kastje staat in mijnslimhuis-beheer (templates/marstek-esp32-devkit.yaml).
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .zendure import Rapport, ZendureFout

ESPHOME = "esphome"
VERMOGEN, TERUGGEVEN = "marstek_vermogen", "marstek_teruggeven"
HERHAAL = 8                                            # s; zo vaak dezelfde opdracht opnieuw, het kastje stopt na 30 s
WACHT = 3                                              # s
NIET_VAN_ONS = 99999                                   # W; de batterij luistert niet naar ons, wat we ook vroegen
STANDAARD_MAX = 800                                    # W; meer alleen als een elektricien het goedkeurde
MODEL = "Marstek Venus E"
EENHEID = {"kW": 1000, "Wh": 0.001}                    # iemand kan in Home Assistant een andere eenheid kiezen


class MarstekFout(ZendureFout):
    """Het kastje of de batterij is niet bereikbaar. Een soort ZendureFout, zodat de sturing beide merken gelijk behandelt."""


@dataclass(frozen=True)
class Gegevens(Rapport):
    inhoud: float | None = None                        # kWh


def _dienst(entry: ConfigEntry, actie: str) -> str:
    return f"{str(entry.data.get('device_name') or '').replace('-', '_')}_{actie}"


def kastjes(hass: HomeAssistant) -> dict[str, str]:
    """Kastjes die een Marstek kunnen aansturen: {serienummer: naam}. Oudere firmware heeft de acties niet en telt niet mee."""
    return {str(e.unique_id): e.title for e in hass.config_entries.async_entries(ESPHOME)
            if e.unique_id and hass.services.has_service(ESPHOME, _dienst(e, VERMOGEN))}


def herken(hass: HomeAssistant, sn: str) -> set[str]:
    """Alles waarmee een automatisering dit kastje kan aanwijzen: de entiteiten, hun register-id en het apparaat."""
    uit: set[str] = set()
    if entry := hass.config_entries.async_entry_for_domain_unique_id(ESPHOME, sn):
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
            uit |= {e.entity_id, e.id}
        uit |= {d.id for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)}
    return uit


class Marstek:
    def __init__(self, hass: HomeAssistant, sn: str) -> None:
        self._hass, self._sn = hass, sn
        self._gevraagd: int | None = None              # onze laatste opdracht, None als de batterij zelf regelt
        self._om = float("-inf")

    def _entry(self) -> ConfigEntry:
        entry = self._hass.config_entries.async_entry_for_domain_unique_id(ESPHOME, self._sn)
        if entry is None:
            raise MarstekFout("Het kastje van de Marstek zit niet meer in Home Assistant")
        return entry

    def _standen(self) -> dict[str, str]:
        """{naam zoals in de firmware: stand}. Hernoemen in Home Assistant maakt dus niet uit."""
        uit = {}
        for e in er.async_entries_for_config_entry(er.async_get(self._hass), self._entry().entry_id):
            st = self._hass.states.get(e.entity_id)
            if e.original_name and st and st.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                uit[e.original_name] = st.state
                if factor := EENHEID.get(st.attributes.get(ATTR_UNIT_OF_MEASUREMENT, "")):
                    with suppress(ValueError):
                        uit[e.original_name] = str(float(st.state) * factor)
        return uit

    def lees(self) -> Gegevens:
        s = self._standen()

        def getal(naam: str, anders: float | None = None) -> float:
            try:
                return float(s[naam])
            except (KeyError, ValueError) as err:
                if anders is None:
                    raise MarstekFout(f"Het kastje van de Marstek geeft geen {naam}") from err
                return anders

        if s.get("Verbinding") != STATE_ON:
            raise MarstekFout("Het kastje heeft geen contact met de Marstek")
        soc, zet = getal("Laadtoestand"), getal("Gevraagd vermogen")
        onder, boven = getal("Ontladen tot", 12), getal("Laden tot", 100)
        laden, ontladen = getal("Max laadvermogen", 0), getal("Max ontlaadvermogen", 0)
        if self._gevraagd is not None:
            if s.get("Mijn Slim Huis stuurt") != STATE_ON:
                zet = NIET_VAN_ONS
            elif self._past(zet, soc, onder, boven, laden, ontladen):
                zet = self._gevraagd
        return Gegevens(self._sn, MODEL, soc, getal("Regelvermogen"), int(zet), onder, boven, int(laden), int(ontladen),
                        round(getal("Accu inhoud", 0), 2) or None)

    def _past(self, zet: float, soc: float, onder: float, boven: float, laden: float, ontladen: float) -> bool:
        """Het kastje bewaakt zelf de grenzen van de batterij. Doet het daarom minder dan gevraagd, dan stuurt er geen ander."""
        w = self._gevraagd or 0
        if zet == 0:
            return w > 0 and soc <= onder + 1 or w < 0 and soc >= boven - 1
        return zet == max(-laden, min(ontladen, w))

    async def rapport(self) -> Gegevens:
        r = self.lees()
        if self._gevraagd is not None and monotonic() - self._om >= HERHAAL:
            await self._doe(VERMOGEN, vermogen=self._gevraagd)
            self._om = monotonic()
        return r

    async def vermogen(self, watt: int) -> None:
        self._gevraagd, self._om = watt, float("-inf")    # komt het niet aan, dan herhalen we deze en niet de vorige
        await self._doe(VERMOGEN, vermogen=watt)
        self._om = monotonic()

    async def teruggeven(self) -> None:
        """Lukt het niet, dan herhalen we ook niets meer en geeft het kastje de batterij na 30 seconden zelf terug."""
        self._gevraagd = None
        await self._doe(TERUGGEVEN)

    async def _doe(self, actie: str, **data: Any) -> None:
        try:
            async with asyncio.timeout(WACHT):
                await self._hass.services.async_call(ESPHOME, _dienst(self._entry(), actie), data, blocking=True)
        except (HomeAssistantError, TimeoutError) as err:
            raise MarstekFout("Het kastje van de Marstek neemt geen opdracht aan") from err
