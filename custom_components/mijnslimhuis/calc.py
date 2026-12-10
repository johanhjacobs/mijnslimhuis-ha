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


def solar_power(ids: Iterable[str], get: Getter) -> float | None:
    total = power_sum(ids, get, missing_as_zero=True)
    return None if total is None else round(max(total, 0.0), 0)


def solar_self_use(solar: float | None, net: float | None) -> float | None:
    """Wat er nu van de zonnepanelen direct in huis gebruikt wordt (W)."""
    if solar is None or net is None:
        return None
    export = max(-net, 0.0)
    return round(max(solar - export, 0.0), 0)
