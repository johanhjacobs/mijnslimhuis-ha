"""Dashboards Start en Systeem: samengesteld uit de entiteiten van deze installatie.

De dashboards staan niet in de opslag van de klant maar worden bij elke keer openen
opnieuw opgebouwd. Daardoor komt een update van de integratie vanzelf bij elke klant
aan, en kloppen de entiteit-id's altijd (ze worden via het entiteitenregister gezocht).
Ze zijn alleen-lezen voor de klant; Mijn Slim Huis past ze aan via een nieuwe versie.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from collections.abc import Callable
from typing import Any

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import json_bytes, json_fragment
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_START = "slimhuis-start"
URL_SYSTEEM = "slimhuis-systeem"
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
# Terugval als er te weinig prijzen zijn: vaste grenzen in ct/kWh.
PRICE_LEVELS: tuple[tuple[float, str], ...] = (
    (-1000, "#2e7d32"), (30, "#9ccc65"), (35, "#ffb300"), (38, "#e53935"),
)
_LOW = -1000    # onder alle mogelijke prijzen, ook negatieve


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


def _price_card(
    prices: dict[str, str | None], levels: tuple[tuple[float, str], ...] = PRICE_LEVELS
) -> dict[str, Any] | None:
    """Stroomprijskaart (apexcharts-card), alles in het Nederlands."""
    if all_in := prices.get("all_in"):
        series: list[dict[str, Any]] = []
        if now := prices.get("now"):
            series.append({
                "entity": now, "name": "Nu", "unit": " ct/kWh", "float_precision": 1,
                "transform": "return x * 100;", "show": {"in_chart": False, "in_header": True},
            })
        series.append({
            "entity": all_in, "name": "Prijs", "unit": " ct/kWh", "type": "column", "float_precision": 1,
            "show": {"in_header": False},
            "color_threshold": [{"value": v, "color": c} for v, c in levels],
            "data_generator": (
                "const p = entity.attributes.all_in_prices ?? [];\n"
                "return p.map(e => [new Date(e.time).getTime(), +(e.price * 100).toFixed(2)]);\n"
            ),
        })
        return {
            "type": "custom:apexcharts-card", "experimental": {"color_threshold": True},
            "header": {"show": True, "title": "Stroomprijs", "show_states": True, "colorize_states": True},
            "graph_span": "30h", "span": {"start": "hour", "offset": "-2h"},
            "now": {"show": True, "label": "Nu"},
            "yaxis": [{"decimals": 0, "min": 0}],
            "apex_config": {"legend": {"show": False}, "tooltip": {"x": {"format": "ddd HH:mm"}}},
            "series": series, "grid_options": {"columns": 24},
        }
    if market := prices.get("market"):                     # zonder all-in: de marktprijs
        return {
            "type": "custom:apexcharts-card", "graph_span": "48h", "span": {"start": "day"},
            "now": {"show": True, "label": "Nu"},
            "header": {"show": True, "title": "Stroomprijs (EUR/kWh)"},
            "yaxis": [{"decimals": 3}],
            "series": [{
                "entity": market, "name": "Marktprijs", "stroke_width": 2, "float_precision": 4,
                "type": "column", "opacity": 1,
                "data_generator": (
                    "return entity.attributes.prices.map((entry) => {\n"
                    "  return [new Date(entry.time), entry.price];\n"
                    "});\n"
                ),
            }],
            "grid_options": {"columns": 24},
        }
    return None


def build_start(
    r: Resolver,
    custom_graph: bool = False,
    prices: dict[str, str | None] | None = None,
    levels: tuple[tuple[float, str], ...] = PRICE_LEVELS,
) -> dict[str, Any]:
    cards: list[dict[str, Any]] = []
    if house := r("sensor", "msh_house_power"):
        cards.append({
            "type": "gauge", "entity": house, "name": "🏠 Huisverbruik", "min": 0, "max": 5000, "needle": True,
            "severity": {"green": 0, "yellow": 2500, "red": 4000},
            "grid_options": {"columns": 6, "rows": 3},
        })
    if net := r("sensor", "msh_net_power"):
        # huidig vermogen in W met wijzer; kleuren van het Energiedashboard: blauw = afname, paars = teruglevering
        cards.append({
            "type": "gauge", "entity": net, "name": "⚡ Naar / van het net", "min": -5000, "max": 5000,
            "needle": True,
            "segments": [{"from": -5000, "color": "#a280db"}, {"from": 0, "color": "#488fc2"}],
            "tap_action": {"action": "none"},          # geen i-tje
            "grid_options": {"columns": 6, "rows": 3},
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
            "tap_action": {"action": "none"}, "grid_options": {"columns": 6, "rows": 3},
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

    def clean(cards: list[dict[str, Any] | None]) -> list[dict[str, Any]]:
        return [c for c in cards if c]

    return {
        "title": "Systeem",
        "views": [{
            "title": "Systeem", "path": "systeem", "icon": "mdi:cog", "type": "sections", "max_columns": 3,
            "sections": [{"type": "grid", "cards": clean(s1)}, {"type": "grid", "cards": clean(s2)}],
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


def _chart_prices(hass: HomeAssistant) -> dict[str, str | None]:
    """Welke prijssensoren de grafiek gebruikt: de eigen dynamische prijs (Nord Pool met
    opslag en btw, als die in de opties aan staat) gaat voor EnerPrice."""
    if own := _resolver(hass)("sensor", "msh_dynamic_price"):
        return {"all_in": own, "now": own, "market": None}
    return _price_entities(hass)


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

        async def build_start_() -> dict[str, Any]:
            prices = _chart_prices(hass) if await _has_resource(hass, "apexchartscard") else None
            levels = (
                price_levels(_window_values(hass, prices.get("all_in"), dt_util.utcnow()))
                if prices else PRICE_LEVELS
            )
            return build_start(_resolver(hass), await _has_custom_graph(hass), prices, levels)

        async def build_systeem_() -> dict[str, Any]:
            return build_systeem(_resolver(hass), await admin_user_id())

        added: list[str] = []
        for url, title, icon, build in (
            (URL_START, "Start", "mdi:home-circle", build_start_),
            (URL_SYSTEEM, "Systeem", "mdi:cog-outline", build_systeem_),
        ):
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
