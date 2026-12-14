"""Dashboards Start en Systeem: samengesteld uit de entiteiten van deze installatie.

De dashboards staan niet in de opslag van de klant maar worden bij elke keer openen
opnieuw opgebouwd. Daardoor komt een update van de integratie vanzelf bij elke klant
aan, en kloppen de entiteit-id's altijd (ze worden via het entiteitenregister gezocht).
Ze zijn alleen-lezen voor de klant; Mijn Slim Huis past ze aan via een nieuwe versie.
"""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import datetime, timedelta
from collections.abc import Callable
from typing import Any

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import json_bytes, json_fragment
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CHART_BOTH,
    CHART_SELL,
    CONF_DYNAMIC_PRICE,
    CONF_PRICE_START_CHART,
    DOMAIN,
    STROOMTARIEVEN_PAGE,
)

_LOGGER = logging.getLogger(__name__)

URL_START = "slimhuis-start"
URL_SYSTEEM = "slimhuis-systeem"
URL_PRIJZEN = "slimhuis-stroomprijzen"
LOGO_URL = "https://mijnslimhuis.nl/images/logo-mijnslimhuis-wit.png"
HELP_MAIL = "mailto:info@mijnslimhuis.nl?subject=Hulp%20nodig%20met%20Home%20Assistant"

# Zoekt een entiteit-id bij (domein, unique_id van deze integratie); None als hij niet bestaat.
Resolver = Callable[[str, str], str | None]


def _admin_only(admin_id: str | None, show_switch: str | None) -> list[dict[str, Any]]:
    """Zichtbaar voor het beheer-account, of voor iedereen als de schakelaar 'beheervelden tonen' aan staat."""
    conditions: list[dict[str, Any]] = []
    if admin_id:
        conditions.append({"condition": "user", "users": [admin_id]})
    if show_switch:
        conditions.append({"condition": "state", "entity": show_switch, "state": "on"})
    if not conditions:
        return [{"condition": "user", "users": ["-"]}]  # niemand: liever te weinig dan te veel tonen
    return [{"condition": "or", "conditions": conditions}]


def _press(entity: str | None, text: str | None = None) -> dict[str, Any]:
    action: dict[str, Any] = {
        "action": "perform-action",
        "perform_action": "button.press",
        "target": {"entity_id": entity},
    }
    if text:
        action["confirmation"] = {"text": text}
    return action


# Kleuren van goedkoop naar duur. De grenzen volgen de prijzen die de grafiek toont (zie price_levels):
# goedkoopste 20% groen, tot de mediaan lichtgroen, tot 80% oranje, duurste 20% rood.
PRICE_COLOURS = ("#2e7d32", "#9ccc65", "#ffb300", "#e53935")
PRICE_PERCENTILES = (0.2, 0.5, 0.8)
# Kleurenblind-vriendelijk (Okabe-Ito), zelfde volgorde: donkerblauw, lichtblauw, geel-oranje, rood-oranje.
# Ook goed te onderscheiden bij rood-groenblindheid. Schakelaar msh_switch_colourblind (beheer, op Systeem).
COLOURBLIND_COLOURS = ("#0072b2", "#56b4e9", "#e69f00", "#d55e00")
COLOURBLIND_NOW = "#cc79a7"       # Okabe-Ito roze-paars voor de Nu-lijn
# Terugval als er te weinig prijzen zijn: vaste grenzen in ct/kWh.
PRICE_LEVELS: tuple[tuple[float, str], ...] = (
    (-1000, "#2e7d32"), (30, "#9ccc65"), (35, "#ffb300"), (38, "#e53935"),
)
_LOW = -1000    # onder alle mogelijke prijzen, ook negatieve


def colourblind(config: Any) -> Any:
    """Het hele dashboard met de kleurenblind-vriendelijke kleuren in plaats van groen tot rood
    (prijsbalken, blokken, bolletjes; inkoop blauw en verkoop paars blijven)."""
    if isinstance(config, dict):
        out = {k: colourblind(v) for k, v in config.items()}
        if out.get("label") == "Nu" and "show" in out:     # de Nu-lijn niet blauw tussen de blauwe balken
            out["color"] = COLOURBLIND_NOW
        if out.get("id") == "msh-now":                     # eigen Nu-lijn (prijsgrafiek met zon)
            out["borderColor"] = COLOURBLIND_NOW
            out["label"] = {**out["label"], "style": {**out["label"]["style"], "background": COLOURBLIND_NOW}}
        return out
    if isinstance(config, (list, tuple)):
        return type(config)(colourblind(v) for v in config)
    if isinstance(config, str):
        for old, new in zip(PRICE_COLOURS, COLOURBLIND_COLOURS):
            config = re.sub(re.escape(old), new, config, flags=re.IGNORECASE)
    return config


def _quantile(sorted_values: list[float], q: float) -> float:
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def price_levels(values: list[float]) -> tuple[tuple[float, str], ...]:
    """Kleurgrenzen (ct/kWh) uit de getoonde prijzen: relatief, dus elke dag even bruikbaar."""
    if len(values) < 8:
        return PRICE_LEVELS
    ordered = sorted(values)
    if ordered[-1] - ordered[0] < 0.5:          # vrijwel vlak: geen onderscheid te maken
        return ((_LOW, PRICE_COLOURS[0]),)
    cuts = [round(_quantile(ordered, p), 2) for p in PRICE_PERCENTILES]
    levels = [(_LOW, PRICE_COLOURS[0])]
    for cut, colour in zip(cuts, PRICE_COLOURS[1:]):
        if cut > levels[-1][0]:                  # dubbele grenzen overslaan
            levels.append((cut, colour))
    return tuple(levels)


def _window_values(hass: HomeAssistant, entity_id: str | None, now: datetime) -> list[float]:
    """Prijzen (ct/kWh) in het getoonde venster: van 2 uur geleden tot 28 uur vooruit."""
    st = hass.states.get(entity_id) if entity_id else None
    values: list[float] = []
    for e in (st.attributes.get("all_in_prices") if st else None) or []:
        try:
            t = dt_util.parse_datetime(str(e["time"]))
            if t and now - timedelta(hours=2) <= t <= now + timedelta(hours=28):
                values.append(round(float(e["price"]) * 100, 2))
        except (KeyError, TypeError, ValueError):
            continue
    return values


def _points(hass: HomeAssistant, entity_id: str | None) -> list[tuple[datetime, float]]:
    """(tijd, prijs in ct/kWh) uit all_in_prices."""
    st = hass.states.get(entity_id) if entity_id else None
    out: list[tuple[datetime, float]] = []
    for e in (st.attributes.get("all_in_prices") if st else None) or []:
        try:
            t = dt_util.parse_datetime(str(e["time"]))
            if t:
                out.append((t, round(float(e["price"]) * 100, 2)))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _tick(ymin: float, ymax: float) -> int:
    """Stap op de y-as: 5 ct, bij een groot bereik 10 (alleen als de as dan op ronde tientallen staat)."""
    return 10 if ymax - ymin > 40 and ymin % 10 == 0 and ymax % 10 == 0 else 5


def _yaxis(prices: dict[str, Any]) -> dict[str, Any]:
    """Y-as met ruimte onder en boven de data (inkoop én verkoop, ook de witte band).

    Vaste grenzen (ymin/ymax, dashboard Stroomprijzen: zelfde schaal voor vandaag en morgen) zijn
    zacht (~): komen er later lagere of hogere prijzen bij, dan schuift de as mee. Zonder vaste
    grenzen (Start) rekent de kaart ze zelf uit de getoonde data, met 2 ct marge; de pagina wordt
    niet opnieuw opgebouwd als morgen binnenkomt, dus vaste getallen zouden daar verouderen.
    """
    # forceNiceScale: ronde stappen (10, 20, ...) en 0 als streep zodra prijzen negatief worden
    nice = {"apex_config": {"forceNiceScale": True}}
    if "ymin" in prices:
        # stappen van 5 ct (bij een groot bereik 10), zodat de as niet naar een ronder getal uitloopt
        span = prices["ymax"] - prices["ymin"]
        ticks = span // _tick(prices["ymin"], prices["ymax"])
        return {"decimals": 0, "min": f"~{prices['ymin']}", "max": f"~{prices['ymax']}",
                "apex_config": {"tickAmount": max(1, int(ticks))}}
    return {"decimals": 0, "min": "|-2|", "max": "|+2|", **nice}


# Balken zoals de Energie-grafieken van HA: tegen elkaar, rechte bovenkant (afgerond oogt bij
# kwartierprijzen als een kam), rand in de kleur van de balk en de vulling iets lichter (BAR_OPACITY).
# De kleur per prijs komt uit plotOptions.bar.colors.ranges (niet color_threshold van de kaart: dat is een
# verloop over de hele serie en dan kan de rand niet meekleuren).
BAR_OPACITY = 0.8
BAR_STROKE = 1.5


def _bars(levels: tuple[tuple[float, str], ...] = ()) -> dict[str, Any]:
    bar: dict[str, Any] = {"columnWidth": "100%", "borderRadius": 0}
    if levels:
        bar["colors"] = {"ranges": [
            {"from": lo, "to": (levels[i + 1][0] - 0.001) if i + 1 < len(levels) else 100000, "color": colour}
            for i, (lo, colour) in enumerate(levels)]}
    return {"bar": bar}

# nul-lijn: alleen zichtbaar als de as onder 0 komt (negatieve prijzen)
_ZERO = {"yaxis": [{"y": 0, "borderColor": "#616161", "borderWidth": 1, "strokeDashArray": 0}]}


# streepjes bij de datums: donkerder dan de standaard (#e0e0e0) en onder de balken
# (zonder offset tekent apexcharts ze achter de onderkant van de balken)
# labels: dag van de week en tijd ("Ma 03:00") in plaats van de datum
# geen verticale stippellijn bij het aanwijzen (crosshairs)
_XAXIS = {"axisTicks": {"show": True, "color": "#9e9e9e", "height": 6, "offsetY": 6}, "crosshairs": {"show": False},
          "labels": {"formatter": (
              "[[[ return (v, ts) => { const d = new Date(ts ?? v);"
              " return ['Zo', 'Ma', 'Di', 'Wo', 'Do', 'Vr', 'Za'][d.getDay()] + ' '"
              " + d.toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'}); }; ]]]")}}


def _x(span_h: int, step: int | None = None) -> dict[str, Any]:
    """Tijdas met streepjes op hele uren: om de 3 uur (een dag), 6 uur (tot 36 uur) of 8 uur.
    ApexCharts verdeelt de as anders in gelijke stukken (03:25, 06:51 ...)."""
    step = step or tick_step(span_h)
    return {**_XAXIS, "tickAmount": max(1, span_h // step)}


def tick_step(span_h: int) -> int:
    return 3 if span_h <= 24 else 6 if span_h <= 36 else 8


def chart_view(hass: HomeAssistant, prices: dict[str, Any], now: datetime, window: bool = True) -> dict[str, Any]:
    """Asgrenzen (inkoop én verkoop) en, voor Start, hoe ver de grafiek loopt: tot de laatst bekende prijs.

    window=True: venster van Start (2 uur terug tot hooguit 28 uur vooruit); anders alle prijzen.
    """
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    pts = [p for e in (prices.get("all_in"), prices.get("sell")) for p in _points(hass, e)]
    if window:
        pts = [p for p in pts if start <= p[0] <= start + timedelta(hours=30)]
    if not pts:
        return {}
    values = [v for _, v in pts]
    if window:
        view: dict[str, Any] = {"ymin": math.floor(min(values)) - 2, "ymax": math.ceil(max(values)) + 2}
    else:   # Stroomprijzen: één schaal voor vandaag en morgen, strak op 5 ct boven en onder de prijzen
        view = {"ymin": math.floor(min(values) / 5) * 5, "ymax": math.ceil(max(values) / 5) * 5}
    if window:
        times = sorted({t for t, _ in pts})
        slot = min((b - a for a, b in zip(times, times[1:])), default=timedelta(hours=1))
        last = times[-1] + slot                                    # tot het eind van de laatste balk
        view["span_h"] = max(6, min(30, math.ceil((last - start).total_seconds() / 3600)))
    return view


# apexcharts-card 3.x: de klassieke opmaak en de tooltip van ApexCharts zelf, zoals we de grafieken hebben
# afgesteld (rasterlijnen, hoverpunten). Code in apex_config als [[[ return ...; ]]] (EVAL: is verouderd).
# section_mode: false: zo hoog als de grafiek, niet de vaste 6 rijen die 3.x in een sectie vraagt.
# Vaste hoogte: zonder section_mode volgt ApexCharts anders de breedte (brede kaart = veel te hoog).
PRICE_CHART_HEIGHT = 280
_APEX_BASE: dict[str, Any] = {"layout": "classic", "modern_tooltip": {"enabled": False}, "section_mode": False}

SELL_COLOUR = "#a280db"      # paars, zoals teruglevering in het Energiedashboard en op de netmeter
# band onder de paarse lijn en rand van het hoverpunt: kaartachtergrond (wit, in donkere modus donkergrijs)
SELL_BAND_COLOUR = "var(--card-background-color, #ffffff)"
# Inkoop overal blauw zoals netafname in het Energiedashboard van HA ("Inkoop nu", tooltip); verkoop paars.
BUY_COLOUR = "#488fc2"
# Elke prijs staat midden in zijn uur (of kwartier): een balk loopt dan van 15:00 tot 16:00 en de
# Nu-lijn valt altijd in de balk van het lopende uur. Filteren op het begin: niets buiten de grafiek,
# en 00:00 van morgen hoort niet bij vandaag.
_ALL_IN_GENERATOR = (
    "const p = entity.attributes.all_in_prices ?? [];\n"
    "const a = new Date(start).getTime(), b = new Date(end).getTime();\n"
    "const d = p.length > 1 ? new Date(p[1].time).getTime() - new Date(p[0].time).getTime() : 3600000;\n"
    "return p.map(e => [new Date(e.time).getTime(), +(e.price * 100).toFixed(2)])\n"
    "        .filter(([t]) => t >= a && t < b).map(([t, v]) => [t + d / 2, v]);\n"
)
# Tooltip: het blok van de balk (zo 15:00–16:00), niet het midden ervan.
_TOOLTIP_X = {"formatter": (
    "[[[ return (v, o) => { const xs = ((o && o.w && o.w.globals.seriesX) || []).find(x => x && x.length > 1);"
    " const h = xs ? (xs[1] - xs[0]) / 2 : 1800000; const s = new Date(v - h), e = new Date(v + h);"
    " const f = d => d.toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'});"
    " return s.toLocaleDateString('nl-NL', {weekday: 'short'}).replace(/^./, c => c.toUpperCase()) + ' ' + f(s) + '–' + f(e); }; ]]]"
)}


def _price_card(
    prices: dict[str, Any], levels: tuple[tuple[float, str], ...] = PRICE_LEVELS
) -> dict[str, Any] | None:
    """Stroomprijskaart (apexcharts-card), alles in het Nederlands."""
    if prices.get("sell_only") and (sell := prices.get("sell")):
        return _sell_card(sell, prices)
    if all_in := prices.get("all_in"):
        sell = prices.get("sell")
        series: list[dict[str, Any]] = []
        if now := prices.get("now"):
            series.append({
                "entity": now, "name": "Inkoop nu" if sell else "Nu", "unit": " ct/kWh", "float_precision": 1,
                "color": BUY_COLOUR,
                "transform": "return x * 100;", "show": {"in_chart": False, "in_header": True},
            })
        if sell:
            series.append({
                "entity": sell, "name": "Verkoop nu", "unit": " ct/kWh", "float_precision": 1, "color": SELL_COLOUR,
                "transform": "return x * 100;", "show": {"in_chart": False, "in_header": True},
            })
        series.append({
            "entity": all_in, "name": "Inkoop" if sell else "Prijs", "unit": " ct/kWh", "type": "column",
            "float_precision": 1, "show": {"in_header": False},
            # vaste kleur voor het bolletje in de tooltip; de balken zelf kleuren via colors.ranges
            "color": BUY_COLOUR, "stroke_width": BAR_STROKE, "opacity": BAR_OPACITY,
            "data_generator": _ALL_IN_GENERATOR,
        })
        if sell:
            series += _sell_lines(sell)
        return {
            "type": "custom:apexcharts-card", **_APEX_BASE,
            "header": {"show": True, "title": prices.get("title") or "Stroomprijs", "show_states": True,
                       "colorize_states": True},
            "graph_span": f"{prices.get('span_h', 30)}h", "span": {"start": "hour", "offset": "-2h"},
            "now": {"show": True, "label": "Nu"},
            "yaxis": [_yaxis(prices)],
            "apex_config": {"chart": {"height": PRICE_CHART_HEIGHT}, "legend": {"show": False}, "xaxis": _x(prices.get('span_h', 30)), "annotations": _ZERO, "plotOptions": _bars(levels),
                            **(_SELL_APEX([BUY_COLOUR]) if sell else {}),
                            "tooltip": {
                "x": _TOOLTIP_X,
                # de witte rand (serie 1 in de grafiek) niet in de tooltip
                **({"enabledOnSeries": [0, 2]} if sell else {}),
            }},
            "series": series, "grid_options": {"columns": 24},
        }
    if market := prices.get("market"):                     # zonder all-in: de marktprijs
        return {
            "type": "custom:apexcharts-card", **_APEX_BASE, "graph_span": "48h", "span": {"start": "day"},
            "now": {"show": True, "label": "Nu"},
            "header": {"show": True, "title": "Stroomprijs"},
            "yaxis": [{"decimals": 0}],
            "apex_config": {"chart": {"height": PRICE_CHART_HEIGHT}, "xaxis": _x(48), "annotations": _ZERO,
                            "plotOptions": _bars()},
            "series": [{
                "entity": market, "name": "Marktprijs", "unit": " ct/kWh", "stroke_width": BAR_STROKE, "float_precision": 1,
                "type": "column", "opacity": BAR_OPACITY, "color": BUY_COLOUR,
                "data_generator": (
                    "return entity.attributes.prices.map((entry) => {\n"
                    "  return [new Date(entry.time), +(entry.price * 100).toFixed(2)];\n"
                    "});\n"
                ),
            }],
            "grid_options": {"columns": 24},
        }
    return None


def _SELL_APEX(before: list[str]) -> dict[str, Any]:  # noqa: N802
    """Witte band onder de paarse lijn. De band-serie heeft zelf de paarse kleur (dan is ook haar
    hover-punt paars met witte rand); alleen de lijn wordt via stroke.colors wit getekend.
    before: lijnkleuren van de series in de grafiek vóór de band (bijv. de inkoopbalken)."""
    return {
        "stroke": {"colors": [*before, SELL_BAND_COLOUR, SELL_COLOUR]},
        "markers": {"strokeColors": SELL_BAND_COLOUR, "strokeWidth": 2},
    }


def _sell_lines(sell: str) -> list[dict[str, Any]]:
    """Verkoopprijs: dikke witte lijn met een dunnere paarse erover, recht van punt naar punt.
    extend_to: false = niet doortrekken waar nog geen prijzen zijn (morgen voor ~13:00)."""
    line = {"entity": sell, "unit": " ct/kWh", "type": "line", "curve": "straight", "float_precision": 1,
            "extend_to": False, "show": {"in_header": False}, "data_generator": _ALL_IN_GENERATOR}
    return [{**line, "name": "Verkoop (rand)", "stroke_width": 6, "color": SELL_COLOUR},   # wit via stroke.colors
            {**line, "name": "Verkoop", "stroke_width": 2, "color": SELL_COLOUR}]


def _sell_card(sell: str, prices: dict[str, Any]) -> dict[str, Any]:
    """Alleen de verkoopprijs (teruglevering): paarse lijn op witte band, paarse waarde in de kop."""
    return {
        "type": "custom:apexcharts-card", **_APEX_BASE,
        "header": {"show": True, "title": prices.get("title") or "Stroomprijs verkoop", "show_states": True,
                   "colorize_states": True},
        "graph_span": f"{prices.get('span_h', 30)}h", "span": {"start": "hour", "offset": "-2h"},
        "now": {"show": True, "label": "Nu"},
        "yaxis": [_yaxis(prices)],
        "apex_config": {
            "chart": {"height": PRICE_CHART_HEIGHT},
            "legend": {"show": False}, "xaxis": _x(prices.get('span_h', 30)), "annotations": _ZERO, **_SELL_APEX([]),
            "tooltip": {"x": _TOOLTIP_X, "enabledOnSeries": [1]},
        },
        "series": [
            {"entity": sell, "name": "Verkoop nu", "unit": " ct/kWh", "float_precision": 1, "color": SELL_COLOUR,
             "transform": "return x * 100;", "show": {"in_chart": False, "in_header": True}},
            *_sell_lines(sell),
        ],
        "grid_options": {"columns": 24},
    }


def build_start(
    r: Resolver,
    custom_graph: bool = False,
    prices: dict[str, Any] | None = None,
    levels: tuple[tuple[float, str], ...] = PRICE_LEVELS,
) -> dict[str, Any]:
    cards: list[dict[str, Any]] = []
    if house := r("sensor", "msh_house_power"):
        cards.append({
            "type": "gauge", "entity": house, "name": "🏠 Huisverbruik", "min": 0, "max": 5000, "needle": True,
            "severity": {"green": 0, "yellow": 2500, "red": 4000},
            "grid_options": {"columns": "full", "rows": 3},     # eigen regel; daaronder net + zon, dan batterij
        })
    if net := r("sensor", "msh_net_power"):
        # huidig vermogen in W met wijzer; kleuren van het Energiedashboard: blauw = afname, paars = teruglevering
        cards.append({
            "type": "gauge", "entity": net, "name": "⚡ Naar / van het net", "min": -5000, "max": 5000,
            "needle": True,
            "segments": [{"from": -5000, "color": "#a280db"}, {"from": 0, "color": "#488fc2"}],
            "grid_options": {"columns": 6, "rows": 3},      # aanklikbaar zoals de buren (meer info)
        })
    if sol := r("sensor", "msh_solar_power"):
        cards.append({
            "type": "gauge", "entity": sol, "name": "☀️ Zonopwek", "min": 0, "max": 5000, "needle": True,
            "severity": {"red": 0, "yellow": 500, "green": 1500},
            "grid_options": {"columns": 6, "rows": 3},
        })
    # alle batterijen uit het Energiedashboard opgeteld; laden = roze, ontladen = blauwgroen
    # (zelfde kleuren als daar; positief vermogen = ontladen)
    if power := r("sensor", "msh_battery_power"):
        cards.append({
            "type": "gauge", "entity": power, "name": "🔋 Batterij", "min": -5000, "max": 5000, "needle": True,
            "segments": [{"from": -5000, "color": "#f06292"}, {"from": 0, "color": "#4db6ac"}],
            "grid_options": {"columns": 6, "rows": 3},
        })
    if soc := r("sensor", "msh_battery_soc"):
        cards.append({
            "type": "gauge", "entity": soc, "name": "🔋 Laadniveau", "min": 0, "max": 100,
            "severity": {"red": 0, "yellow": 20, "green": 50}, "grid_options": {"columns": 6, "rows": 3},
        })
    solar, imp, exp = r("sensor", "msh_solar_energy"), r("sensor", "msh_net_import"), r("sensor", "msh_net_export")
    if custom_graph and solar and imp and exp:
        # dezelfde grafiek als in de golden machine (HACS-kaart energy-custom-graph)
        cards.append({
            "type": "custom:energy-custom-graph-card", "hide_legend": False,
            "timespan": {"mode": "relative", "period": "last_24_hours"},
            "y_axes": [{"id": "left", "unit": "kWh", "center_zero": False, "fit_y_data": False}],
            "show_stack_sums": True, "show_tooltip": True, "expand_legend": True, "legend_sort": "none",
            "show_x_axis_pointer": True, "show_y_axis_pointer": False,
            "series": [
                {"name": "Zonverbruik", "id": "zonverbruik", "chart_type": "bar", "color": "--energy-solar-color",
                 "stack": "energy", "clip_min": 0,
                 "calculation": {"unit": "kWh", "terms": [
                     {"statistic_id": solar, "operation": "add", "stat_type": "change"},
                     {"statistic_id": exp, "operation": "subtract", "stat_type": "change"}]}},
                {"name": "Verbruik", "id": "verbruik", "statistic_id": imp, "stat_type": "change",
                 "chart_type": "bar", "color": "--energy-grid-consumption-color", "stack": "energy"},
                {"name": "Export", "id": "export", "statistic_id": exp, "stat_type": "change", "chart_type": "bar",
                 "color": "--energy-grid-return-color", "stack": "energy", "multiply": -1, "show_value_labels": False},
            ],
        })
    else:
        graph = [e for e in (solar, imp, exp) if e]
        if graph:
            cards.append({
                "type": "statistics-graph", "title": "Afgelopen 24 uur", "entities": graph,
                "stat_types": ["change"], "chart_type": "bar", "period": "hour", "days_to_show": 1,
            })
    if solar:
        cards.append({"type": "energy-solar-graph"})   # ingebouwde kaart; gebruikt het Energiedashboard
    if prices and (price_card := _price_card(prices, levels)):
        cards.append(price_card)
        cards += _negative_cards(prices.get("now") or prices.get("all_in"), prices.get("sell"))
    rows = [
        {"entity": e, "name": n, "icon": i}
        for uid, n, i in (
            ("msh_solar_today", "Zonne-opwek vandaag", "mdi:solar-power"),
            ("msh_forecast_today_remaining", "Resterend vandaag (schatting)", "mdi:solar-power"),
            ("msh_forecast_tomorrow", "Verwacht morgen", "mdi:weather-sunny"),
        )
        if (e := r("sensor", uid))
    ]
    if rows:
        cards.append({"type": "entities", "entities": rows})
    return {
        "title": "Start",
        "views": [{
            "title": "Start", "path": "start", "icon": "mdi:lightning-bolt-circle", "type": "sections",
            "max_columns": 4, "sections": [{"type": "grid", "cards": cards}],
        }],
    }


def build_prijzen(
    r: Resolver, apex: bool = False, levels: tuple[tuple[float, str], ...] = PRICE_LEVELS,
    view: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dashboard Stroomprijzen: inkoop en verkoop nu, vandaag en morgen, en hoe de prijs is opgebouwd."""
    buy, sell = r("sensor", "msh_dynamic_price"), r("sensor", "msh_dynamic_price_sell")
    cards: list[dict[str, Any]] = []
    if not buy:
        cards.append({"type": "markdown", "content": "De dynamische stroomprijzen staan uit."})
        return _prijzen_view(cards, [])
    if now_blocks := _now_blocks_md(r):
        cards.append({"type": "markdown", "content": now_blocks})
    cards.append({"type": "markdown", "content": _summary_md(buy, sell)})
    charts: list[dict[str, Any]] = []
    if apex:
        for title, offset, span in (("Vandaag", "", "today"), ("Morgen", "+1d", "tomorrow")):
            view_ = {k: v for k, v in (view or {}).items() if k in ("ymin", "ymax")}   # zelfde as voor beide dagen
            card = _price_card({"all_in": buy, "now": None, "sell": sell, "title": title, **view_}, levels)
            if card:
                card |= {"graph_span": "24h", "span": {"start": "day", **({"offset": offset} if offset else {})}}
                card["apex_config"]["xaxis"] = _x(24)
                card["header"] = {"show": True, "title": title, "show_states": False}   # geen "Verkoop nu" in de kop
                card["now"] = {"show": span == "today", "label": "Nu"}
                solar = r("binary_sensor", "msh_solar_above")
                room, per_w = solar_room(view_["ymin"], view_["ymax"], (view or {}).get("solar_max_w", 0)) \
                    if "ymax" in view_ else (0, 0.0)
                if solar and room:
                    # zonverwachting als gele streep bovenin, in eigen ruimte boven de prijzen;
                    # buiten de tooltip (die toont alleen de prijzen)
                    top = view_["ymax"] + room
                    yaxis = _yaxis({"ymin": view_["ymin"], "ymax": top})
                    # geen getallen naast de zon: daar staan geen prijzen
                    yaxis["apex_config"]["labels"] = {"formatter": (
                        f"[[[ return v => v > {view_['ymax']} + 0.01 ? '' : Math.round(v); ]]]")}
                    # tweede, onzichtbare en omgekeerde as voor de zon (W): 0 bovenaan, de hoogste verwachting
                    # precies op de bovenkant van de prijzen
                    zon_max = round(room / per_w * (top - view_["ymin"]) / room)
                    card["yaxis"] = [{"id": "prijs", **yaxis},
                                     {"id": "zon", "show": False, "min": 0, "max": zon_max,
                                      "apex_config": {"reversed": True}}]
                    for x in card["series"]:
                        x["yaxis_id"] = "prijs"
                    # index in de grafiek (series alleen in de kop tellen niet mee)
                    solar_index = sum(1 for x in card["series"] if x.get("show", {}).get("in_chart", True)) + 1
                    # eerst een vlak in de kaartkleur over de hele strook: geen rasterlijnen achter de zon
                    card["series"] += [_solar_backdrop(solar, round(view["solar_max_w"])), *_solar_band(solar)]
                    apex = card["apex_config"]
                    if "stroke" in apex:
                        apex["stroke"]["colors"] = [*apex["stroke"]["colors"], SELL_BAND_COLOUR, SOLAR_COLOUR,
                                                    SOLAR_LOW_COLOUR]
                    # eigen aanwijzen: de plek van de muis kiest het tijdblok of de zonbalk
                    hover = _price_hover(solar_index, bool(sell), view_["ymax"])
                    apex["tooltip"] = hover["tooltip"]
                    apex["chart"] = {**apex["chart"], **hover["chart"]}
                    apex["markers"] = {**apex.get("markers", {}), **hover["markers"]}
                    apex["annotations"] = {**apex["annotations"], "yaxis": [
                        *apex["annotations"]["yaxis"], *_solar_label(r, span == "today", top)]}
                    if span == "today":
                        # eigen Nu-lijn, met het label lager: niet over de kWh-tekst linksboven
                        card["now"] = {"show": False}
                        apex["annotations"]["xaxis"] = [_now_line(48)]
                if span == "tomorrow" and (known := r("binary_sensor", "msh_prices_tomorrow_known")):
                    # zolang morgen er nog niet is een melding in plaats van een lege grafiek ("Laden...")
                    card["visibility"] = [{"condition": "state", "entity": known, "state": "on"}]
                    charts.append(card)
                    charts.append({"type": "markdown", "content": "### Morgen\nDe prijzen voor morgen komen rond 13:00.",
                                   "grid_options": {"columns": "full"},
                                   "visibility": [{"condition": "state", "entity": known, "state_not": "on"}]})
                    continue
                charts.append(card)
        if card := _blocks_card(r, view):
            charts.append(card)
    else:
        charts.append({"type": "markdown", "content": _table_md(buy, sell)})
    charts.append({"type": "markdown", "content": _explain_md(buy, sell)})
    charts.append({
        "type": "button", "name": "Alle stroomtarieven bekijken op mijnslimhuis.nl", "icon": "mdi:open-in-new",
        "show_state": False, "grid_options": {"columns": "full"},
        "tap_action": {"action": "url", "url_path": STROOMTARIEVEN_PAGE},
    })
    return _prijzen_view(cards, charts)


BLOCK_CHEAP_COLOUR, BLOCK_EXPENSIVE_COLOUR = PRICE_COLOURS[0], PRICE_COLOURS[-1]   # zoals de prijsbalken
SOLAR_COLOUR = "#fdd835"          # gele balk: verwachte zonnestroom boven de zon-drempel
SOLAR_PERIODS = 6
SOLAR_LABEL_COLOUR = "#f9a825"    # donkerder geel: leesbaar op wit en op donker


def solar_max_w(hass: HomeAssistant, r: Resolver) -> float:
    """Hoogste verwachte opwek in een uur (Wh) van vandaag en morgen, uit het attribuut per_uur."""
    st = hass.states.get(e) if (e := r("binary_sensor", "msh_solar_above")) else None
    try:
        return max((float(w) for _, w in (st.attributes.get("per_uur") or [])), default=0.0) if st else 0.0
    except (TypeError, ValueError):
        return 0.0


def solar_room(ymin: float, ymax: float, max_w: float) -> tuple[int, float]:
    """Eigen strook bovenin de prijsgrafiek voor de zon-grafiek (een kwart van de prijshoogte, in stappen
    van 5 ct, minstens 10 ct), zodat die nooit over de balken valt. De hoogste verwachting van vandaag en
    morgen vult de strook; zo is ook weinig zon in de winter goed te zien en blijven beide dagen
    vergelijkbaar. Geeft (extra ct op de y-as, ct per W)."""
    if max_w <= 0:
        return 0, 0.0
    room = max(10, math.ceil((ymax - ymin) / 4 / 5) * 5)
    return room, round(room / max_w, 6)


def _solar_label(r: Resolver, today: bool, top: float) -> list[dict[str, Any]]:
    """kWh linksboven in de zonstrook (daar is het nacht): de zon totaal (vandaag opwek tot nu plus de
    schatting voor de rest, morgen de verwachting) en het deel boven de zon-drempel (het gele deel van de
    balken, uit de verwachting van die hele dag)."""
    solar = r("binary_sensor", "msh_solar_above")
    ids = ((r("sensor", "msh_solar_today"), r("sensor", "msh_forecast_today_remaining")) if today
           else (r("sensor", "msh_forecast_tomorrow"),))
    if not all(ids) or not solar:
        return []
    vals = ", ".join(f"parseFloat((states['{e}'] || {{}}).state)" for e in ids)
    text = (
        f"[[[ const v = [{vals}]; if (v.some(isNaN)) return ''; "
        f"const z = (states['{solar}'] || {{}}).attributes || {{}}; const d = +(z.drempel ?? 0); "
        f"const day = new Date(); day.setHours(0, 0, 0, 0); day.setDate(day.getDate() + {0 if today else 1}); "
        "const a = day.getTime(), b = a + 86400000; "
        # boven de drempel: per uur wat de gele balk boven de drempel uitkomt (drempel W x 1 uur)
        "let e = 0; for (const [t, wh] of (z.per_uur || [])) { const s = new Date(t).getTime(); "
        " if (s >= a && s < b && wh > d) e += wh - d; } "
        "const f = x => x.toLocaleString('nl-NL', {maximumFractionDigits: 1, minimumFractionDigits: 1}); "
        + ("const tot = v[0] + v[1]; " if today else "const tot = v[0]; ")
        + "return LINE; ]]]"
    )
    # twee korte regels, zodat ze in de nacht links passen
    lines = ("'Zon ≈ ' + f(tot) + ' kWh'", "'> ' + Math.round(d) + ' W ≈ ' + f(e / 1000) + ' kWh'")
    return [{"y": top, "borderWidth": 0, "strokeDashArray": 0, "label": {
        "text": text.replace("LINE", line), "position": "left", "textAnchor": "start", "offsetX": 8,
        "offsetY": 18 + 16 * n, "borderWidth": 0,
        "style": {"background": "transparent", "color": SOLAR_LABEL_COLOUR, "fontSize": "12px", "fontWeight": 600}}}
        for n, line in enumerate(lines)]


SOLAR_LOW_COLOUR = "#bdbdbd"       # zon onder de zon-drempel: grijs


def _solar_band(solar: str) -> list[dict[str, Any]]:
    """Verwachte opwek per uur (Wh) als balken op een eigen, omgekeerde y-as ("zon"): ze hangen vanaf de
    bovenrand, hoe meer zon, hoe verder naar beneden. Uit het attribuut per_uur ([uur, Wh]).
    Geel de hele balk, daaroverheen grijs tot de zon-drempel (W x 1 uur): geel blijft alleen wat erboven
    ligt, precies de uren van de gele balk op de blokkenkaart. Uren zonder zon: niets.
    Getekend als vlakken met rechte zijkanten (kolommen van twee series komen naast elkaar, niet over elkaar)."""
    def series(name: str, colour: str, value: str) -> dict[str, Any]:
        return {
            "entity": solar, "name": name, "type": "area", "color": colour,
            "opacity": 1 if colour == SOLAR_LOW_COLOUR else 0.8,
            "stroke_width": 0, "curve": "straight", "extend_to": False, "yaxis_id": "zon",
            "show": {"in_header": False, "legend_value": False},
            "data_generator": (
                "const d = +(entity.attributes.drempel ?? 0);\n"
                "const a = new Date(start).getTime(), b = new Date(end).getTime();\n"
                "const g = 240000, out = [];   // 4 minuten ruimte tussen de balken\n"
                "for (const [t, wh] of (entity.attributes.per_uur || [])) {\n"
                "  const s = new Date(t).getTime(); if (s < a || s >= b || !(wh > 0)) continue;\n"
                f"  const v = {value};\n"
                "  out.push([s + g, 0], [s + g + 1, v], [s + 3600000 - g - 1, v], [s + 3600000 - g, 0]);\n"
                "}\n"
                "return out;\n"
            ),
        }
    return [series("Zon", SOLAR_COLOUR, "wh"), series("Zon ", SOLAR_LOW_COLOUR, "Math.min(wh, d)")]


NOW_COLOUR = "var(--primary-color, #03a9f4)"


def _now_line(offset_y: int) -> dict[str, Any]:
    """Nu-lijn zoals die van apexcharts-card (now), maar met het label offset_y pixels lager.
    De tijd wordt bij elke update opnieuw bepaald (de code loopt mee met de states)."""
    return {"id": "msh-now", "x": "[[[ return Date.now(); ]]]", "strokeDashArray": 3, "borderColor": NOW_COLOUR,
            "label": {"text": "Nu", "offsetY": offset_y, "borderColor": "var(--card-background-color)", "borderWidth": 2,
                      "style": {"color": "#ffffff", "background": NOW_COLOUR}}}


def _solar_backdrop(solar: str, max_w: int) -> dict[str, Any]:
    """Vlak in de kaartkleur over de hele zonstrook (0 tot de hoogste verwachting op de zon-as), onder de zon:
    zo lopen er geen rasterlijnen door de zon en de kWh-tekst."""
    return {
        "entity": solar, "name": "Zonstrook", "type": "area", "color": SELL_BAND_COLOUR, "opacity": 1,
        "stroke_width": 0, "curve": "straight", "yaxis_id": "zon",
        "show": {"in_header": False, "legend_value": False},
        "data_generator": (
            "const a = new Date(start).getTime(), b = new Date(end).getTime();\n"
            f"return [[a, {max_w}], [b, {max_w}]];\n"
        ),
    }


def _price_hover(solar_index: int, sell: bool, ymax: float) -> dict[str, Any]:
    """Eigen aanwijzen in een prijsgrafiek met zon, in plaats van de tooltip van ApexCharts (die kiest de
    dichtstbijzijnde serie en springt dan tussen balk, lijn en zon). De plek van de muis beslist:
    boven de prijzen (in de zonstrook) het uur onder de muis met de kWh van de hele zonbalk, zonder punt;
    daaronder het tijdblok onder de muis met inkoop en verkoop en één paarse punt op de verkooplijn.
    Geeft de aanvullingen voor apex_config."""
    js = (
        "[[[ return (e, ctx) => { const w = ctx.w, g = w.globals, root = g.dom.baseEl;"
        " const S = __S__, SELL = __SELL__, YMAX = __YMAX__;"
        " const svg = root.querySelector('svg'); if (!svg) return; const sr = svg.getBoundingClientRect();"
        " const px = e.clientX - sr.left - g.translateX, py = e.clientY - sr.top - g.translateY;"
        " let tip = root.querySelector('.msh-tip'), dot = root.querySelector('.msh-dot');"
        " const hide = () => { if (tip) tip.style.display = 'none'; if (dot) dot.style.display = 'none'; };"
        " if (!root.mshLeave) { root.mshLeave = true; root.addEventListener('mouseleave', () => {"
        "  const a = root.querySelector('.msh-tip'), b = root.querySelector('.msh-dot');"
        "  if (a) a.style.display = 'none'; if (b) b.style.display = 'none'; }); }"
        " if (px < 0 || py < 0 || px > g.gridWidth || py > g.gridHeight) return hide();"
        " const t = g.minX + px / g.gridWidth * (g.maxX - g.minX);"
        " const lo = g.minYArr[0], hi = g.maxYArr[0], y = hi - py / g.gridHeight * (hi - lo);"
        " const tm = d => d.toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'});"
        " const day = d => d.toLocaleDateString('nl-NL', {weekday: 'short'}).replace(/^./, c => c.toUpperCase());"
        " const nl = (x, a, b) => x.toLocaleString('nl-NL', {minimumFractionDigits: a, maximumFractionDigits: b});"
        " const row = (c, l, v) => '<div style=\"display: flex; align-items: center; gap: 8px; margin-top: 6px;\">'"
        "  + '<span style=\"width: 10px; height: 10px; border-radius: 50%; background: ' + c + '\"></span>'"
        "  + '<span>' + l + ': <b>' + v + '</b></span></div>';"
        " const title = (a, b) => '<div style=\"opacity: 0.7\">' + day(a) + ' ' + tm(a) + '–' + tm(b) + '</div>';"
        " let html = '', dx = null, dy = null;"
        " if (y > YMAX) {"
        # zonstrook: het uur onder de muis, de kWh van de hele balk
        "  const h = new Date(t); h.setMinutes(0, 0, 0); const a = h.getTime(), b = a + 3600000;"
        "  const xs = g.seriesX[S] || [], ys = g.series[S] || []; let z = 0;"
        "  xs.forEach((x, k) => { if (x >= a && x < b) z = Math.max(z, ys[k] || 0); });"
        "  if (!z) return hide();"
        # alleen op de balk zelf: binnen zijn breedte en niet lager dan zijn onderkant (zon-as: 0 bovenaan)
        "  const zm = g.maxYArr[S] || 0; if (t < a + 240000 || t > b - 240000 || !zm || py > z / zm * g.gridHeight) return hide();"
        "  html = title(new Date(a), new Date(b)) + row('" + SOLAR_COLOUR + "', 'Zon', nl(z / 1000, 1, 2) + ' kWh');"
        " } else {"
        # prijzen: het tijdblok onder de muis (balken staan midden in hun blok)
        "  const bx = g.seriesX[0] || []; if (!bx.length) return hide();"
        "  const step = bx.length > 1 ? bx[1] - bx[0] : 3600000; let k = -1;"
        "  bx.forEach((x, n) => { if (Math.abs(x - t) <= step / 2 && (k < 0 || Math.abs(x - t) < Math.abs(bx[k] - t))) k = n; });"
        "  if (k < 0) return hide();"
        "  const mid = bx[k], buy = (g.series[0] || [])[k];"
        # alleen op de balk zelf: tussen 0 en de inkoopprijs
        "  if (buy === undefined || buy === null || y > Math.max(0, buy) || y < Math.min(0, buy)) return hide();"
        "  html = title(new Date(mid - step / 2), new Date(mid + step / 2));"
        "  if (buy !== undefined && buy !== null) html += row('" + BUY_COLOUR + "', 'Inkoop', nl(buy, 1, 1) + ' ct/kWh');"
        "  if (SELL) { const sx = g.seriesX[2] || [], ss = sx.length > 1 ? sx[1] - sx[0] : step; let ks = -1;"
        "   sx.forEach((x, n) => { if (Math.abs(x - mid) <= ss / 2 && (ks < 0 || Math.abs(x - mid) < Math.abs(sx[ks] - mid))) ks = n; });"
        "   const v = ks >= 0 ? g.series[2][ks] : null;"
        "   if (v !== null && v !== undefined) { html += row('" + SELL_COLOUR + "', 'Verkoop', nl(v, 1, 1) + ' ct/kWh');"
        "    dx = (sx[ks] - g.minX) / (g.maxX - g.minX) * g.gridWidth; dy = g.gridHeight - (v - lo) / (hi - lo) * g.gridHeight; } }"
        " }"
        " if (!tip) { tip = document.createElement('div'); tip.className = 'msh-tip'; root.style.position = 'relative';"
        "  tip.style.cssText = 'position: absolute; z-index: 12; pointer-events: none; padding: 8px 10px; font-size: 12px;"
        " border-radius: 5px; white-space: nowrap; background: var(--card-background-color, #fff);"
        " color: var(--primary-text-color, #212121); border: 1px solid var(--divider-color, #e0e0e0);"
        " box-shadow: 2px 2px 6px -4px #999;'; root.appendChild(tip); }"
        " tip.innerHTML = html; tip.style.display = 'block';"
        " const left = px + g.translateX + 14, room = sr.width - left - tip.offsetWidth - 4;"
        " tip.style.left = (room < 0 ? px + g.translateX - tip.offsetWidth - 14 : left) + 'px';"
        " tip.style.top = Math.max(0, py + g.translateY - tip.offsetHeight / 2) + 'px';"
        " if (dx === null) { if (dot) dot.style.display = 'none'; return; }"
        " if (!dot) { const inner = root.querySelector('.apexcharts-graphical'); if (!inner) return;"
        "  dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle'); dot.setAttribute('class', 'msh-dot');"
        "  dot.setAttribute('r', 6); dot.setAttribute('fill', '" + SELL_COLOUR + "');"
        "  dot.setAttribute('stroke', 'var(--card-background-color, #ffffff)'); dot.setAttribute('stroke-width', 2);"
        "  dot.style.pointerEvents = 'none'; inner.appendChild(dot); }"
        " dot.setAttribute('cx', dx); dot.setAttribute('cy', dy); dot.style.display = ''; }; ]]]"
    )
    js = js.replace("__S__", str(solar_index)).replace("__SELL__", "true" if sell else "false").replace("__YMAX__", str(ymax))
    return {"tooltip": {"enabled": False}, "chart": {"events": {"mouseMove": js}},
            "markers": {"hover": {"size": 0, "sizeOffset": 0}}}


_BLOCK_HOURS = (1, 2, 3, 4, 6)
# Tooltip van de blokkenkaart (die van ApexCharts zelf: de nieuwe tooltip zet punten op de blokken): de blokken op de tijd van de muis,
# met hun tijden. Geen bedragen.
# Blokkenkaart: tooltip alleen op een blok, en dan alleen dat blok (eigen aanwijzen, zoals _price_hover).
_BLOCK_HOVER = (
    "[[[ return (e, ctx) => { const w = ctx.w, g = w.globals, root = g.dom.baseEl;"
    " const svg = root.querySelector('svg'); if (!svg) return; const sr = svg.getBoundingClientRect();"
    " const px = e.clientX - sr.left - g.translateX, py = e.clientY - sr.top - g.translateY;"
    " let tip = root.querySelector('.msh-tip');"
    " const hide = () => { if (tip) tip.style.display = 'none'; };"
    " if (!root.mshLeave) { root.mshLeave = true; root.addEventListener('mouseleave', () => {"
    "  const a = root.querySelector('.msh-tip'); if (a) a.style.display = 'none'; }); }"
    " if (px < 0 || py < 0 || px > g.gridWidth || py > g.gridHeight) return hide();"
    " const t = g.minX + px / g.gridWidth * (g.maxX - g.minX);"
    " const lo = g.minYArr[0], hi = g.maxYArr[0], y = hi - py / g.gridHeight * (hi - lo);"
    " const x = p => (p && p.x !== undefined) ? p.x : p[0], yv = p => (p && p.y !== undefined) ? p.y : p[1];"
    " const f = v => new Date(v).toLocaleTimeString('nl-NL', {hour: '2-digit', minute: '2-digit'});"
    " const day = v => new Date(v).toLocaleDateString('nl-NL', {weekday: 'short'}).replace(/^./, c => c.toUpperCase());"
    " let html = '';"
    " (w.config.series || []).forEach((s, i) => { if (html) return; let a = null, run = null;"
    "  for (const p of (s.data || [])) { const v = yv(p);"
    "   if (v == null || !Array.isArray(v)) { run = null; continue; } if (run === null) run = x(p);"
    "   if (run <= t && t <= x(p) && y >= v[0] && y <= v[1]) a = run; }"
    "  if (a === null) return; let b = a;"
    "  for (const p of (s.data || [])) { const v = yv(p); if (v != null && x(p) >= a) { if (x(p) - b > 900000) break; b = x(p); } }"
    "  html = '<div style=\"opacity: 0.7\">' + day(a) + '</div>'"
    "   + '<div style=\"display: flex; align-items: center; gap: 8px; margin-top: 6px;\">'"
    "   + '<span style=\"width: 10px; height: 10px; border-radius: 50%; background: ' + g.colors[i] + '\"></span>'"
    "   + '<span>' + s.name.trim() + ': <b>' + f(a) + '\u2013' + f(b) + '</b></span></div>'; });"
    " if (!html) return hide();"
    " if (!tip) { tip = document.createElement('div'); tip.className = 'msh-tip'; root.style.position = 'relative';"
    "  tip.style.cssText = 'position: absolute; z-index: 12; pointer-events: none; padding: 8px 10px; font-size: 12px;"
    " border-radius: 5px; white-space: nowrap; background: var(--card-background-color, #fff);"
    " color: var(--primary-text-color, #212121); border: 1px solid var(--divider-color, #e0e0e0);"
    " box-shadow: 2px 2px 6px -4px #999;'; root.appendChild(tip); }"
    " tip.innerHTML = html; tip.style.display = 'block';"
    " const left = px + g.translateX + 14, room = sr.width - left - tip.offsetWidth - 4;"
    " tip.style.left = (room < 0 ? px + g.translateX - tip.offsetWidth - 14 : left) + 'px';"
    " tip.style.top = Math.max(0, py + g.translateY - tip.offsetHeight / 2) + 'px'; }; ]]]"
)


def _blocks_card(r: Resolver, view: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Goedkoopste (groen) en duurste (rood) aaneengesloten blok van 1, 2, 3, 4 en 6 uur, op inkoopprijs.

    Eén rij per blokduur, geen bedragen. Een lopend blok blijft staan tot het einde (zie PriceCoordinator.block).
    """
    rows = len(_BLOCK_HOURS)
    series: list[dict[str, Any]] = []
    labels: dict[int, str] = {}
    pairs: list[tuple[int, str, str]] = []             # (rij, groen, rood) voor het percentage
    solar = r("binary_sensor", "msh_solar_above")
    base = 1 if solar else 0                           # onderste rij voor de zon
    for i, h in enumerate(_BLOCK_HOURS):
        y = rows - i + base                            # 1 uur bovenaan
        labels[y] = f"{h} uur"
        green, red = r("sensor", f"msh_block_goedkoop_{h}h"), r("sensor", f"msh_block_duur_{h}h")
        if green and red:
            pairs.append((y, green, red))
        # per regel één groen en één rood blok (het volgende blok staat alleen in de attributen)
        for (kind, name, colour), (nxt, start, end) in (
                (k, (False, "entity.state", "entity.attributes.eind"))
                for k in (("goedkoop", "Goedkoopste", BLOCK_CHEAP_COLOUR),
                          ("duur", "Duurste", BLOCK_EXPENSIVE_COLOUR))):
            entity = r("sensor", f"msh_block_{kind}_{h}h")
            if not entity:
                continue
            lo, hi = y - 0.35, y + 0.35
            series.append({
                "entity": entity, "name": f"{'Volgende ' + name.lower() if nxt else name} {h} uur",
                "type": "rangeArea", "color": colour,
                # vulling en rand zoals de prijsbalken: iets lichter, rand in de eigen kleur;
                # het volgende blok (ligt al vast) lichter
                "opacity": round(BAR_OPACITY * 0.45, 2) if nxt else BAR_OPACITY,
                "stroke_width": BAR_STROKE, "curve": "straight", "extend_to": False,
                "show": {"in_header": False, "legend_value": False},
                "data_generator": (
                    f"const s = new Date({start}).getTime(), e = new Date({end}).getTime();\n"
                    "if (isNaN(s) || isNaN(e)) return [];\n"
                    # een punt per kwartier: dan vindt de tooltip het blok over de hele lengte
                    "const p = [];\n"
                    f"for (let t = s; t <= e; t += 900000) p.push([t, [{lo}, {hi}]]);\n"
                    "return p;\n"
                ),
            })
    if solar and series:
        # onderste rij: gele balk zolang de verwachte zonnestroom boven de zon-drempel ligt
        y = 1
        labels[y] = "Zon"
        # één serie per periode (een rangeArea kan geen gaten hebben); meer dan SOLAR_PERIODS zonnige
        # stukken in twee dagen komt niet voor
        for n in reversed(range(SOLAR_PERIODS)):
            series.insert(0, {
                "entity": solar, "name": "Zon", "type": "rangeArea", "color": SOLAR_COLOUR,
                "opacity": BAR_OPACITY, "stroke_width": BAR_STROKE, "curve": "straight", "extend_to": False,
                "show": {"in_header": False, "legend_value": False},
                "data_generator": (
                    f"const per = (entity.attributes.periodes || [])[{n}];\n"
                    "if (!per) return [];\n"
                    "const s = new Date(per[0]).getTime(), e = new Date(per[1]).getTime();\n"
                    "if (isNaN(s) || isNaN(e)) return [];\n"
                    "const p = [];\n"
                    f"for (let t = s; t <= e; t += 900000) p.push([t, [{y - 0.35}, {y + 0.35}]]);\n"
                    "return p;\n"
                ),
            })
        rows += 1
    if not series:
        return None
    view = view or {}
    back = view.get("blocks_back_h", 1)
    formatter = ("[[[ return (v) => ({" + ", ".join(f"{y}: '{t}'" for y, t in labels.items())
                 + "})[Math.round(v)] || ''; ]]]")
    # Naast het latere blok van elke rij het verschil met het eerdere, op de gemiddelde inkoopprijs, als
    # gewone tekst: rood na groen "+xx %" (zoveel duurder dan groen), groen na rood "−xx %" (zoveel goedkoper
    # dan rood). Meer dan 100 % (of groen op 0 ct of lager): "> 100 %" / "< −100 %". Rechts van het blok,
    # of links als het blok tegen het eind van de grafiek staat. De code loopt opnieuw als een blok verandert.
    span_h = view.get("blocks_span_h", 30)
    # Het label komt rechts van het latere blok. Staat daar een ander blok (bv. het lichte volgende blok), dan
    # liever links van het eerdere blok; is daar geen plaats, dan achter de blokken die in de weg staan.
    # Breedte van het label: ongeveer 8 % van de kaart.
    percent = (
        "[[[ const rows = " + json.dumps([[y, g, d] for y, g, d in pairs]) + "; const out = [];"
        " const hour = new Date(); hour.setMinutes(0, 0, 0);"
        " const first = hour.getTime() - " + str(back) + " * 3600000, last = first + " + str(span_h) + " * 3600000;"
        " const w = (last - first) * 0.08;"
        " const iv = (st, a, b) => { const s = Date.parse(st.attributes[a] ?? st.state), e = Date.parse(st.attributes[b]);"
        " return isNaN(s) || isNaN(e) ? null : [s, e]; };"
        " for (const [y, g, d] of rows) { const G = states[g], D = states[d]; if (!G || !D) continue;"
        " const ga = G.attributes.gemiddelde_prijs, da = D.attributes.gemiddelde_prijs;"
        " const gi = iv(G, '_', 'eind'), di = iv(D, '_', 'eind');"
        " if (!gi || !di || typeof ga !== 'number' || typeof da !== 'number') continue;"
        " const redLate = di[0] > gi[0]; let text;"
        " if (redLate) { const p = (da - ga) / Math.abs(ga || 1e-9);"
        " text = ga <= 0 || p > 1 ? '> 100%' : (p < 0 ? '\u2212' : '+') + Math.abs(Math.round(p * 100)) + '%'; }"
        " else { if (da <= 0) continue; const p = (da - ga) / da;"
        " text = p > 1 ? '< \u2212100%' : (p < 0 ? '+' : '\u2212') + Math.abs(Math.round(p * 100)) + '%'; }"
        " const late = redLate ? di : gi, early = redLate ? gi : di;"
        " const all = [gi, di];"
        " const free = (a, b) => a >= first && b <= last && !all.some(([s, e]) => s < b && e > a);"
        " let x = late[1], left = false, hit;"
        " while ((hit = all.find(([s, e]) => s < x + w && e > x))) x = hit[1];"
        " if (!free(x, x + w) || (x > late[1] && free(early[0] - w, early[0]))) {"
        " if (free(early[0] - w, early[0])) { x = early[0]; left = true; } else if (x + w > last) { x = early[0]; left = true; } }"
        " out.push({x: x, y: y, marker: {size: 0}, label: {text: text, borderWidth: 0, offsetY: 9,"
        " offsetX: left ? -4 : 4, textAnchor: left ? 'end' : 'start', style: {background: 'transparent',"
        " color: 'var(--primary-text-color, #212121)', fontSize: '11px'}}}); }"
        + (
            # Zon-regel (onderaan): achter elke gele balk "> x Watt", zonder balk "geen zon > x Watt"
            f" const Z = states['{solar}']; if (Z) {{"
            " const thr = Math.round(+(Z.attributes.drempel ?? 0)) + ' Watt';"
            " const lab = (x, text, left) => out.push({x: x, y: 1, marker: {size: 0}, label: {text: text, borderWidth: 0,"
            " offsetY: 9, offsetX: left ? -4 : 4, textAnchor: left ? 'end' : 'start', style: {background: 'transparent',"
            " color: 'var(--primary-text-color, #212121)', fontSize: '11px'}}});"
            " const per = (Z.attributes.periodes || []).map(([a, b]) => [Date.parse(a), Date.parse(b)])"
            " .filter(([a, b]) => !isNaN(a) && !isNaN(b) && b > first && a < last);"
            " if (!per.length) lab(first, 'geen zon > ' + thr, false);"
            " for (const [a, b] of per) { if (b + w <= last) lab(b, '> ' + thr, false); else lab(Math.max(a, first), '> ' + thr, true); } }"
            if solar else ""
        )
        + " return out; ]]]"
    )
    return {
        "type": "custom:apexcharts-card", **_APEX_BASE,
        "header": {"show": True, "title": "Goedkoopste en duurste uren"},
        "graph_span": f"{view.get('blocks_span_h', 30)}h",
        "span": {"start": "hour", "offset": f"-{back}h"},
        "now": {"show": True, "label": "Nu"},
        "yaxis": [{"min": 0, "max": rows + 1, "apex_config": {
            "tickAmount": rows + 1, "labels": {"formatter": formatter}}}],
        "apex_config": {
            "legend": {"show": False},
            "xaxis": _x(view.get("blocks_span_h", 30), view.get("blocks_step_h")),
            "grid": {"yaxis": {"lines": {"show": False}}},
            "markers": {"size": 0, "hover": {"size": 0, "sizeOffset": 0}},   # geen hoverpunten op de blokken
            **({"annotations": {"points": percent}} if pairs or solar else {}),
            "tooltip": {"enabled": False},
            "chart": {"height": 220, "events": {"mouseMove": _BLOCK_HOVER}},
        },
        "series": series,
    }


def blocks_view(hass: HomeAssistant, r: Resolver, now: datetime) -> dict[str, Any]:
    """Hoe ver de blokkenkaart terug en vooruit kijkt: terug tot het begin van het vroegste lopende blok,
    vooruit tot het eind van het laatste blok of de laatst bekende prijs."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    first, last = hour - timedelta(hours=1), hour + timedelta(hours=6)
    for kind in ("goedkoop", "duur"):
        for h in _BLOCK_HOURS:
            st = hass.states.get(r("sensor", f"msh_block_{kind}_{h}h") or "")
            s = dt_util.parse_datetime(st.state) if st else None
            e = dt_util.parse_datetime(str(st.attributes.get("eind"))) if st else None
            if s and e:
                first, last = min(first, s), max(last, e)
    times = sorted(t for t, _ in _points(hass, r("sensor", "msh_dynamic_price")))
    if times:                                   # tot het eind van de laatst bekende prijs, niet verder
        step_price = (times[-1] - times[-2]) if len(times) > 1 else timedelta(hours=1)
        last = times[-1] + step_price
    back = max(1, min(6, math.ceil((hour - first).total_seconds() / 3600)))
    # streepjes op ronde tijden (00:00, 06:00 ...) en hooguit 4 stukken: begin op een veelvoud van de stap
    for step in (3, 6, 8, 12, 24):
        b = back + dt_util.as_local(hour - timedelta(hours=back)).hour % step
        span = max(step, math.ceil((last - (hour - timedelta(hours=b))).total_seconds() / 3600))
        if math.ceil(span / step) <= 4:
            back = b
            break
    span = step * math.ceil(span / step)        # eindigt de laatste prijs om middernacht, dan precies passend
    return {"blocks_back_h": back, "blocks_span_h": span, "blocks_step_h": step}


def _now_blocks_md(r: Resolver) -> str | None:
    """Kaart "Nu in blok": per blokduur een bolletje, vol groen of rood als we nu in het goedkoopste of
    duurste blok zitten, anders een grijs randje. Geen eindtijden: elk blok heeft zijn eigen."""
    on = '<font color="%s"><ha-icon icon="mdi:circle"></ha-icon></font>'
    off = '<font color="#9e9e9e"><ha-icon icon="mdi:circle-outline"></ha-icon></font>'
    rows = []
    for kind, name, colour in (("goedkoop", "Goedkoopste", BLOCK_CHEAP_COLOUR), ("duur", "Duurste", BLOCK_EXPENSIVE_COLOUR)):
        cells = []
        for h in _BLOCK_HOURS:
            entity = r("binary_sensor", f"msh_block_{kind}_{h}h_active")
            if not entity:
                return None
            cells.append("{{ '" + on % colour + "' if is_state('" + entity + "', 'on') else '" + off + "' }}")
        rows.append(f"| **{name}** | " + " | ".join(cells) + " |")
    head = "| | " + " | ".join(f"{h} uur" for h in _BLOCK_HOURS) + " |"
    return "### Nu in blok\n" + head + "\n|:--|" + ":-:|" * len(_BLOCK_HOURS) + "\n" + "\n".join(rows)


def _prijzen_view(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> dict[str, Any]:
    sections = [{"type": "grid", "cards": left}]
    if right:
        sections.append({"type": "grid", "cards": right, "column_span": 2})
    return {
        "title": "Stroomprijzen",
        "views": [{"title": "Stroomprijzen", "path": "stroomprijzen", "icon": "mdi:chart-bar", "type": "sections",
                   "max_columns": 3, "sections": sections}],
    }


# Templates (Jinja) voor de markdownkaarten: alles in ct/kWh, tijden lokaal.
_HOUR = "{{ as_timestamp(%s) | timestamp_custom('%%H:%%M') if %s else 'nog niet bekend' }}"


def _ct(expr: str) -> str:
    """Jinja: EUR/kWh naar ct/kWh met een komma, of een streepje als er (nog) niets is."""
    return ("{% set v = " + expr + " %}{{ ('%.1f' | format(v * 100)) | replace('.', ',') ~ ' ct' "
            "if v is number else '–' }}")


def _block(expr: str) -> str:
    """Jinja: begin van een uur naar een blok, bijv. 04:00–05:00."""
    return ("{% set t = as_timestamp(" + expr + ", none) %}{{ (t | timestamp_custom('%H:%M')) ~ '–' ~ "
            "((t + 3600) | timestamp_custom('%H:%M')) if t else '–' }}")


_SELL_NEGATIVE = ("**Terugleveren kost nu geld.** De verkoopprijs is negatief (%s/kWh): voor elke kWh die je nu "
                  "teruglevert, betaal je. Gebruik de stroom nu liever zelf, bijvoorbeeld voor de wasmachine, "
                  "de auto of de batterij.")
_BUY_NEGATIVE = ("**Stroom gebruiken levert nu geld op.** De inkoopprijs is negatief (%s/kWh), inclusief "
                 "energiebelasting.")


def _negative_cards(buy: str | None, sell: str | None) -> list[dict[str, Any]]:
    """Start: een duidelijke melding zolang de prijs onder nul is (verdwijnt vanzelf)."""
    out = []
    for e, text in ((sell, _SELL_NEGATIVE), (buy, _BUY_NEGATIVE)):
        if e:
            out.append({
                "type": "conditional",
                "conditions": [{"condition": "numeric_state", "entity": e, "below": 0}],
                "card": {"type": "markdown", "content": "⚠️ " + text % _ct(f"states('{e}') | float(none)")},
                "grid_options": {"columns": "full"},
            })
    return out


def _negative_md(buy: str, sell: str | None) -> str:
    """Stroomprijzen: dezelfde meldingen boven de tabel, alleen als de prijs nu onder nul is."""
    lines = []
    for e, text in ((sell, _SELL_NEGATIVE), (buy, _BUY_NEGATIVE)):
        if e:
            lines.append("{% if (states('" + e + "') | float(0)) < 0 %}⚠️ "
                         + text % _ct(f"states('{e}') | float(none)") + "\n\n{% endif %}")
    return "".join(lines)


def _summary_md(buy: str, sell: str | None) -> str:
    """Een sectie Vandaag en een sectie Morgen, met inkoop en verkoop naast elkaar, alles in ct/kWh."""
    def a(e: str, attr: str) -> str:
        return "state_attr('%s', '%s')" % (e, attr)

    cols = [buy] + ([sell] if sell else [])

    def table(day: str) -> list[str]:
        rows = ["| | Inkoop |" + (" Verkoop |" if sell else ""), "|:---|" + "---:|" * len(cols)]
        if day == "vandaag":
            rows.append("| Nu | " + " | ".join(_ct(f"states('{e}') | float(none)") for e in cols) + " |")
        for label, key in (("Laagste", "laagste"), ("Gemiddeld", "gemiddelde"), ("Hoogste", "hoogste")):
            rows.append(f"| {label} | " + " | ".join(_ct(a(e, f"{key}_{day}")) for e in cols) + " |")
        for label, key in (("Goedkoopste uur", "goedkoopste_uur"), ("Duurste uur", "duurste_uur")):
            rows.append(f"| {label} | " + " | ".join(_block(a(e, f"{key}_{day}")) for e in cols) + " |")
        return rows

    lines = [_negative_md(buy, sell), "### Vandaag", *table("vandaag"), "", "### Morgen",
             "{% if " + a(buy, "morgen_bekend") + " %}", *table("morgen"),
             "{% else %}De prijzen voor morgen komen rond 13:00.{% endif %}"]
    return "\n".join(lines)


def _table_md(buy: str, sell: str | None) -> str:
    """Zonder apexcharts-card: de komende uren als tabel."""
    head = "| Tijd | Inkoop |" + (" Verkoop |" if sell else "") + "\n|---|---|" + ("---|" if sell else "")
    row = (
        "{% set v = state_attr('" + (sell or buy) + "', 'all_in_prices') or [] %}"
        "{% for p in state_attr('" + buy + "', 'all_in_prices') or [] %}"
        "{% if as_timestamp(p.time) >= now().timestamp() - 3600 and as_timestamp(p.time) | timestamp_custom('%M') == '00' %}"
        "| {{ as_timestamp(p.time) | timestamp_custom('%a %H:%M') }} | {{ '%.1f' | format(p.price * 100) }} |"
        + ("{{ '%.1f' | format(v[loop.index0].price * 100) if v | count > loop.index0 else '' }} |" if sell else "")
        + "\n{% endif %}{% endfor %}"
    )
    return "### Komende uren (ct/kWh)\n" + head + "\n" + row


def _pct(expr: str) -> str:
    """Jinja: percentage met een komma en zonder overbodige ,0 (21%, 9%, 5,5%)."""
    return "{{ ('%g' | format(" + expr + " | float(0))) | replace('.', ',') }}%"


def _explain_md(buy: str, sell: str | None) -> str:
    a = lambda e, attr: "state_attr('%s', '%s')" % (e, attr)  # noqa: E731
    text = (
        "### Zo is de prijs opgebouwd\n"
        "Leverancier: **{{ " + a(buy, "leverancier") + " }}**, afrekening **{{ " + a(buy, "afrekening") + " }}**\n\n"
        "**Inkoop** = beursprijs + " + _pct(a(buy, "btw")) + " btw + opslag " + _ct(a(buy, "opslag"))
        + " + energiebelasting " + _ct(a(buy, "energiebelasting")) + "\n\n"
    )
    if sell:
        text += (
            "**Verkoop** = beursprijs"
            + "{% if " + a(sell, "btw") + " %} + " + _pct(a(sell, "btw")) + " btw{% endif %}"
            + " + opslag " + _ct(a(sell, "opslag")) + "\n\n"
        )
    return text + (
        "De beursprijs is de day-ahead-prijs van Nord Pool voor Nederland, zonder btw. Nord Pool rekent per kwartier; "
        "bij afrekening per uur geldt het gemiddelde van de vier kwartieren. "
        "Is de beursprijs negatief, dan is de verkoopprijs dat meestal ook: dan betaal je voor teruglevering. "
        "Opslag en energiebelasting zijn inclusief btw. "
        "Vaste kosten (netbeheer, vastrecht) en de vermindering energiebelasting zitten er niet in."
    )


def build_systeem(r: Resolver, admin_id: str | None) -> dict[str, Any]:
    show = r("switch", "msh_switch_show_admin_fields")
    adm = _admin_only(admin_id, show)

    def tile(domain: str, uid: str, name: str, **extra: Any) -> dict[str, Any] | None:
        e = r(domain, uid)
        return {"type": "tile", "entity": e, "name": name, **extra} if e else None

    # --- sectie 1: Mijn Slim Huis + toegang op afstand ---
    s1: list[dict[str, Any] | None] = [
        {"type": "heading", "heading": "Mijn Slim Huis", "icon": "mdi:home-heart"},
        {"type": "picture", "image": LOGO_URL, "alt_text": "Mijn Slim Huis de Kempen",
         "tap_action": {"action": "url", "url_path": HELP_MAIL}},
        {"type": "markdown", "text_only": True,
         "content": "Hulp nodig? Tik op het logo om **Mijn Slim Huis** te mailen."},
        {"type": "heading", "heading": "Toegang op afstand", "heading_style": "subtitle", "visibility": adm},
    ]
    switch = r("switch", "msh_switch_remote_access")
    until = r("sensor", "msh_temp_access_until")
    start_btn, stop_btn = r("button", "msh_button_temp_access_start"), r("button", "msh_button_temp_access_stop")
    if switch:
        s1.append({
            "type": "tile", "entity": switch, "name": "Mijn Slim Huis mag op afstand beheren",
            "visibility": adm, "features_position": "bottom", "features": [{"type": "toggle"}],
            "grid_options": {"columns": "full"},
        })
    if start_btn and switch and until:
        s1.append({
            "type": "button", "entity": start_btn, "name": "24 uur toegang geven", "icon": "mdi:account-clock",
            "show_state": False,
            "visibility": [
                {"condition": "state", "entity": switch, "state": "off"},
                {"condition": "state", "entity": until, "state": ["unknown", "unavailable"]},
                *adm,
            ],
            "tap_action": _press(start_btn, "Mijn Slim Huis 24 uur toegang geven? Daarna gaat de toegang vanzelf weer dicht."),
        })
    if until:
        s1.append({
            "type": "markdown",
            "visibility": [{"condition": "state", "entity": until, "state_not": ["unknown", "unavailable"]}, *adm],
            "content": "**Tijdelijke toegang** tot {{ as_timestamp(states('%s')) | timestamp_custom('%%d-%%m om %%H:%%M') }}" % until,
        })
    if stop_btn and until:
        s1.append({
            "type": "button", "entity": stop_btn, "name": "Tijdelijke toegang nu stoppen", "icon": "mdi:account-cancel",
            "show_state": False,
            "visibility": [{"condition": "state", "entity": until, "state_not": ["unknown", "unavailable"]}, *adm],
            "tap_action": _press(stop_btn),
        })
    if show:
        s1.append({
            "type": "tile", "entity": show, "name": "Beheervelden ook voor familie tonen",
            "visibility": adm, "features_position": "bottom", "features": [{"type": "toggle"}],
            "grid_options": {"columns": "full"},
        })

    # --- sectie 2: updates + computer ---
    s2: list[dict[str, Any] | None] = []
    upd = r("sensor", "msh_updates_available")
    if upd:
        s2 += [
            {"type": "heading", "heading": "Updates", "icon": "mdi:package-up", "visibility": adm},
            {"type": "markdown", "visibility": adm, "content": (
                "### Updates: {{ states('%s') }}\n{{ state_attr('%s', 'advies') }}\n{{ state_attr('%s', 'lijst') }}\n"
                % (upd, upd, upd))},
        ]
    auto, now = r("switch", "msh_switch_auto_updates"), r("button", "msh_button_updates_now")
    if auto:
        s2.append({
            "type": "tile", "entity": auto, "name": "'s Nachts automatisch bijwerken", "visibility": adm,
            "features_position": "bottom", "features": [{"type": "toggle"}], "grid_options": {"columns": "full"},
        })
    if now:
        s2.append({
            "type": "button", "entity": now, "name": "Nu bijwerken", "icon": "mdi:download", "show_state": False,
            "visibility": adm, "grid_options": {"columns": "full"},
            "tap_action": _press(now, "Alle veilige updates nu installeren? Home Assistant kan een paar keer herstarten."),
        })
    s2.append({"type": "heading", "heading": "Computer", "icon": "mdi:server"})
    restart = r("binary_sensor", "msh_restart_required")
    if restart:
        s2.append({
            "type": "markdown", "text_only": True, "grid_options": {"columns": "full"},
            "visibility": [{"condition": "state", "entity": restart, "state": "on"}],
            "content": '<ha-alert alert-type="warning" title="Herstart nodig"> Er zijn instellingen gewijzigd die pas '
                       "werken na een herstart. Druk op Herstarten (Home Assistant is dan een paar minuten weg). </ha-alert>",
        })
    s2 += [
        tile("binary_sensor", "msh_p1_online", "P1-meter"),
        tile("binary_sensor", "msh_cloudflare_tunnel", "Toegang van buiten"),
        tile("sensor", "msh_cpu_temp", "CPU-temperatuur"),
        tile("sensor", "msh_disk_free", "Schijf vrij"),
        tile("sensor", "msh_booted", "Draait sinds"),
        tile("sensor", "msh_last_backup", "Laatste backup"),
    ]
    for uid, name, icon, text in (
        ("msh_button_backup", "Backup", "mdi:content-save", "Nu een backup maken?"),
        ("msh_button_reboot", "Herstarten", "mdi:restart", "Computer herstarten? Home Assistant is een paar minuten weg."),
        ("msh_button_shutdown", "Uitzetten", "mdi:power",
         "Computer uitzetten? Hij gaat pas weer aan als je op de aan-knop van het kastje drukt."),
    ):
        if b := r("button", uid):
            s2.append({
                "type": "button", "entity": b, "name": name, "icon": icon, "show_state": False,
                "grid_options": {"columns": 4}, "tap_action": _press(b, text),
            })

    # --- sectie 3: wat de klant zelf aan/uit zet: huisverbruik op Start, dynamische stroomprijzen ---
    s3: list[dict[str, Any] | None] = []
    if house := r("switch", "msh_switch_show_house_power"):
        s3 += [
            {"type": "heading", "heading": "Start", "icon": "mdi:home-circle"},
            {"type": "tile", "entity": house, "name": "Huisverbruik tonen",
             "features_position": "bottom", "features": [{"type": "toggle"}], "grid_options": {"columns": "full"}},
        ]
    if dyn := r("switch", "msh_switch_dynamic_price"):
        on = [{"condition": "state", "entity": dyn, "state": "on"}]
        s3 += [
            {"type": "heading", "heading": "Stroomprijzen", "icon": "mdi:cash-clock"},
            {"type": "tile", "entity": dyn, "name": "Dynamische stroomprijzen tonen",
             "features_position": "bottom", "features": [{"type": "toggle"}], "grid_options": {"columns": "full"}},
            {"type": "markdown", "text_only": True, "visibility": [{"condition": "state", "entity": dyn, "state": "off"}],
             "content": "Heb je een dynamisch contract? Zet dit aan voor de actuele stroomprijs op Start "
                        "en een eigen dashboard Stroomprijzen."},
        ]
        def select(uid: str, name: str) -> None:
            if sel := r("select", uid):
                s3.append({"type": "tile", "entity": sel, "name": name, "visibility": on,
                           "features_position": "bottom", "features": [{"type": "select-options"}],
                           "grid_options": {"columns": "full"}})

        select("msh_select_price_supplier", "Leverancier")
        s3.append({"type": "markdown", "text_only": True, "visibility": on,
                   "content": "Kies je leverancier: dan worden de opslagen ingevuld met de tarieven van "
                              "mijnslimhuis.nl/stroomtarieven, en bijgewerkt als die tarieven veranderen. Kloppen ze niet "
                              "met je contract, pas ze dan hieronder aan (inclusief btw); jouw getallen blijven dan staan. "
                              "Staat je leverancier er niet tussen? Kies **Eigen opslag** en vul ze zelf in."})
        if fill := r("button", "msh_button_tariffs_fill"):
            s3.append({
                "type": "button", "entity": fill, "name": "Tarieven van Mijn Slim Huis invullen", "icon": "mdi:auto-fix",
                "show_state": False, "visibility": on, "grid_options": {"columns": "full"},
                "tap_action": _press(fill, "De opslagen voor je leverancier opnieuw invullen met de tarieven van "
                                           "Mijn Slim Huis? Getallen die je zelf hebt aangepast worden overschreven."),
            })
        # Getallen in een entities-kaart: de velden (mode box) zijn daar gewoon in te typen, ook op de
        # telefoon met het cijfertoetsenbord. Met +/- knoppen kost 2,00 naar 0,00 ct 200 tikken.
        rows = [{"entity": e, "name": name} for uid, name in (
            ("msh_number_price_markup", "Inkoopopslag (ct/kWh incl. btw)"),
            ("msh_number_price_markup_sell", "Terugleveropslag (ct/kWh incl. btw, min = kosten)"),
            ("msh_number_price_vat", "Btw-percentage"),
        ) if (e := r("number", uid))]
        if rows:
            s3.append({"type": "entities", "entities": rows, "visibility": on, "grid_options": {"columns": "full"}})
        if e := r("switch", "msh_switch_price_vat_sell"):
            s3.append({"type": "tile", "entity": e, "name": "Btw ook over teruglevering", "visibility": on,
                       "grid_options": {"columns": "full"}, "features_position": "bottom",
                       "features": [{"type": "toggle"}]})
        if e := r("number", "msh_number_solar_threshold"):
            s3.append({"type": "entities", "entities": [{"entity": e, "name": "Zon-drempel voor de gele balk (W)"}],
                       "visibility": on, "grid_options": {"columns": "full"}})
        select("msh_select_price_resolution", "Prijs per uur of kwartier")
        select("msh_select_price_start_chart", "Grafiek op Start")
        if reset := r("button", "msh_button_blocks_reset"):
            s3.append({
                "type": "button", "entity": reset, "name": "Blokschema opnieuw plannen", "icon": "mdi:calendar-refresh",
                "show_state": False, "visibility": on + adm, "grid_options": {"columns": "full"},
                "tap_action": _press(reset, "Alle goedkoopste en duurste blokken vergeten en opnieuw kiezen? "
                                            "Ook blokken die nu lopen."),
            })
        if cb := r("switch", "msh_switch_colourblind"):
            s3.append({"type": "tile", "entity": cb, "name": "Kleurenblind-vriendelijke kleuren", "visibility": on + adm,
                       "grid_options": {"columns": "full"}, "features_position": "bottom",
                       "features": [{"type": "toggle"}]})

    def clean(cards: list[dict[str, Any] | None]) -> list[dict[str, Any]]:
        return [c for c in cards if c]

    # instellingen van de klant eerst, updates en computer als laatste
    sections = [{"type": "grid", "cards": clean(s1)}]
    if s3:
        sections.append({"type": "grid", "cards": clean(s3)})
    sections.append({"type": "grid", "cards": clean(s2)})
    return {
        "title": "Systeem",
        "views": [{
            "title": "Systeem", "path": "systeem", "icon": "mdi:cog", "type": "sections", "max_columns": 3,
            "sections": sections,
        }],
    }


# ---------------------------------------------------------------------------
# Koppeling met Lovelace. Dit gebruikt interne onderdelen van Home Assistant;
# mislukt het, dan werkt de rest van de integratie gewoon door.
# ---------------------------------------------------------------------------
def _make_class() -> type:
    from homeassistant.components.lovelace.dashboard import LovelaceConfig  # noqa: PLC0415
    from homeassistant.components.lovelace.const import MODE_YAML  # noqa: PLC0415

    class MshDashboard(LovelaceConfig):
        def __init__(self, hass: HomeAssistant, url_path: str, title: str, icon: str,
                     build: Callable[[], Any]) -> None:
            super().__init__(hass, url_path, {
                "url_path": url_path, "title": title, "icon": icon,
                "show_in_sidebar": True, "require_admin": False,
            })
            self._build = build

        @property
        def mode(self) -> str:
            return MODE_YAML

        async def async_get_info(self) -> dict[str, Any]:
            config = await self.async_load(False)
            return {"mode": self.mode, "views": len(config.get("views", []))}

        async def async_load(self, force: bool) -> dict[str, Any]:
            return await self._build()

        async def async_json(self, force: bool) -> json_fragment:
            return json_fragment(json_bytes(await self._build()))

    return MshDashboard


def _is_resource(url: Any, needle: str) -> bool:
    return needle in str(url).replace("-", "").lower()


async def _has_resource(hass: HomeAssistant, needle: str) -> bool:
    """Is een HACS-kaart als dashboardbron geregistreerd (naam zonder streepjes, kleine letters)?

    Twee wegen, want een mislukte detectie betekent stilletjes een andere kaart: de
    lovelace-resources zelf en de opslag daarvan (.storage/lovelace_resources).
    """
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

        resources = hass.data[LOVELACE_DATA].resources
        if not getattr(resources, "loaded", True):
            await resources.async_load()
            resources.loaded = True
        if any(_is_resource(i.get("url", ""), needle) for i in resources.async_items()):
            return True
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Lovelace-resources niet te lezen via de API", exc_info=True)
    try:
        stored = await Store(hass, 1, "lovelace_resources").async_load() or {}
        if any(_is_resource(i.get("url", ""), needle) for i in stored.get("items", [])):
            return True
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Lovelace-resources niet te lezen uit de opslag", exc_info=True)
    return False


async def _has_custom_graph(hass: HomeAssistant) -> bool:
    """energy-custom-graph (HACS) beschikbaar?"""
    return await _has_resource(hass, "energycustomgraph")


def _has_list(st: Any, attribute: str) -> bool:
    prices = st.attributes.get(attribute) if st else None
    return isinstance(prices, list) and bool(prices) and isinstance(prices[0], dict) and {"time", "price"} <= set(prices[0])


def _price_entities(hass: HomeAssistant) -> dict[str, str | None]:
    """Sensoren van EnerPrice (domein nl_day_ahead_prices), herkend aan hun attributen.

    all_in : sensor met all_in_prices (wat de klant betaalt), bij voorkeur "average_all_in_price_today"
    now    : huidige all-in prijs (entiteit-id eindigt op current_all_in_price), voor in de kop
    market : sensor met prices (marktprijs), bij voorkeur "average_price_today"
    """
    reg = er.async_get(hass)
    ids = sorted(
        e.entity_id for e in reg.entities.values()
        if e.platform == "nl_day_ahead_prices" and e.domain == "sensor" and not e.disabled_by
    )

    def pick(attribute: str, prefer: str) -> str | None:
        found = [i for i in ids if _has_list(hass.states.get(i), attribute)]
        return next((i for i in found if prefer in i), found[0] if found else None)

    return {
        "all_in": pick("all_in_prices", "average_all_in_price_today"),
        "now": next((i for i in ids if i.endswith("current_all_in_price")), None),
        "market": pick("prices", "average_price_today"),
    }


def chart_prices(r: Resolver, mode: str = CHART_BOTH) -> dict[str, str | None] | None:
    """De eigen dynamische prijzen voor de grafiek op Start: inkoop, verkoop of beide."""
    buy, sell = r("sensor", "msh_dynamic_price"), r("sensor", "msh_dynamic_price_sell")
    if mode == CHART_SELL and sell:
        return {"all_in": None, "now": None, "market": None, "sell": sell, "sell_only": True,
                "title": "Stroomprijs verkoop"}
    if mode == CHART_BOTH and buy and sell:
        return {"all_in": buy, "now": buy, "market": None, "sell": sell}
    if buy:
        return {"all_in": buy, "now": buy, "market": None}
    return None


def _chart_prices(hass: HomeAssistant, mode: str = CHART_BOTH) -> dict[str, str | None]:
    """Welke prijssensoren de grafiek gebruikt: de eigen dynamische prijzen (Nord Pool met
    opslag en btw, als die in de opties aan staan) gaan voor EnerPrice."""
    return chart_prices(_resolver(hass), mode) or _price_entities(hass)


def _resolver(hass: HomeAssistant) -> Resolver:
    reg = er.async_get(hass)
    return lambda domain, uid: reg.async_get_entity_id(domain, DOMAIN, uid)


async def async_setup_dashboards(hass: HomeAssistant, entry: Any, admin_user_id: Callable[[], Any]) -> Callable[[], None]:
    """Registreer de dashboards. Geeft een functie terug die ze weer weghaalt."""
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML  # noqa: PLC0415

        lovelace = hass.data.get(LOVELACE_DATA)
        if lovelace is None:
            _LOGGER.debug("Lovelace niet geladen: dashboards overgeslagen")
            return lambda: None
        cls = _make_class()

        def _colours(config: dict[str, Any]) -> dict[str, Any]:
            cb = _resolver(hass)("switch", "msh_switch_colourblind")
            on = cb and (st := hass.states.get(cb)) and st.state == "on"
            return colourblind(config) if on else config

        async def build_start_() -> dict[str, Any]:
            mode = entry.options.get(CONF_PRICE_START_CHART, CHART_BOTH)
            prices = _chart_prices(hass, mode) if await _has_resource(hass, "apexchartscard") else None
            levels = (
                price_levels(_window_values(hass, prices.get("all_in"), dt_util.utcnow()))
                if prices else PRICE_LEVELS
            )
            if prices:
                view = chart_view(hass, prices, dt_util.utcnow())
                prices = {**prices, **({"span_h": view["span_h"]} if "span_h" in view else {})}
            return _colours(build_start(_resolver(hass), await _has_custom_graph(hass), prices, levels))

        async def build_systeem_() -> dict[str, Any]:
            return build_systeem(_resolver(hass), await admin_user_id())

        async def build_prijzen_() -> dict[str, Any]:
            apex = await _has_resource(hass, "apexchartscard")
            r = _resolver(hass)
            levels = price_levels(_window_values(hass, r("sensor", "msh_dynamic_price"), dt_util.utcnow()))
            view = chart_view(hass, {"all_in": r("sensor", "msh_dynamic_price"),
                                     "sell": r("sensor", "msh_dynamic_price_sell")}, dt_util.utcnow(), window=False)
            view |= blocks_view(hass, r, dt_util.utcnow())
            view["solar_max_w"] = solar_max_w(hass, r)
            return _colours(build_prijzen(r, apex, levels, view))

        boards = [
            (URL_START, "Start", "mdi:home-circle", build_start_),
            (URL_SYSTEEM, "Systeem", "mdi:cog-outline", build_systeem_),
        ]
        if entry.options.get(CONF_DYNAMIC_PRICE):
            boards.append((URL_PRIJZEN, "Stroomprijzen", "mdi:chart-bar", build_prijzen_))
        added: list[str] = []
        for url, title, icon, build in boards:
            if url in lovelace.dashboards:
                _LOGGER.warning("Dashboard %s bestaat al, overgeslagen", url)
                continue
            lovelace.dashboards[url] = cls(hass, url, title, icon, build)
            try:
                frontend.async_register_built_in_panel(
                    hass, "lovelace", frontend_url_path=url, require_admin=False,
                    config={"mode": MODE_YAML}, sidebar_title=title, sidebar_icon=icon, update=False,
                )
            except ValueError:
                lovelace.dashboards.pop(url, None)
                _LOGGER.warning("Paneel %s bestaat al, overgeslagen", url)
                continue
            added.append(url)

        def remove() -> None:
            for url in added:
                frontend.async_remove_panel(hass, url, warn_if_unknown=False)
                lovelace.dashboards.pop(url, None)

        return remove
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Dashboards konden niet worden geregistreerd (Home Assistant-versie?)", exc_info=True)
        return lambda: None
