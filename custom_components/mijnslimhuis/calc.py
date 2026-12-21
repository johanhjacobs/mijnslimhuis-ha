"""Zuivere rekenfuncties (geen Home Assistant nodig, dus los te testen)."""
from __future__ import annotations

from collections.abc import Callable, Iterable

Reading = tuple[float, str | None] | None
Getter = Callable[[str], Reading]

_ENERGY = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
_POWER = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}


def _convert(reading: Reading, table: dict[str, float]) -> float | None:
    if reading is None:
        return None
    value, unit = reading
    if unit is None:
        return value
    factor = table.get(unit)
    return None if factor is None else value * factor


def energy_sum(ids: Iterable[str], get: Getter, *, lenient: bool = False) -> float | None:
    """Som in kWh. Standaard alleen een waarde als ALLE bronnen een waarde hebben.

    Anders zakt de som en ziet HA dat als een meterreset. Met lenient=True (voor
    voorspellingen) tellen ontbrekende bronnen als 0, mits er minstens een waarde is.
    """
    ids = list(ids)
    if not ids:
        return None
    values = [_convert(get(i), _ENERGY) for i in ids]
    if lenient:
        known = [v for v in values if v is not None]
        return round(sum(known), 2) if known else None
    if any(v is None for v in values):
        return None
    return round(sum(values), 3)  # type: ignore[arg-type]


def power_sum(ids: Iterable[str], get: Getter, *, missing_as_zero: bool = False) -> float | None:
    """Som in W. Met missing_as_zero telt een ontbrekende bron als 0 (omvormer 's nachts uit)."""
    ids = list(ids)
    if not ids:
        return None
    values = [_convert(get(i), _POWER) for i in ids]
    if missing_as_zero:
        values = [0.0 if v is None else v for v in values]
    elif any(v is None for v in values):
        return None
    return sum(values)  # type: ignore[arg-type]


def net_power(plus: Iterable[str], minus: Iterable[str], get: Getter) -> float | None:
    """Positief = afname van het net, negatief = teruglevering (W)."""
    p = power_sum(plus, get)
    if p is None:
        return None
    minus = list(minus)
    m = power_sum(minus, get) if minus else 0.0
    if m is None:
        return None
    return round(p - m, 0)


SIGN_THRESHOLD_W = 100.0


def learn_solar_signs(ids: Iterable[str], get: Getter, signs: dict[str, int]) -> dict[str, int] | None:
    """Leer per zonnesensor of opwek als positief (+1) of negatief (-1) vermogen binnenkomt.

    Een kWh-meter in de groep van de omvormer meldt opwek vaak als negatief vermogen.
    Pas boven SIGN_THRESHOLD_W ligt de richting vast, zodat het sluimerverbruik van een
    omvormer ('s avonds een paar watt de andere kant op) de richting niet omdraait.
    Geeft de nieuwe tabel terug, of None als er niets veranderde.
    """
    new = dict(signs)
    for sid in ids:
        value = _convert(get(sid), _POWER)
        if value is None or abs(value) < SIGN_THRESHOLD_W:
            continue
        new[sid] = 1 if value > 0 else -1
    return None if new == signs else new


def solar_power(ids: Iterable[str], get: Getter, signs: dict[str, int] | None = None) -> float | None:
    """Zonvermogen in W, met per sensor de geleerde richting (onbekend = positief is opwek)."""
    ids = list(ids)
    if not ids:
        return None
    signs = signs or {}
    total = 0.0
    for sid in ids:
        value = _convert(get(sid), _POWER)
        if value is not None:
            total += value * signs.get(sid, 1)
    return round(max(total, 0.0), 0)


def solar_self_use(solar: float | None, net: float | None) -> float | None:
    """Wat er nu van de zonnepanelen direct in huis gebruikt wordt (W)."""
    if solar is None or net is None:
        return None
    export = max(-net, 0.0)
    return round(max(solar - export, 0.0), 0)


def kwh_by_source(ids: Iterable[str], get: Getter) -> dict[str, float | None]:
    """Stand per bron in kWh (None als de bron geen bruikbare waarde heeft)."""
    return {i: _convert(get(i), _ENERGY) for i in ids}


def accumulate(
    last: dict[str, float], current: dict[str, float | None], start_value: bool = False
) -> tuple[float, dict[str, float]]:
    """Opbrengst sinds de vorige stand, per bron opgeteld.

    Werkt voor tellers die doorlopen EN voor tellers die elke nacht naar 0 gaan
    ("energie vandaag"): zakt een stand onder de helft, dan is de teller teruggezet en telt de
    nieuwe stand als opbrengst sinds die reset. Een kleinere daling is een hapering en telt niet. Een bron zonder waarde (omvormer
    's nachts uit) verandert niets. Bij de eerste stand van een bron telt
    `start_value` of die stand al als opbrengst geldt (alleen voor daghoeveelheden).
    """
    new = dict(last)
    delta = 0.0
    for sid, cur in current.items():
        if cur is None:
            continue
        prev = last.get(sid)
        if prev is None:
            delta += cur if start_value else 0.0
        elif cur >= prev:
            delta += cur - prev
        elif cur < prev * 0.5:
            delta += cur            # teruggezet (dagteller na middernacht): de nieuwe stand is opbrengst
        else:
            continue                # kleine dip (afronding, haperende meter): negeren en de hoogste stand
                                    # houden, anders telt het herstel de hele dag nog een keer mee
        new[sid] = cur
    return round(delta, 4), new


def looks_daily(entity_id: str) -> bool:
    """Heuristiek: de naam wijst op een daghoeveelheid (gaat 's nachts naar 0)."""
    name = entity_id.lower()
    return any(w in name for w in ("today", "vandaag", "daily", "dagelijk", "dag_", "_dag"))


def house_power(net: float | None, solar: float | None, battery: float | None = None) -> float | None:
    """Wat het huis nu in totaal gebruikt (W): inkoop min verkoop, plus eigen zonneopwek, plus wat de
    batterij ontlaadt (battery positief = ontladen, negatief = laden).

    Zonder zonnepanelen of batterij tellen die als 0. Nooit onder 0 (meetruis).
    """
    if net is None:
        return None
    return round(max(net + (solar or 0.0) + (battery or 0.0), 0.0), 0)
