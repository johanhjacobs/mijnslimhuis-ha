"""Slimme regels: het echte schakelen, met wat de beheerder gekoppeld heeft.

Een koppeling kent twee posities, "in" en "uit". Voor een verbruiker is "in" aan en "uit" uit. Voor zonnepanelen en
de batterij is "in" ingrijpen en "uit" weer gewoon. Verwarming heeft er drie: hoger, normaal, lager.

Twee afspraken die voor alles gelden:
- Wat we veranderen, onthouden we eerst, en dat zetten we later precies zo terug (geheugen).
- Heeft iemand het intussen zelf anders gezet, dan blijven we eraf. De hand wint.
"""
from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.script import Script, async_validate_actions_config

from .const import DOMAIN
from .regels import AAN, BATTERIJ, BEPERKT, HOGER, LADEN, LAGER, NORMAAL, UIT, WARMTE, ZON

# sleutels in de gegevens van een apparaat (config subentry)
SOORT, NAAM, ENTITEIT, WANNEER = "soort", "naam", "entiteit", "wanneer"
WAARDE_IN, WAARDE_UIT = "waarde_in", "waarde_uit"      # stand of getal bij in en uit; uit weggelaten = onthouden
TERUG_KNOP = "terug_knop"                              # bij knoppen: de knop die het weer terugzet
ACTIES_IN, ACTIES_UIT = "acties_in", "acties_uit"
GRADEN_HOGER, GRADEN_LAGER = "graden_hoger", "graden_lager"
# geen thermostaat maar een getal of warmwatertoestel: drie losse temperaturen, die de bewoner zelf kan wijzigen
DOEL_GROEN, DOEL_GEWOON, DOEL_ROOD = "doel_groen", "doel_gewoon", "doel_rood"
DOEL = {HOGER: DOEL_GROEN, NORMAAL: DOEL_GEWOON, LAGER: DOEL_ROOD}
LAAGSTE, HOOGSTE = "laagste", "hoogste"                # grenzen van de beheerder, mag leeg blijven
EXTRA, EXTRA_WAARDE = "extra", "extra_waarde"          # tweede instelling, bv. laadvermogen van de batterij
VERMOGEN, ALLEEN_ALS = "vermogen", "alleen_als"
VERMOGEN_SENSOR = "vermogen_sensor"                    # tot en met proef12, nu RESULTAAT
RESULTAAT = "resultaat"                                # sensor die laat zien wat het oplevert; None = bewust geen
RESULTAAT_WAARDE = "resultaat_waarde"                  # is dat een thermostaat: welke van de twee temperaturen?
GEMETEN, INGESTELD = "gemeten", "ingesteld"
PANELEN_MANIER, BERICHT_NAAR = "manier", "bericht_naar"
TOESTEL = "toestel"                                    # bij Home Connect: id van het apparaat
VERWARMING = "Verwarming"                              # standaardnaam bij het koppelen
WARM_WATER = "hot_water"                               # zo noemt Luxtronik het als de warmtepomp warm water maakt
VERWARMT, ONTDOOIT = "heating", "defrost"               # en dit als hij het huis verwarmt of zichzelf ontdooit
DEELT = "deelt_warmtepomp"                             # verwarming: zelfde warmtepomp als het warme water? Leeg = ja
KLAARZETTEN, REMOTE, KNOPJE = "klaarzetten", "remote", "knop"   # vaatwasser: waaraan zien we een nieuwe vaat? Leeg = remote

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


def metingen(hass: HomeAssistant, k: dict[str, Any]) -> list[dict[str, Any]]:
    """Wat er in de geschiedenis te tekenen is: wat we instellen (als dat een getal is) en het resultaat (uitgang).
    trap = blijft gelijk tot de volgende wijziging."""
    entiteit, uitgang = k.get(ENTITEIT), resultaat(hass, k)
    warm = domein(entiteit) in WARM
    uit: list[dict[str, Any]] = []
    if k[SOORT] == WARMTE:
        uit.append({"id": entiteit, "naam": "Ingesteld", "trap": True, **({"attr": "temperature"} if warm else {})})
    if not uitgang and k[SOORT] == WARMTE and warm:    # een thermostaat meet zelf al
        uitgang = entiteit
    if not uitgang:
        return uit
    if domein(uitgang) not in WARM:
        return [*uit, {"id": uitgang, "uitgang": True}]
    gemeten = {"id": uitgang, "attr": "current_temperature", "uitgang": True}
    if k.get(RESULTAAT_WAARDE) != INGESTELD:
        return [*uit, gemeten]
    if uit and uitgang == entiteit:                    # dezelfde thermostaat: beide in de grafiek, de ingestelde op de kaart
        return [{**uit[0], "kaart": True}, gemeten]
    return [*uit, {"id": uitgang, "attr": "temperature", "naam": "Thermostaat ingesteld", "trap": True, "uitgang": True}]


def resultaat(hass: HomeAssistant, k: dict[str, Any]) -> str | None:
    """De sensor die laat zien wat het schakelen oplevert. Koppelingen van voor deze keuze krijgen ons voorstel."""
    if RESULTAAT in k:
        return k[RESULTAAT]
    return k.get(VERMOGEN_SENSOR) or voorstel(hass, k)


def voorstel(hass: HomeAssistant, k: dict[str, Any]) -> str | None:
    """Een resultaatsensor die er overduidelijk bij hoort: de enige van die soort op hetzelfde apparaat."""
    reg = er.async_get(hass)
    if k[SOORT] in (ZON, BATTERIJ):
        return reg.async_get_entity_id("sensor", DOMAIN, "msh_solar_power" if k[SOORT] == ZON else "msh_battery_power")
    e = reg.async_get(k.get(ENTITEIT) or "")
    if k[SOORT] == WARMTE:
        if e is None or e.domain in WARM:
            return None
        if e.config_entry_id:                          # Luxtronik noemt de gemeten watertemperatuur dhw_temperature
            for x in er.async_entries_for_config_entry(reg, e.config_entry_id):
                if x.domain == "sensor" and not x.disabled_by and x.unique_id.endswith("dhw_temperature"):
                    return x.entity_id
    toestel = k.get(TOESTEL) or (e.device_id if e else None)
    if not toestel:
        return None
    sensoren = [x for x in er.async_entries_for_device(reg, toestel) if x.domain == "sensor"]
    for klasse in ("temperature",) if k[SOORT] == WARMTE else ("power", "energy"):
        gevonden = [x.entity_id for x in sensoren if (x.device_class or x.original_device_class) == klasse]
        if len(gevonden) == 1:
            return gevonden[0]
    return None


def bezig_sensor(hass: HomeAssistant, k: dict[str, Any]) -> str | None:
    """Warm water: de sensor die zegt wat de warmtepomp nu doet, van dezelfde integratie als de temperatuur (Luxtronik)."""
    reg = er.async_get(hass)
    e = reg.async_get(k.get(ENTITEIT) or "")
    if k[SOORT] != WARMTE or e is None or e.domain in WARM or not e.config_entry_id or is_afwijking(k):
        return None                                    # een afwijking hoort bij de verwarming, ook als hij van Luxtronik is
    return next((x.entity_id for x in er.async_entries_for_config_entry(reg, e.config_entry_id)
                 if x.domain == "sensor" and not x.disabled_by and WARM_WATER in (x.capabilities or {}).get("options", [])), None)


def warm_water_bezig(hass: HomeAssistant, k: dict[str, Any]) -> bool:
    st = hass.states.get(bezig_sensor(hass, k) or "")
    return st is not None and st.state == WARM_WATER


def warmtepomp(hass: HomeAssistant, k: dict[str, Any], andere: Iterable[dict[str, Any]]) -> str | None:
    """Verwarming: de sensor van de warmtepomp die ook het warme water maakt, als dat er één is. andere = de koppelingen
    van de andere apparaten. Zegt de beheerder dat het een ander toestel is, dan niets."""
    if k[SOORT] != WARMTE or k.get(DEELT) is False or bezig_sensor(hass, k):
        return None
    gevonden = {s for x in andere if (s := bezig_sensor(hass, x))}
    return gevonden.pop() if len(gevonden) == 1 else None


def is_afwijking(k: dict[str, Any]) -> bool:
    """Verwarming: zijn de drie getallen een verschil, zoals 0,5 en -1 bij een groep thermostaten, en geen temperatuur?
    Niemand stookt op 10 graden of lager, dus aan de getallen zelf is dat te zien."""
    return k[SOORT] == WARMTE and DOEL_GEWOON in k and all(abs(float(k[v])) <= 10 for v in DOEL.values())


def weergavenaam(k: dict[str, Any], naam: str) -> str:
    """Hoe het apparaat overal heet. Alleen onze eigen standaardnaam vullen we aan; een zelfgekozen naam blijft staan."""
    return f"{VERWARMING} afwijking" if naam == VERWARMING and is_afwijking(k) else naam


def waarde_nu(hass: HomeAssistant, entiteit: str) -> float | None:
    st = hass.states.get(entiteit)
    return _getal(_nu(st)) if st else None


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
    if stand == NORMAAL:
        if ongemoeid and not zelfde(oud["was"], nu):
            await _zet_waarde(hass, entiteit, oud["was"], context)
        geheugen.pop(entiteit, None)
        return True
    basis = float(oud["was"]) if ongemoeid else nu         # zelf veranderd: dat is voortaan de basis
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


def grenzen(hass: HomeAssistant, k: dict[str, Any]) -> tuple[float, float]:
    """Laagste en hoogste temperatuur: wat het apparaat kan, binnen wat de beheerder toestaat."""
    st = hass.states.get(k[ENTITEIT])
    namen = ("min_temp", "max_temp") if domein(k[ENTITEIT]) in WARM else ("min", "max")
    laag, hoog = (_getal(st.attributes.get(n)) if st else None for n in namen)
    laag, hoog = 0.0 if laag is None else laag, 100.0 if hoog is None else hoog
    if (eigen := _getal(k.get(LAAGSTE))) is not None:
        laag = max(laag, eigen)
    if (eigen := _getal(k.get(HOOGSTE))) is not None:
        hoog = min(hoog, eigen)
    return laag, hoog


def doel(hass: HomeAssistant, k: dict[str, Any], stand: str) -> float:
    laag, hoog = grenzen(hass, k)
    return round(min(max(float(k[DOEL[stand]]), laag), hoog), 2)


async def _doeltemperatuur(hass: HomeAssistant, k: dict[str, Any], stand: str, geheugen: dict[str, Any],
                           context: Context) -> bool:
    """Eén van de drie vaste temperaturen. Wat iets anders intussen instelde, maakt niet uit."""
    entiteit = k[ENTITEIT]
    st = _toestand(hass, entiteit)
    nu = _getal(_nu(st))
    if domein(entiteit) in WARM and (st.state in ("off", *WEG) or nu is None):
        return False                                       # uit is uit: nooit aanzetten
    if nu is None:
        raise KoppelFout(f"{st.name} heeft nu geen waarde")
    if stand != NORMAAL:
        geheugen.setdefault(entiteit, {"was": nu})         # alleen nodig om na een test terug te zetten
    if not zelfde(naar := doel(hass, k, stand), nu):
        await _zet_waarde(hass, entiteit, naar, context)
    if stand == NORMAAL:
        geheugen.pop(entiteit, None)
    return True


async def na_test(hass: HomeAssistant, k: dict[str, Any], stand: str, geheugen: dict[str, Any]) -> None:
    """Na een test bij meekijken: terug naar hoe het stond, niet naar onze eigen gewone temperatuur."""
    if DOEL_GEWOON in k:
        if (oud := geheugen.get(k[ENTITEIT])) is not None:
            await _zet_waarde(hass, k[ENTITEIT], oud["was"], Context())
            geheugen.pop(k[ENTITEIT])
        return
    await zet(hass, k, stand, geheugen)


async def zet(hass: HomeAssistant, k: dict[str, Any], stand: str, geheugen: dict[str, Any]) -> bool:
    """Zet het gekoppelde apparaat in deze stand. True als het klaar is, False om het later nog eens te proberen.
    Gooit KoppelFout als het niet lukt. Past geheugen aan."""
    context = Context()
    if DOEL_GEWOON in k:
        return await _doeltemperatuur(hass, k, stand, geheugen, context)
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
    """Staat het nu anders dan wij het gezet hebben? (iemand deed het met de hand)"""
    if DOEL_GEWOON in k:
        st = hass.states.get(k[ENTITEIT])
        return st is not None and _getal(_nu(st)) is not None and not zelfde(_nu(st), doel(hass, k, stand))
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
