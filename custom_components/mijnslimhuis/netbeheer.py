"""Wat elk jaar verandert en niet van de leverancier afhangt: netbeheerkosten en de vermindering energiebelasting.

Bedragen in EUR per jaar, incl. btw, elk met de datum waarop ze ingaan. Oude bedragen nooit weghalen: daarmee worden
de kosten van eerder berekend. Netbeheerkosten zijn alles samen voor een bemeten aansluiting: vastrecht transport,
capaciteitstarief, periodieke aansluitvergoeding en meettarief. Overgenomen op 29-12-2026 van de tariefbladen
"kleinverbruik" van de netbeheerders zelf; t/m 3x25A vergeleken met de tariefbesluiten van de ACM.
"""
from __future__ import annotations

from datetime import date

AANSLUITINGEN = ("1x10", "3x25", "3x35", "3x50", "3x63", "3x80")   # tot en met; 3x25 is ook 1x25, 1x35 en 1x40

NAMEN = {"coteq": "Coteq", "enexis": "Enexis", "liander": "Liander", "rendo": "RENDO", "stedin": "Stedin",
         "westland": "Westland Infra"}

_TARIEVEN: dict[str, dict[str, tuple[float, ...]]] = {   # op volgorde van AANSLUITINGEN
    "2026-01-01": {
        "coteq": (135.42, 456.35, 1951.92, 2869.68, 3801.79, 4735.05),
        "enexis": (152.55, 475.83, 1971.04, 2894.79, 3818.51, 4742.22),
        "liander": (162.70, 478.04, 1936.15, 2837.12, 3746.56, 4647.53),
        "rendo": (161.35, 444.96, 1777.50, 2587.84, 3398.18, 4208.52),
        "stedin": (167.86, 476.76, 1924.28, 2806.85, 3689.42, 4572.00),
        "westland": (162.33, 500.20, 2049.53, 3048.85, 4025.66, 4996.95),
    },
    "2027-01-01": {
        "coteq": (132.65, 465.10, 2003.45, 2955.62, 3912.58, 4873.32),
        "enexis": (164.91, 550.16, 2329.57, 3430.34, 4531.06, 5631.79),
        "liander": (177.45, 582.45, 2451.95, 3609.08, 4775.47, 5932.60),
        "rendo": (180.28, 499.60, 1999.76, 2912.10, 3824.44, 4736.78),
        "stedin": (190.53, 556.86, 2272.97, 3319.61, 4366.27, 5412.92),
        "westland": (161.01, 493.29, 2016.91, 2999.19, 3959.66, 4914.79),
    },
}

VERMINDERING = {"2026-01-01": 628.96, "2027-01-01": 628.69}        # vermindering energiebelasting per aansluiting


def _op(tabel: dict[str, float], dag: date) -> float:
    """Het laatste bedrag dat op die dag was ingegaan; van vóór de eerste datum weten we alleen het eerste."""
    return tabel[max((d for d in tabel if d <= dag.isoformat()), default=min(tabel))]


class Tarieven:
    """De bedragen hierboven, aangevuld met wat er later op mijnslimhuis.nl bij is gekomen (stroomtarieven.json)."""

    def __init__(self, netbeheer: dict[str, dict[str, dict[str, float]]] | None = None,
                 vermindering: dict[str, float] | None = None) -> None:
        self._netbeheer = {d: {i: dict(zip(AANSLUITINGEN, b, strict=True)) for i, b in t.items()} for d, t in _TARIEVEN.items()}
        for datum, lijst in (netbeheer or {}).items():
            for i, t in lijst.items():
                self._netbeheer.setdefault(datum, {}).setdefault(i, {}).update(t)
        self.vermindering = {**VERMINDERING, **(vermindering or {})}

    def per_datum(self, netbeheerder: str, aansluiting: str) -> dict[str, float]:
        return {d: b for d, t in self._netbeheer.items() if (b := t.get(netbeheerder, {}).get(aansluiting)) is not None}

    def netbeheer_maand(self, netbeheerder: str, aansluiting: str, dag: date) -> float:
        return _op(self.per_datum(netbeheerder, aansluiting), dag) / 12

    def herken(self, maand: float, liefst: str) -> dict[str, str] | None:
        """Van welke netbeheerder en aansluiting dit bedrag per maand is, in welk jaar dan ook. Bij twijfel: liefst."""
        for i in sorted(NAMEN, key=lambda i: i != liefst):
            for a in sorted(AANSLUITINGEN, key=lambda a: a != "3x25"):
                if any(abs(b / 12 - maand) < 0.03 for b in self.per_datum(i, a).values()):
                    return {"netbeheerder": i, "aansluiting": a}
        return None

    def vermindering_maand(self, dag: date) -> float:
        return _op(self.vermindering, dag) / 12
