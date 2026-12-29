"""Standaardvolgorde van de zijbalk: Start, Energie, Stroomprijzen, Kosten, Systeem.

De zijbalk is een instelling per gebruiker (in de gebruikersdata van Home Assistant).
Voor een gebruiker die zelf nog niets heeft ingesteld, zetten we die eenmalig. Wat een
gebruiker al heeft ingesteld, of later zelf verandert, laten we met rust.

Daarnaast twee WebSocket-opdrachten (alleen admin) waarmee de beheer-app op afstand de zijbalk van
een andere gebruiker (bv. "familie") kan lezen en zetten. HA zelf kan dat alleen voor de ingelogde
gebruiker; wij schrijven in dezelfde gebruikersdata, dus een open scherm werkt meteen bij.
"""
from __future__ import annotations

import logging

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .dashboards import URL_KOSTEN, URL_PRIJZEN, URL_START, URL_SYSTEEM

_LOGGER = logging.getLogger(__name__)

PANEL_ORDER = [URL_START, "energy", URL_PRIJZEN, URL_KOSTEN, URL_SYSTEEM]
HIDDEN_ADMIN = ["media-browser", "todo"]
HIDDEN_FAMILY = ["media-browser", "todo", "logbook", "history"]   # zoals in de golden machine


async def async_apply_default_sidebar(hass: HomeAssistant) -> None:
    store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.sidebar")
    done: set[str] = set((await store.async_load() or {}).get("done", []))
    changed = False
    for user in await hass.auth.async_get_users():
        if user.system_generated or not user.is_active or user.id in done:
            continue
        try:
            user_store = await async_user_store(hass, user.id)
            if "sidebar" not in user_store.data:
                await user_store.async_set_item(
                    "sidebar",
                    {"panelOrder": list(PANEL_ORDER),
                     "hiddenPanels": list(HIDDEN_ADMIN if user.is_admin else HIDDEN_FAMILY)},
                )
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Zijbalk voor gebruiker %s niet kunnen instellen", user.name, exc_info=True)
            continue
        done.add(user.id)
        changed = True
    if changed:
        await store.async_save({"done": sorted(done)})
    await _async_nakijken(hass)


def _nagekeken(sb: dict[str, Any], is_admin: bool) -> dict[str, Any]:
    """Een beheerder mag Systeem niet kwijtraken (wens Johan 22-12): staat het bij een admin op verborgen, dan halen we
    het weer tevoorschijn. En Stroomprijzen en Kosten horen vóór Systeem (wens Johan 29-12), tenzij de gebruiker ze zelf
    al een plek gaf: dan staan ze in de volgorde. Anders zet HA ze helemaal onderaan."""
    order, hidden = list(sb.get("panelOrder") or []), list(sb.get("hiddenPanels") or [])
    if is_admin and URL_SYSTEEM in hidden:
        hidden.remove(URL_SYSTEEM)
    if URL_SYSTEEM in order:
        i = order.index(URL_SYSTEEM)
        order[i:i] = [p for p in (URL_PRIJZEN, URL_KOSTEN) if p not in order]
    return {**sb, "panelOrder": order, "hiddenPanels": hidden}


async def _async_nakijken(hass: HomeAssistant) -> None:
    for user in _real_users(await hass.auth.async_get_users()):
        try:
            user_store = await async_user_store(hass, user.id)
            sb = user_store.data.get("sidebar")
            if isinstance(sb, dict) and (nieuw := _nagekeken(sb, user.is_admin)) != {"panelOrder": [], "hiddenPanels": [], **sb}:
                await user_store.async_set_item("sidebar", nieuw)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Zijbalk van %s niet kunnen nakijken", user.name, exc_info=True)


def _real_users(users) -> list:
    return [u for u in users if not u.system_generated and u.is_active]


@callback
def async_setup_sidebar_ws(hass: HomeAssistant) -> None:
    """Eén keer per HA-start registreren (opnieuw registreren overschrijft alleen)."""
    websocket_api.async_register_command(hass, ws_sidebar_get)
    websocket_api.async_register_command(hass, ws_sidebar_set)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/sidebar/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sidebar_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                         msg: dict[str, Any]) -> None:
    """Alle echte gebruikers met hun zijbalk (None = nog nooit ingesteld)."""
    result = []
    for user in _real_users(await hass.auth.async_get_users()):
        store = await async_user_store(hass, user.id)
        result.append({"id": user.id, "name": user.name, "is_admin": user.is_admin,
                       "sidebar": store.data.get("sidebar"),
                       "default_panel": (store.data.get("core") or {}).get("default_panel")})
    connection.send_result(msg["id"], {"users": result})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/sidebar/set",
    vol.Required("user_id"): str,
    vol.Required("panel_order"): [str],
    vol.Required("hidden_panels"): [str],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sidebar_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection,
                         msg: dict[str, Any]) -> None:
    """Zijbalk van één gebruiker zetten; andere sleutels in zijn zijbalkdata blijven staan."""
    user = await hass.auth.async_get_user(msg["user_id"])
    if user is None or user.system_generated:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Gebruiker niet gevonden")
        return
    store = await async_user_store(hass, user.id)
    current = store.data.get("sidebar")
    value = dict(current) if isinstance(current, dict) else {}
    value["panelOrder"] = list(msg["panel_order"])
    value["hiddenPanels"] = [p for p in msg["hidden_panels"] if not (user.is_admin and p == URL_SYSTEEM)]
    await store.async_set_item("sidebar", value)
    _LOGGER.info("Zijbalk van %s op afstand ingesteld", user.name)
    connection.send_result(msg["id"], {"sidebar": value})
