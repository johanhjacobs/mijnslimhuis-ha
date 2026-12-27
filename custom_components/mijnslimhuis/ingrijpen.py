"""Slimme regels: zelf ingrijpen, vanaf de kiosk of de pagina Slimme regels.

Per apparaat een paar keuzes in gewone taal, met erbij wat er dan gebeurt en tot wanneer. Alles loopt vanzelf af; daarna
regelt Mijn Slim Huis het weer. De keuzes maken we hier, zodat het scherm alleen toont wat op dit moment echt kan, en
`doe` neemt niets anders aan.

De kiosk is verder een alleen-lezen gebruiker met een simpel wachtwoord. Hij mag dit en niets anders, en alleen zolang
hij op alleen thuisnetwerk staat en de beheerder het niet heeft uitgezet.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import regels
from .const import DOMAIN
from .koppelen import KoppelFout
from .regels import AAN, HOGER, LAGER, NORMAAL, UIT, VERBRUIKERS, Beeld

if TYPE_CHECKING:
    from .regelaar import Regel, Regelaar

KLAAR, START, LATER, NIET, AUTOMATISCH = "klaar", "start", "later", "niet", "automatisch"
MET_DE_HAND = {"aan": AAN, "uit": UIT, "extra": HOGER, "zuinig": LAGER}
WARMTE_DUUR = timedelta(hours=3)
KAN_STARTEN = ("niet_klaargezet", "wacht", "geen_prijs", "remote_opnieuw", "overgeslagen", "groen", "inkoop_negatief")


def duur(r: Regel) -> timedelta:
    return regels.NU_AAN.get(r.soort, WARMTE_DUUR)


def _straks(r: Regel, b: Beeld) -> regels.Blokje | None:
    """Het goedkope blok waar dit apparaat nu op wacht."""
    begin = r.besluit.tot if r.besluit and not r.hand else None
    return next((g for g in (*b.groen, *b.verwacht) if g.begin == begin and begin > b.nu), None)


def later(r: Regel, b: Beeld) -> datetime | None:
    """Vaatwasser: begin van het goedkope blok na dat waar hij nu op wacht."""
    if (nu := _straks(r, b)) is None:
        return None
    return min((g.begin for g in (*b.groen, *b.verwacht) if g.begin >= nu.eind), default=None)


def _prijzen(b: Beeld, straks: datetime | None) -> str:
    """Wat eerder starten uitmaakt, in gewone taal."""
    def ct(t: datetime) -> str | None:
        p = next((p for p in b.prijzen if p.begin <= t < p.eind), None)
        return None if p is None else f"{p.inkoop * 100:.0f} ct".replace("-", "−")

    if (nu := ct(b.nu)) is None:
        return ""
    dan = ct(straks) if straks else None
    return f" Stroom kost nu {nu}" + (f" en {b.om(straks)} {dan}." if dan else ".")


def keuzes(r: Regel, b: Beeld) -> list[dict[str, str]]:
    """Wat de bewoner nu kan doen: {wat, naam, icoon, uitleg, zeker (vraag vooraf, mag leeg)}."""
    d, uit = r.besluit, []

    def erbij(wat: str, naam: str, icoon: str, uitleg: str, zeker: str = "") -> None:
        uit.append({"wat": wat, "naam": naam, "icoon": f"mdi:{icoon}", "uitleg": uitleg, "zeker": zeker})

    if d is None or not r.aan or d.reden == "uit" or (r.hand and r.hand.get("test")):
        return uit
    straks = _straks(r, b)
    if r.soort == regels.VAATWASSER:
        if r.met_knop and not r.nieuwe_vaat and d.reden == "niet_klaargezet":
            dan = regels.vaatwasser(b)
            uitleg = (f"Er zit een blokje in. Start vanzelf {b.om(dan.tot)}, als stroom goedkoop is." if dan.reden == "wacht" and dan.tot
                      else "Er zit een blokje in. Start vanzelf zodra stroom goedkoop is.")
            erbij(KLAAR, "Zet klaar", "check", uitleg,
                  "Stroom is nu goedkoop, dus hij begint meteen. Zit het blokje erin?" if dan.stand == AAN and not r.meekijken else "")
        if r.met_knop and r.nieuwe_vaat and d.reden not in KAN_STARTEN:
            erbij(NIET, "Toch niet", "close", "Start dan niet vanzelf. Klaarzetten kan later opnieuw.")
        if d.reden not in KAN_STARTEN:
            return uit
        erbij(START, "Nu starten", "play", "Begint meteen." + _prijzen(b, d.tot if d.reden == "wacht" else None),
              f"{r.titel} nu starten?")
        if r.met_knop and r.nieuwe_vaat:
            if not r.meekijken and d.reden == "wacht" and (t := later(r, b)) is not None:
                erbij(LATER, "Later starten", "clock-outline", f"Start {b.om(t)}, in het goedkope blok daarna.")
            if r.sla_over and not r.meekijken:
                erbij(AUTOMATISCH, "Weer automatisch", "auto-mode", "Start in het eerstvolgende goedkope blok.")
            erbij(NIET, "Toch niet", "close", "Start dan niet vanzelf. Klaarzetten kan later opnieuw.")
            return uit
        if r.meekijken or r.met_knop:
            return uit
        if d.reden == "wacht":
            if (t := later(r, b)) is not None:
                erbij(LATER, "Later starten", "clock-outline", f"Start {b.om(t)}, in het goedkope blok daarna.")
            erbij(NIET, "Deze keer niet", "close", "Start nu niet vanzelf. De volgende vaat weer wel.")
        if r.sla_over:
            erbij(AUTOMATISCH, "Weer automatisch", "auto-mode", "Start in het eerstvolgende goedkope blok.")
        return uit
    if r.meekijken or r.soort not in (*VERBRUIKERS, regels.WARMTE):
        return uit
    stand, tot = r.hand["stand"] if r.hand else d.stand, b.tijd(b.nu + duur(r))
    if r.soort == regels.WARMTE:
        doel = r.doelen() or {}
        graden = {s: f" ({regels.graden(doel[s], doel)})" if s in doel else "" for s in (HOGER, LAGER)}
        if stand != HOGER:
            erbij("extra", f"Nu extra warm{graden[HOGER]}", "thermometer-chevron-up", f"Tot {tot}, daarna weer automatisch.")
        if stand != LAGER:
            erbij("zuinig", f"Nu zuinig{graden[LAGER]}", "thermometer-chevron-down", f"Tot {tot}, daarna weer automatisch.")
        if straks:
            erbij(NIET, "Deze keer niet", "close", f"Blijft gewoon, ook {b.om(straks.begin)}. Daarna weer automatisch.")
    else:
        if stand != AAN:
            erbij("aan", "Nu aan", "power", f"Tot {tot}, daarna weer automatisch." + _prijzen(b, d.tot if straks else None))
        else:
            erbij("uit", "Nu uit", "stop", f"Tot {tot}, daarna weer automatisch.")
        if straks and stand == UIT:
            erbij(NIET, "Deze keer niet", "close", f"Gaat {b.om(straks.begin)} niet aan. Daarna weer automatisch.")
    if r.hand:
        erbij(AUTOMATISCH, "Weer automatisch", "auto-mode", "Mijn Slim Huis regelt het weer, vanaf nu.")
    return uit


async def doe(regelaar: Regelaar, r: Regel, wat: str) -> None:
    """Een keuze uitvoeren. Gooit KoppelFout als die nu niet (meer) kan."""
    b = regelaar.beeld(r.uren)
    if not regelaar.aan or wat not in {k["wat"] for k in keuzes(r, b)}:
        raise KoppelFout("Dat kan nu niet meer")
    straks = _straks(r, b)
    if wat == START:
        await regelaar.nu_starten(r)
        return
    if wat == KLAAR or (wat == NIET and r.met_knop):
        regelaar.zet_klaar(r, wat == KLAAR)
        return
    if r.soort == regels.VAATWASSER:
        regelaar.sla_over(r, {LATER: later(r, b), NIET: datetime.max.replace(tzinfo=dt_util.UTC)}.get(wat))
        return
    if wat == AUTOMATISCH:
        regelaar.met_de_hand(r, None)
    elif wat == NIET:
        regelaar.met_de_hand(r, NORMAAL if r.soort == regels.WARMTE else UIT, straks.eind)
    else:
        regelaar.met_de_hand(r, MET_DE_HAND[wat], b.nu + duur(r))


# ---- vanaf het scherm ----

async def _mag(hass: HomeAssistant, user: User, sid: str) -> bool:
    from .kiosk import async_kiosk_mag, is_kiosk  # noqa: PLC0415
    from .regel_entiteiten import uid  # noqa: PLC0415

    if is_kiosk(user):
        return await async_kiosk_mag(hass, user)
    eid = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, uid(sid, "status"))
    return eid is not None and user.permissions.check_entity(eid, POLICY_CONTROL)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/regel/doe", vol.Required("regel"): str, vol.Required("wat"): str})
@websocket_api.async_response
async def ws_doe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if not await _mag(hass, connection.user, msg["regel"]):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Dit mag niet vanaf dit scherm")
        return
    regelaar = next((e.runtime_data.regelaar for e in hass.config_entries.async_loaded_entries(DOMAIN)), None)
    r = regelaar.regels.get(msg["regel"]) if regelaar else None
    if r is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Dit apparaat is er niet meer")
        return
    try:
        await doe(regelaar, r, msg["wat"])
    except KoppelFout as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"])


@callback
def async_setup_ingrijpen(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_doe)
