"""Dashboards Start en Systeem: samengesteld uit de entiteiten van deze installatie.

De dashboards staan niet in de opslag van de klant maar worden bij elke keer openen
opnieuw opgebouwd. Daardoor komt een update van de integratie vanzelf bij elke klant
aan, en kloppen de entiteit-id's altijd (ze worden via het entiteitenregister gezocht).
Ze zijn alleen-lezen voor de klant; Mijn Slim Huis past ze aan via een nieuwe versie.
"""
from __future__ import annotations

import logging
from pathlib import Path
from collections.abc import Callable
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.const import EVENT_PANELS_UPDATED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.json import json_bytes, json_fragment

from . import koppelen, verbruikers
from .const import (
    CHART_BOTH,
    CONF_COSTS,
    CONF_DYNAMIC_PRICE,
    CONF_KIOSK,
    CONF_PRICE_START_CHART,
    DOMAIN,
    STROOMTARIEVEN_PAGE,
)
from .laad_entiteiten import UNIQUE_ADVIES, UNIQUE_REGELT, uid as advies_uid
from .laadadvies import INSTELLINGEN
from .p1 import Phases, discover_p1, discover_phases
from .prices import BLOCK_HOURS, CHEAP, EXPENSIVE
from .regel_entiteiten import PER_REGEL, UNIQUE_ALSOF, UNIQUE_LOG, UNIQUE_MASTER, uid

_LOGGER = logging.getLogger(__name__)

URL_START = "slimhuis-start"
URL_SYSTEEM = "slimhuis-systeem"
URL_PRIJZEN = "slimhuis-stroomprijzen"
URL_REGELS = "slimhuis-regels"
URL_KIOSK = "slimhuis-kiosk"                    # het scherm zelf, niet in de zijbalk
URL_KIOSK_BEHEER = "slimhuis-kiosk-beheer"     # alle keuzes voor de kiosk, alleen voor beheerders
URL_KOSTEN = "slimhuis-kosten"
ALLE_URLS = (URL_START, URL_SYSTEEM, URL_PRIJZEN, URL_KOSTEN, URL_REGELS, URL_KIOSK, URL_KIOSK_BEHEER)
# Eigen kaarten (frontend/), door de integratie zelf geserveerd en als module in de frontend geladen.
CARDS_URL = "/mijnslimhuis_static"
CARDS_DIR = Path(__file__).parent / "frontend"
PRICES_CARD = "msh-stroomprijzen-card"
START_CARD = "msh-start-card"
SYSTEEM_CARD = "msh-systeem-card"
REGELS_CARD = "msh-regels-card"
KOSTEN_CARD = "msh-kosten-card"
KIOSK_CARD = "msh-kiosk-card"
KIOSK_BEHEER_CARD = "msh-kiosk-beheer-card"
KIOSK_MODULE = "msh-kiosk"            # geen kaart: kioskmodus, doet alleen iets voor gebruiker kiosk
VERVERS_MODULE = "msh-ververs"        # geen kaart: ververst een open pagina na een update
CARDS = (PRICES_CARD, START_CARD, SYSTEEM_CARD, KOSTEN_CARD, REGELS_CARD, KIOSK_CARD, KIOSK_BEHEER_CARD)
HELP_MAIL = "mailto:info@mijnslimhuis.nl?subject=Hulp%20nodig%20met%20Home%20Assistant"

# Zoekt een entiteit-id bij (domein, unique_id van deze integratie); None als hij niet bestaat.
Resolver = Callable[[str, str], str | None]


def _panel(title: str, path: str, icon: str, card: dict[str, Any]) -> dict[str, Any]:
    return {"title": title, "views": [{"title": title, "path": path, "icon": icon, "type": "panel", "cards": [card]}]}


def build_start(r: Resolver, chart: str = CHART_BOTH, phases: Phases = Phases(),
                apparaten: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Dashboard Start: één eigen kaart (custom:msh-start-card) met Nu (huis, inkoop/verkoop, zon, batterij),
    een melding bij een negatieve prijs, de afgelopen 24 uur, de stroomprijs en de zon. De kaart laat
    weg wat er niet is; hier krijgt hij de entiteit-id's mee."""
    s = lambda uid: r("sensor", uid)  # noqa: E731
    return _panel("Start", "start", "mdi:lightning-bolt-circle", {
        "type": f"custom:{START_CARD}",
        "house": s("msh_house_power"), "net": s("msh_net_power"), "solar": s("msh_solar_power"),
        "battery": s("msh_battery_power"), "soc": s("msh_battery_soc"),
        "solar_energy": s("msh_solar_energy"), "net_import": s("msh_net_import"), "net_export": s("msh_net_export"),
        "solar_today": s("msh_solar_today"), "forecast_today_remaining": s("msh_forecast_today_remaining"),
        "forecast_tomorrow": s("msh_forecast_tomorrow"), "solar_above": r("binary_sensor", "msh_solar_above"),
        "buy": s("msh_dynamic_price"), "sell": s("msh_dynamic_price_sell"), "chart": chart,
        "cheap3": s(f"msh_block_{CHEAP}_3h"), "colourblind": r("switch", "msh_switch_colourblind"),
        "prices_url": f"/{URL_PRIJZEN}", "house_style": r("select", "msh_select_house_style"),
        "festive": r("switch", "msh_switch_festive"),
        "show_phases": r("switch", "msh_switch_show_phases"), "phases": list(phases.items),
        "phase_fuse": r("select", "msh_select_phase_fuse"),
        "show_battery_24h": r("switch", "msh_switch_show_battery_24h"),
        "verbruikers": apparaten or [],
    })


def build_systeem(r: Resolver, admin_id: str | None, phases: Phases = Phases(),
                  kosten: bool = False, versie: str = "") -> dict[str, Any]:
    """Dashboard Systeem: één eigen kaart (custom:msh-systeem-card). Beheervelden ziet alleen het
    beheer-account, of iedereen als 'beheervelden tonen' aan staat; dat regelt de kaart zelf."""
    def ids(domain: str, **keys: str) -> dict[str, str | None]:
        return {k: r(domain, uid) for k, uid in keys.items()}

    return _panel("Systeem", "systeem", "mdi:cog", {
        "type": f"custom:{SYSTEEM_CARD}", "admin_id": admin_id, "versie": versie,
        "logo": f"{CARDS_URL}/logo.svg", "logo_dark": f"{CARDS_URL}/logo-donker.svg", "help_mail": HELP_MAIL,
        "phases_found": len(phases.items), "phases_disabled": phases.disabled,
        "phases_volt_disabled": phases.volt_disabled,
        # Kosten aan: het blok Kosten, waar alles in staat. Uit: leverancier en opslagen bij de stroomprijzen
        "costs": r("switch", "msh_switch_costs"), "contracten": kosten,
        **ids("switch", remote_access="msh_switch_remote_access", show_admin="msh_switch_show_admin_fields",
              auto_updates="msh_switch_auto_updates", auto_tariffs="msh_switch_auto_tariffs", show_house="msh_switch_show_house_power",
              dynamic_price="msh_switch_dynamic_price", vat_sell="msh_switch_price_vat_sell",
              colourblind="msh_switch_colourblind", festive="msh_switch_festive",
              show_phases="msh_switch_show_phases", smart_rules="msh_switch_smart_rules",
              kiosk="msh_switch_kiosk"),
        # alleen met een batterij: anders valt er niets te tonen
        "show_battery_24h": r("switch", "msh_switch_show_battery_24h") if r("sensor", "msh_battery_power") else None,
        **ids("button", access_start="msh_button_temp_access_start", access_stop="msh_button_temp_access_stop",
              updates_now="msh_button_updates_now", backup="msh_button_backup", reboot="msh_button_reboot",
              shutdown="msh_button_shutdown", tariffs_fill="msh_button_tariffs_fill",
              blocks_reset="msh_button_blocks_reset"),
        **ids("sensor", access_until="msh_temp_access_until", updates="msh_updates_available",
              cpu_temp="msh_cpu_temp", disk_free="msh_disk_free", booted="msh_booted", last_backup="msh_last_backup"),
        **ids("binary_sensor", p1_online="msh_p1_online", tunnel="msh_cloudflare_tunnel",
              restart_required="msh_restart_required"),
        **ids("select", supplier="msh_select_price_supplier", resolution="msh_select_price_resolution",
              start_chart="msh_select_price_start_chart", house_style="msh_select_house_style",
              block_rule="msh_select_block_rule", phase_fuse="msh_select_phase_fuse"),
        **ids("number", markup="msh_number_price_markup", markup_sell="msh_number_price_markup_sell",
              vat="msh_number_price_vat", solar_threshold="msh_number_solar_threshold"),
    })


def _prijzen_kaart(r: Resolver) -> dict[str, Any]:
    """De prijzenkaart zonder beheer en links naar buiten: zo staat hij ook op de kiosk."""
    return {
        "type": f"custom:{PRICES_CARD}",
        "buy": r("sensor", "msh_dynamic_price"), "sell": r("sensor", "msh_dynamic_price_sell"),
        "solar": r("binary_sensor", "msh_solar_above"),
        "solar_energy": r("sensor", "msh_solar_energy"),   # gemeten opwek per uur (statistiek)
        "solar_today": r("sensor", "msh_solar_today"),
        "forecast_today_remaining": r("sensor", "msh_forecast_today_remaining"),
        "forecast_tomorrow": r("sensor", "msh_forecast_tomorrow"),
        "colourblind": r("switch", "msh_switch_colourblind"),
        "blocks": [{"hours": h, "cheap": r("sensor", f"msh_block_{CHEAP}_{h}h"),
                    "dear": r("sensor", f"msh_block_{EXPENSIVE}_{h}h")} for h in BLOCK_HOURS],
    }


def build_prijzen(r: Resolver, admin_id: str | None = None) -> dict[str, Any]:
    """Dashboard Stroomprijzen: één eigen kaart (custom:msh-stroomprijzen-card, meegeleverd in frontend/)
    die alles zelf tekent: Nu, blokken, grafieken van vandaag en morgen, cijfers en prijsopbouw.
    Geen ApexCharts of card-mod nodig. De kaart krijgt hier de entiteit-id's mee."""
    if not r("sensor", "msh_dynamic_price"):
        card: dict[str, Any] = {"type": "markdown", "content": "De dynamische stroomprijzen staan uit."}
        view: dict[str, Any] = {"type": "sections", "max_columns": 1, "sections": [{"type": "grid", "cards": [card]}]}
    else:
        card = {
            **_prijzen_kaart(r),
            "battery": r("sensor", "msh_battery_power"),          # zonder batterij: melding over verkopen alleen als de zon op is
            "link": STROOMTARIEVEN_PAGE,
            # knopje "Herschik blokken" (zelfde knop als op Systeem), alleen voor beheer
            "blocks_reset": r("button", "msh_button_blocks_reset"), "admin_id": admin_id,
            "show_admin": r("switch", "msh_switch_show_admin_fields"),
        }
        view = {"type": "panel", "cards": [card]}
    return {"title": "Stroomprijzen",
            "views": [{"title": "Stroomprijzen", "path": "stroomprijzen", "icon": "mdi:chart-bar", **view}]}


def build_kosten() -> dict[str, Any]:
    """Dashboard Kosten: één eigen kaart (custom:msh-kosten-card) die alles bij de integratie opvraagt (kosten.py)."""
    return _panel("Kosten", "kosten", "mdi:currency-eur", {
        "type": f"custom:{KOSTEN_CARD}", "systeem_url": f"/{URL_SYSTEEM}"})


def build_kiosk(r: Resolver, apparaten: list[dict[str, str]], options: dict[str, Any],
                groot: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Het scherm aan de muur: één eigen kaart (custom:msh-kiosk-card) met het prijsvlak, Nu en de slimme regels.
    De keuzes (options) gelden voor wie het dashboard gewoon opent; de kiosk zelf volgt zijn gebruikersdata."""
    start = build_start(r, apparaten=groot)["views"][0]["cards"][0]
    prijzen = _prijzen_kaart(r) if r("sensor", "msh_dynamic_price") else None
    return _panel("Kiosk", "kiosk", "mdi:tablet-dashboard", {
        **start, "type": f"custom:{KIOSK_CARD}", "options": options, "prijzen": prijzen,
        "blocks": {str(h): {"cheap": r("sensor", f"msh_block_{CHEAP}_{h}h"), "dear": r("sensor", f"msh_block_{EXPENSIVE}_{h}h")}
                   for h in BLOCK_HOURS},
        "rules_on": r("switch", UNIQUE_MASTER),
        "apparaten": [{"id": a["id"], "naam": a["naam"], "soort": a["soort"], "status": r("sensor", uid(a["id"], "status")),
                       "meekijken": r("switch", uid(a["id"], "meekijken"))} for a in apparaten],
    })


def build_kiosk_beheer(kiosk: dict[str, Any]) -> dict[str, Any]:
    """Beheerpagina: alle keuzes, met ernaast een voorbeeld (de echte kioskkaart, daarom krijgt hij die config mee)."""
    return _panel("Kiosk", "kiosk", "mdi:tablet-dashboard", {
        "type": f"custom:{KIOSK_BEHEER_CARD}", "kiosk": kiosk["views"][0]["cards"][0]})


def build_regels(r: Resolver, apparaten: list[dict[str, str]], admin_id: str | None = None) -> dict[str, Any]:
    """Dashboard Slimme regels: één eigen kaart (custom:msh-regels-card) met per gekoppeld apparaat wat het nu doet
    en waarom. Koppelen gebeurt op de pagina van de integratie; de beheerder krijgt daar een knop naartoe."""
    return _panel("Slimme regels", "regels", "mdi:auto-mode", {
        "type": f"custom:{REGELS_CARD}", "admin_id": admin_id,
        "show_admin": r("switch", "msh_switch_show_admin_fields"), "colourblind": r("switch", "msh_switch_colourblind"),
        "aan": r("switch", UNIQUE_MASTER), "alsof": r("select", UNIQUE_ALSOF), "log": r("sensor", UNIQUE_LOG),
        "accu": r("sensor", UNIQUE_ADVIES), "accu_regelt": r("sensor", UNIQUE_REGELT),
        "accu_vermogen": r("sensor", "msh_battery_power"), "accu_niveau": r("sensor", "msh_battery_soc"),
        "accu_instellingen": [r("number", advies_uid(i)) for i in INSTELLINGEN],
        "koppelen_url": f"/config/integrations/integration/{DOMAIN}",
        "apparaten": [{**a, **{k._wat: r(domein, uid(a["id"], k._wat)) for domein, rij in PER_REGEL.items() for k in rij}}
                      for a in apparaten],
    })


# ---------------------------------------------------------------------------
# Koppeling met Lovelace. Dit gebruikt interne onderdelen van Home Assistant;
# mislukt het, dan werkt de rest van de integratie gewoon door.
# ---------------------------------------------------------------------------
def _make_class() -> type:
    from homeassistant.components.lovelace.dashboard import LovelaceConfig  # noqa: PLC0415
    from homeassistant.components.lovelace.const import MODE_YAML  # noqa: PLC0415

    class MshDashboard(LovelaceConfig):
        msh = True   # herkenning: dit dashboard is van ons en mag bij herladen vervangen worden

        def __init__(self, hass: HomeAssistant, url_path: str, title: str | None, icon: str | None,
                     build: Callable[[], Any]) -> None:
            super().__init__(hass, url_path, {
                "url_path": url_path, "title": title or "Kiosk", "icon": icon,
                "show_in_sidebar": title is not None, "require_admin": False,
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


def _resolver(hass: HomeAssistant) -> Resolver:
    reg = er.async_get(hass)
    return lambda domain, uid: reg.async_get_entity_id(domain, DOMAIN, uid)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/versie"})
@callback
def ws_versie(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Welke versie de kaarten nu hebben; is een open pagina ouder, dan ververst hij (msh-ververs.js)."""
    connection.send_result(msg["id"], {"versie": hass.data[f"{DOMAIN}_versie"]})


async def _async_register_cards(hass: HomeAssistant) -> None:
    """Serveer frontend/ op CARDS_URL en laad de eigen kaarten als module in de frontend
    (met de versie in het pad, zodat een update meteen de nieuwe kaarten en hun imports geeft).
    Nog eens registreren (herladen) kan geen kwaad; weghalen doet async_remove_dashboards."""
    try:
        from homeassistant.components.http import StaticPathConfig  # noqa: PLC0415
        from homeassistant.loader import async_get_integration  # noqa: PLC0415

        version = (await async_get_integration(hass, DOMAIN)).version
        # Ook onder een pad met de versie (eigen voorvoegsel, botst niet met CARDS_URL): de kaarten importeren msh-common.js en lit.js relatief, en zo
        # haalt de browser na een update ook die bestanden opnieuw op in plaats van een oude kopie te gebruiken.
        done = hass.data.setdefault(f"{DOMAIN}_static", set())
        if hass.http is not None:
            paths = [p for p in (CARDS_URL, f"{CARDS_URL}_{version}") if p not in done]
            if paths:
                await hass.http.async_register_static_paths(
                    [StaticPathConfig(p, str(CARDS_DIR), cache_headers=False) for p in paths])
                done.update(paths)
        urls = [f"{CARDS_URL}_{version}/{card}.js" for card in (*CARDS, KIOSK_MODULE, VERVERS_MODULE)]
        for url in urls:
            frontend.add_extra_js_url(hass, url)
        hass.data[f"{DOMAIN}_card_urls"] = urls
        hass.data[f"{DOMAIN}_versie"] = str(version)
        websocket_api.async_register_command(hass, ws_versie)
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Kaarten van Mijn Slim Huis konden niet worden geladen", exc_info=True)


def _remove_board(hass: HomeAssistant, boards: dict[str | None, Any], url: str) -> None:
    if getattr(boards.get(url), "msh", False):
        frontend.async_remove_panel(hass, url, warn_if_unknown=False)
        boards.pop(url, None)


def async_remove_dashboards(hass: HomeAssistant) -> None:
    """Haal onze dashboards en kaarten weg: alleen bij uitschakelen of verwijderen van de integratie."""
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415

        if (lovelace := hass.data.get(LOVELACE_DATA)) is not None:
            for url in ALLE_URLS:
                _remove_board(hass, lovelace.dashboards, url)
        for url in hass.data.pop(f"{DOMAIN}_card_urls", []):
            frontend.remove_extra_js_url(hass, url)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Dashboards niet weg te halen", exc_info=True)


async def async_setup_dashboards(hass: HomeAssistant, entry: Any, admin_user_id: Callable[[], Any]) -> Callable[[], None]:
    """Registreer de dashboards. Geeft een functie terug voor het uitladen.

    Bij herladen (een instelling op Systeem, een wijziging in het Energiedashboard) blijven de panelen
    staan: verdwijnt een paneel ook maar even, dan stuurt Home Assistant iedereen die het open heeft
    naar het standaarddashboard. De open kaart haalt na het herladen zelf zijn nieuwe configuratie op
    (followConfig in msh-common.js), want EVENT_PANELS_UPDATED geeft een seintje."""
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML  # noqa: PLC0415

        lovelace = hass.data.get(LOVELACE_DATA)
        if lovelace is None:
            _LOGGER.debug("Lovelace niet geladen: dashboards overgeslagen")
            return lambda: None
        cls = _make_class()

        def phases() -> Phases:
            return discover_phases(hass, discover_p1(hass))

        def groot() -> list[dict[str, Any]]:
            r = _resolver(hass)
            return [verbruikers.kaart(s, r("sensor", verbruikers.uid(s.subentry_id)), verbruikers.teller(hass, s.data)) for s in verbruikers.verbruikers(entry)]

        async def build_start_() -> dict[str, Any]:
            return build_start(_resolver(hass), entry.options.get(CONF_PRICE_START_CHART, CHART_BOTH), phases(), groot())

        # ook zonder slimme meter: bij de installatie is die er nog niet, het contract invullen kan dan al
        kosten = bool(entry.options.get(CONF_COSTS))

        versie = str(entry.runtime_data.hub.device_info.get("sw_version") or "")

        async def build_systeem_() -> dict[str, Any]:
            return build_systeem(_resolver(hass), await admin_user_id(), phases(), kosten, versie)

        async def build_kosten_() -> dict[str, Any]:
            return build_kosten()

        async def build_prijzen_() -> dict[str, Any]:
            return build_prijzen(_resolver(hass), await admin_user_id())

        regelaar = entry.runtime_data.regelaar
        apparaten = [{"id": x.id, "naam": x.titel, "soort": x.soort, "wanneer": x.wanneer, "metingen": koppelen.metingen(hass, x.nu)}
                     for x in (regelaar.regels.values() if regelaar else ())]

        async def build_regels_() -> dict[str, Any]:
            return build_regels(_resolver(hass), apparaten, await admin_user_id())

        async def build_kiosk_() -> dict[str, Any]:
            from .kiosk import async_options  # noqa: PLC0415  (kiosk.py gebruikt de adressen hierboven)

            return build_kiosk(_resolver(hass), apparaten, await async_options(hass), groot())

        async def build_kiosk_beheer_() -> dict[str, Any]:
            return build_kiosk_beheer(await build_kiosk_())

        boards = [
            (URL_START, "Start", "mdi:home-circle", build_start_, False),
            (URL_SYSTEEM, "Systeem", "mdi:cog-outline", build_systeem_, False),
        ]
        if entry.options.get(CONF_KIOSK):
            boards += [(URL_KIOSK, None, None, build_kiosk_, False),
                       (URL_KIOSK_BEHEER, "Kiosk", "mdi:tablet-dashboard", build_kiosk_beheer_, True)]
        if entry.options.get(CONF_DYNAMIC_PRICE):
            boards.append((URL_PRIJZEN, "Stroomprijzen", "mdi:chart-bar", build_prijzen_, False))
        if kosten and entry.runtime_data.kosten is not None:
            boards.append((URL_KOSTEN, "Kosten", "mdi:currency-eur", build_kosten_, False))
        if regelaar and (entry.options.get(CONF_DYNAMIC_PRICE) or apparaten):
            # nog niets gekoppeld: alleen de beheerder ziet het dashboard, met uitleg hoe je begint
            boards.append((URL_REGELS, "Slimme regels", "mdi:auto-mode", build_regels_, not apparaten))
        await _async_register_cards(hass)
        for url in set(ALLE_URLS) - {b[0] for b in boards}:
            _remove_board(hass, lovelace.dashboards, url)   # dynamische prijzen, slimme regels, kiosk of kosten uitgezet
        for url, title, icon, build, alleen_beheer in boards:
            existing = lovelace.dashboards.get(url)
            paneel = hass.data.get(frontend.DATA_PANELS, {}).get(url)
            if getattr(existing, "msh", False) and paneel is not None and paneel.require_admin != alleen_beheer:
                _remove_board(hass, lovelace.dashboards, url)   # eerste apparaat erbij of laatste eraf
                existing = paneel = None
            if getattr(existing, "msh", False) and paneel is not None:
                lovelace.dashboards[url] = cls(hass, url, title, icon, build)   # herladen: paneel blijft staan
                continue
            if existing is not None:
                _LOGGER.warning("Dashboard %s bestaat al, overgeslagen", url)
                continue
            lovelace.dashboards[url] = cls(hass, url, title, icon, build)
            try:
                frontend.async_register_built_in_panel(
                    hass, "lovelace", frontend_url_path=url, require_admin=alleen_beheer,
                    config={"mode": MODE_YAML}, sidebar_title=title, sidebar_icon=icon, update=False,
                )
            except ValueError:
                lovelace.dashboards.pop(url, None)
                _LOGGER.warning("Paneel %s bestaat al, overgeslagen", url)
                continue
        hass.bus.async_fire(EVENT_PANELS_UPDATED)   # alles staat klaar: open kaarten lezen hun configuratie opnieuw

        def unload() -> None:
            if entry.disabled_by is not None:
                async_remove_dashboards(hass)

        return unload
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Dashboards konden niet worden geregistreerd (Home Assistant-versie?)", exc_info=True)
        return lambda: None
