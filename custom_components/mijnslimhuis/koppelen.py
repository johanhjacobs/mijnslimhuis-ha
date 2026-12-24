"""Slimme regels: het echte schakelen, met wat de beheerder gekoppeld heeft.

Een koppeling kent twee posities, "in" en "uit". Voor een verbruiker is "in" aan en "uit" uit. Voor zonnepanelen en
de batterij is "in" ingrijpen en "uit" weer gewoon. Verwarming heeft er drie: hoger, normaal, lager.

Twee afspraken die voor alles gelden:
- Wat we veranderen, onthouden we eerst, en dat zetten we later precies zo terug (geheugen).
- Heeft iemand het intussen zelf anders gezet, dan blijven we eraf. De hand wint.
"""
from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config

from .const import DOMAIN
from .regels import AAN, BEPERKT, HOGER, LADEN, LAGER, NORMAAL, UIT

# sleutels in de gegevens van een apparaat (config subentry)
SOORT, NAAM, ENTITEIT, WANNEER = "soort", "naam", "entiteit", "wanneer"
WAARDE_IN, WAARDE_UIT = "waarde_in", "waarde_uit"      # stand of getal bij in en uit; uit weggelaten = onthouden
TERUG_KNOP = "terug_knop"                              # bij knoppen: de knop die het weer terugzet
ACTIES_IN, ACTIES_UIT = "acties_in", "acties_uit"
GRADEN_HOGER, GRADEN_LAGER = "graden_hoger", "graden_lager"
GRADEN_GEWOON = "graden_gewoon"                        # vaste gewone temperatuur; weggelaten = zoals het stond
EXTRA, EXTRA_WAARDE = "extra", "extra_waarde"          # tweede instelling, bv. laadvermogen van de batterij
VERMOGEN, VERMOGEN_SENSOR, ALLEEN_ALS = "vermogen", "vermogen_sensor", "alleen_als"
PANELEN_MANIER, BERICHT_NAAR = "manier", "bericht_naar"

AAN_UIT = ("switch", "input_boolean", "light", "fan")
KEUZE = ("select", "input_select")
GETAL = ("number", "input_number")
KNOP = ("button", "input_button", "script", "scene")
WARM = ("climate", "water_heater")
TIMEOUT = 20                                           # seconden; een cloudkoppeling mag traag zijn, niet hangen
WEG = (STATE_UNAVAILABLE, STATE_UNKNOWN)


class KoppelFout(HomeAssistantError):
    """Schakelen lukte niet; de tekst is voor op het dashboard."""


def domein(entiteit: str | None) -> str:
    return (entiteit or "").split(".")[0]


def _getal(waarde: Any) -> float | None:
    try:
        return float(waarde)
    except (TypeError, ValueError):
        return None


def zelfde(a: Any, b: Any) -> bool:
    x, y = _getal(a), _getal(b)
    return abs(x - y) < 0.051 if x is not None and y is not None else str(a) == str(b)


def _toestand(hass: HomeAssistant, entiteit: str) -> State:
    st = hass.states.get(entiteit)
    if st is None:
        raise KoppelFout(f"{entiteit} bestaat niet (meer)")
    if st.state == STATE_UNAVAILABLE:
        raise KoppelFout(f"{st.name} is niet bereikbaar")
    return st


async def _roep(hass: HomeAssistant, dienst_domein: str, dienst: str, data: dict[str, Any], context: Context) -> None:
    try:
        async with asyncio.timeout(TIMEOUT):
            await hass.services.async_call(dienst_domein, dienst, data, blocking=True, context=context)
    except TimeoutError as err:
        raise KoppelFout("Geen antwoord van het apparaat") from err
    except HomeAssistantError as err:
        raise KoppelFout(str(err) or type(err).__name__) from err
    except Exception as err:  # noqa: BLE001 - fouten van andermans integratie mogen de andere apparaten niet raken
        raise KoppelFout(f"{type(err).__name__}: {err}") from err


async def _zet_waarde(hass: HomeAssistant, entiteit: str, waarde: Any, context: Context) -> None:
    """Eén entiteit op een waarde zetten: on/off, een keuze of een getal."""
    d = domein(entiteit)
    doel = {"entity_id": entiteit}
    if d in AAN_UIT:
        await _roep(hass, "homeassistant", "turn_on" if waarde == "on" else "turn_off", doel, context)
    elif d in KEUZE:
        await _roep(hass, d, "select_option", {**doel, "option": str(waarde)}, context)
    elif d in GETAL:
        await _roep(hass, d, "set_value", {**doel, "value": float(waarde)}, context)
    elif d in WARM:
        await _roep(hass, d, "set_temperature", {**doel, "temperature": float(waarde)}, context)
    else:
        raise KoppelFout(f"Met {entiteit} kan niet geschakeld worden")


def _nu(st: State) -> Any:
    return st.attributes.get("temperature") if domein(st.entity_id) in WARM else st.state


async def _in(hass: HomeAssistant, entiteit: str, waarde: Any, vast_uit: bool, geheugen: dict[str, Any],
              context: Context) -> None:
    st = _toestand(hass, entiteit)
    if not vast_uit and entiteit not in geheugen and st.state not in WEG:
        geheugen[entiteit] = {"was": _nu(st), "gezet": waarde}
    if not zelfde(_nu(st), waarde):
        await _zet_waarde(hass, entiteit, waarde, context)


async def _terug(hass: HomeAssistant, entiteit: str, geheugen: dict[str, Any], context: Context) -> None:
    """Terug naar wat het was, tenzij iemand het intussen zelf anders zette."""
    if (oud := geheugen.get(entiteit)) is None:
        return
    st = _toestand(hass, entiteit)
    if zelfde(_nu(st), oud["gezet"]):
        was = oud["was"]
        if zelfde(was, oud["gezet"]) and domein(entiteit) in AAN_UIT:
            was = "off" if oud["gezet"] == "on" else "on"      # stond al zo voor we begonnen: gewoon is het tegendeel
        if not zelfde(was, oud["gezet"]):
            await _zet_waarde(hass, entiteit, was, context)
    geheugen.pop(entiteit, None)


async def _acties(hass: HomeAssistant, acties: list[dict[str, Any]], naam: str, context: Context) -> None:
    try:
        async with asyncio.timeout(TIMEOUT * 3):
            stappen = await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(acties))
            await Script(hass, stappen, naam, DOMAIN).async_run(context=context)
    except TimeoutError as err:
        raise KoppelFout("De eigen acties duurden te lang") from err
    except Exception as err:  # noqa: BLE001
        raise KoppelFout(f"Eigen acties: {err}") from err


async def _temperatuur(hass: HomeAssistant, k: dict[str, Any], stand: str, geheugen: dict[str, Any],
                       context: Context) -> bool:
    """Gewenste temperatuur iets hoger of lager. False = nu niet mogelijk (staat uit), later opnieuw kijken."""
    entiteit = k[ENTITEIT]
    st = _toestand(hass, entiteit)
    warm = domein(entiteit) in WARM
    nu = _getal(_nu(st))
    oud = geheugen.get(entiteit)
    if warm and (st.state in ("off", *WEG) or nu is None):
        return stand == NORMAAL and oud is None            # uit is uit: nooit een airco of ketel aanzetten
    if nu is None:
        raise KoppelFout(f"{st.name} heeft nu geen waarde")
    ongemoeid = oud is not None and zelfde(nu, oud["gezet"])
    vast = _getal(k.get(GRADEN_GEWOON))                    # dan kan een andere integratie de basis niet verschuiven
    if stand == NORMAAL:
        if vast is not None:
            if not zelfde(vast, nu):
                await _zet_waarde(hass, entiteit, vast, context)
        elif ongemoeid and not zelfde(oud["was"], nu):
            await _zet_waarde(hass, entiteit, oud["was"], context)
        geheugen.pop(entiteit, None)
        return True
    basis = vast if vast is not None else float(oud["was"]) if ongemoeid else nu         # zelf veranderd: dat is voortaan de basis
    erbij = float(k[GRADEN_HOGER]) if stand == HOGER else -float(k[GRADEN_LAGER])
    if domein(entiteit) == "climate" and st.state == "cool":
        erbij = -erbij                                     # koelen: "extra" is juist kouder
    laagste, hoogste = (("min_temp", "max_temp") if warm else ("min", "max"))
    doel = basis + erbij
    if (m := _getal(st.attributes.get(laagste))) is not None:
        doel = max(doel, m)
    if (m := _getal(st.attributes.get(hoogste))) is not None:
        doel = min(doel, m)
    doel = round(doel, 2)
    geheugen[entiteit] = {"was": basis, "gezet": doel}
    if not zelfde(doel, nu):
        await _zet_waarde(hass, entiteit, doel, context)
    return True


async def zet(hass: HomeAssistant, k: dict[str, Any], stand: str, geheugen: dict[str, Any]) -> bool:
    """Zet het gekoppelde apparaat in deze stand. True als het klaar is, False om het later nog eens te proberen.
    Gooit KoppelFout als het niet lukt. Past geheugen aan."""
    context = Context()
    if stand in (HOGER, LAGER) or (stand == NORMAAL and GRADEN_HOGER in k):
        return await _temperatuur(hass, k, stand, geheugen, context)
    erin = stand in (AAN, BEPERKT, LADEN)
    if ACTIES_IN in k:
        await _acties(hass, k[ACTIES_IN] if erin else k[ACTIES_UIT], k.get(NAAM, "Slimme regel"), context)
        return True
    entiteit = k[ENTITEIT]
    if domein(entiteit) in KNOP:
        knop = entiteit if erin else k[TERUG_KNOP]
        _toestand(hass, knop)
        d = domein(knop)
        await _roep(hass, d, "press" if d in ("button", "input_button") else "turn_on", {"entity_id": knop}, context)
        return True
    vast_uit = k.get(WAARDE_UIT) is not None
    if erin:
        if k.get(EXTRA):                                   # eerst het vermogen, dan pas de stand
            await _in(hass, k[EXTRA], k[EXTRA_WAARDE], False, geheugen, context)
        await _in(hass, entiteit, k[WAARDE_IN], vast_uit, geheugen, context)
        return True
    if vast_uit:
        st = _toestand(hass, entiteit)
        if not zelfde(_nu(st), k[WAARDE_UIT]):
            await _zet_waarde(hass, entiteit, k[WAARDE_UIT], context)
    else:
        await _terug(hass, entiteit, geheugen, context)
    if k.get(EXTRA):
        await _terug(hass, k[EXTRA], geheugen, context)
    return True


def staat_uit(hass: HomeAssistant, k: dict[str, Any]) -> bool:
    """Staat een verbruiker nu al uit? (alleen te zeggen als de beheerder een vaste stand voor uit koos)"""
    st = hass.states.get(k.get(ENTITEIT) or "")
    return st is not None and st.state not in WEG and k.get(WAARDE_UIT) is not None and zelfde(_nu(st), k[WAARDE_UIT])


def anders_gezet(hass: HomeAssistant, k: dict[str, Any], stand: str) -> bool:
    """Staat een verbruiker nu anders dan wij hem gezet hebben? (iemand deed het met de hand)"""
    if stand not in (AAN, UIT) or ENTITEIT not in k or k.get(WAARDE_UIT) is None:
        return False
    st = hass.states.get(k[ENTITEIT])
    if st is None or st.state in WEG:
        return False
    return not zelfde(_nu(st), k[WAARDE_IN] if stand == AAN else k[WAARDE_UIT])


async def stuur(hass: HomeAssistant, naar: list[str], titel: str, tekst: str) -> None:
    """Bericht naar telefoons (notify-diensten en notify-entiteiten)."""
    fout: KoppelFout | None = None
    for doel in naar:
        try:
            if hass.states.get(doel) is not None:
                await _roep(hass, "notify", "send_message", {"entity_id": doel, "title": titel, "message": tekst}, Context())
            else:
                await _roep(hass, "notify", doel.removeprefix("notify."), {"title": titel, "message": tekst}, Context())
        except KoppelFout as err:
            fout = err
    if fout:
        raise fout
