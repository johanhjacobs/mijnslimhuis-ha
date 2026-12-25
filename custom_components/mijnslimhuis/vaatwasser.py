"""Slimme regels: een vaatwasser via Home Connect (Siemens, Bosch, Neff, ...) laten starten.

De klant ruimt hem in, kiest een programma, drukt op Remote Start en doet de deur dicht. Zonder Remote Start mag niemand
hem op afstand starten; dat bewaakt het apparaat zelf. Gaat de deur open, dan vervalt Remote Start vanzelf.

Bedien je hem een minuut of tien niet, dan gaat hij uit. Remote Start blijft dan aan, maar starten kan pas als hij weer
aanstaat. Dat doen we zelf, vlak voor de start.

De beheerder kiest alleen het apparaat. De entiteiten zoeken we op hun vaste Home Connect-naam, want de namen in Home
Assistant verschillen per taal en zijn te wijzigen.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .koppelen import WEG, KoppelFout, _roep

HOME_CONNECT = "home_connect"
TOESTEL = "toestel"                                    # sleutel in de koppeling: id van het apparaat

REMOTE_START = "BSH.Common.Status.RemoteControlStartAllowed"
TOESTAND = "BSH.Common.Status.OperationState"
DEUR = "BSH.Common.Status.DoorState"
PROGRAMMA = "BSH.Common.Root.SelectedProgram"
AANUIT = "BSH.Common.Setting.PowerState"
NODIG = (REMOTE_START, TOESTAND, PROGRAMMA)

BEZIG = ("delayedstart", "run", "pause", "actionrequired", "aborting")


@dataclass(frozen=True)
class Stand:
    """Hoe de vaatwasser er nu bij staat. None = weten we niet (hij is uit of niet bereikbaar)."""

    remote_start: bool | None = None
    toestand: str | None = None
    deur_open: bool = False
    programma: str | None = None
    aan: bool | None = None                            # None = dit apparaat zegt het niet

    @property
    def bezig(self) -> bool:
        return self.toestand in BEZIG


@callback
def entiteiten(hass: HomeAssistant, toestel: str) -> dict[str, str]:
    """Vaste Home Connect-naam -> entiteit, van dit apparaat."""
    uit: dict[str, str] = {}
    for e in er.async_entries_for_device(er.async_get(hass), toestel):
        if e.platform != HOME_CONNECT:
            continue
        for wat in (*NODIG, DEUR, AANUIT):
            if e.unique_id.endswith(f"-{wat}"):
                uit[wat] = e.entity_id
    return uit


@callback
def is_vaatwasser(hass: HomeAssistant, toestel: str) -> bool:
    e = er.async_get(hass).async_get(entiteiten(hass, toestel).get(PROGRAMMA, ""))
    return e is not None and any(str(o).startswith("dishcare_") for o in (e.capabilities or {}).get("options", []))


@callback
def vaatwassers(hass: HomeAssistant) -> list[str]:
    """Alle vaatwassers die Home Connect kent."""
    return [d.id for d in dr.async_get(hass).devices.values()
            if any(i[0] == HOME_CONNECT for i in d.identifiers) and is_vaatwasser(hass, d.id)]


@callback
def stand(hass: HomeAssistant, toestel: str) -> Stand:
    e = entiteiten(hass, toestel)

    def lees(wat: str) -> str | None:
        st = hass.states.get(e.get(wat, ""))
        return None if st is None or st.state in WEG else st.state

    start = lees(REMOTE_START)
    aan = lees(AANUIT)
    return Stand(None if start is None else start == "on", lees(TOESTAND), lees(DEUR) == "open", lees(PROGRAMMA),
                 None if aan is None else aan == "on")


async def zet_aan(hass: HomeAssistant, toestel: str) -> None:
    """Weer aanzetten nadat hij vanzelf uitging. Daarna heeft hij even nodig voor hij te starten is."""
    await _roep(hass, "switch", "turn_on", {"entity_id": entiteiten(hass, toestel)[AANUIT]}, Context())


async def start(hass: HomeAssistant, toestel: str, programma: str | None = None) -> None:
    """Het gekozen programma nu starten. Gooit KoppelFout met een duidelijke reden als dat niet kan.

    programma = wat er gekozen was toen hij klaargezet werd; na uit en weer aan kan dat een ander zijn."""
    nu = stand(hass, toestel)
    if nu.remote_start is None:
        raise KoppelFout("De vaatwasser is niet bereikbaar")
    if nu.bezig:
        raise KoppelFout("De vaatwasser is al bezig")
    if nu.deur_open:
        raise KoppelFout("De deur staat open")
    if not nu.remote_start:
        raise KoppelFout("Remote Start staat uit")
    if programma and nu.programma != programma:
        await _roep(hass, "select", "select_option",
                    {"entity_id": entiteiten(hass, toestel)[PROGRAMMA], "option": programma}, Context())
    data: dict[str, Any] = {"device_id": toestel}
    if hass.services.has_service(HOME_CONNECT, "start_selected_program"):
        dienst = "start_selected_program"              # neemt ook de extra's mee die op het apparaat gekozen zijn
    else:                                              # oudere Home Assistant
        if (programma := programma or nu.programma) is None:
            raise KoppelFout("Er is geen programma gekozen")
        dienst = "set_program_and_options"
        data |= {"affects_to": "active_program", "program": programma}
    await _roep(hass, HOME_CONNECT, dienst, data, Context())
