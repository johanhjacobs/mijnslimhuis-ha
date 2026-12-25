"""Kiosk: een vast scherm aan de muur (bv. een oude iPad) dat inlogt als gebruiker "kiosk".

De gebruiker heeft een simpel wachtwoord en mag daarom alleen vanaf het thuisnetwerk inloggen
(local_only) en alleen kijken (groep system-read-only: apparaten bedienen weigert Home Assistant).

De instellingen staan in de gebruikersdata van de kiosk zelf, net als de zijbalk. De module
frontend/msh-kiosk.js abonneert zich daarop, dus een wijziging op Systeem werkt meteen op het scherm.
"""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.auth.models import User
from homeassistant.auth.providers import homeassistant as auth_ha
from homeassistant.components import websocket_api
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN
from .dashboards import URL_PRIJZEN, URL_START, URL_SYSTEEM

_LOGGER = logging.getLogger(__name__)

USERNAME = "kiosk"
USER_DATA_KEY = f"{DOMAIN}_kiosk"      # ook in frontend/msh-kiosk.js
MIN_PASSWORD = 4
DEFAULTS: dict[str, Any] = {"enabled": True, "dashboard": "start", "view": "energiestroom", "dark": "nacht"}
OPTIONS = {
    vol.Optional("enabled"): bool,
    vol.Optional("dashboard"): vol.In(["start", "prijzen", "afwisselen"]),
    vol.Optional("view"): vol.In(["getallen", "wijzers", "energiestroom"]),
    vol.Optional("dark"): vol.In(["nooit", "nacht", "altijd"]),
}
PASSWORD = vol.All(str, vol.Length(min=MIN_PASSWORD))


async def _async_find(hass: HomeAssistant) -> User | None:
    for user in await hass.auth.async_get_users():
        for cred in user.credentials:
            if cred.auth_provider_type == "homeassistant" and str(cred.data.get("username", "")).lower() == USERNAME:
                return user
    return None


async def _async_info(hass: HomeAssistant) -> dict[str, Any]:
    try:
        url = get_url(hass, allow_external=False, allow_cloud=False)
    except NoURLAvailableError:
        url = None
    if (user := await _async_find(hass)) is None:
        return {"user": None, "options": dict(DEFAULTS), "url": url}
    store = await async_user_store(hass, user.id)
    return {
        "user": {"id": user.id, "name": user.name, "username": USERNAME, "is_admin": user.is_admin,
                 "is_active": user.is_active, "local_only": user.local_only},
        "options": {**DEFAULTS, "enabled": False, **(store.data.get(USER_DATA_KEY) or {})},
        "url": url,
    }


async def _async_save(hass: HomeAssistant, user: User, options: dict[str, Any]) -> None:
    store = await async_user_store(hass, user.id)
    await store.async_set_item(USER_DATA_KEY, options)
    # het adres zonder pad opent dan meteen het goede dashboard
    panel = URL_PRIJZEN if options["dashboard"] == "prijzen" else URL_START
    core = store.data.get("core")
    core = dict(core) if isinstance(core, dict) else {}
    if core.get("default_panel") != panel:
        await store.async_set_item("core", {**core, "default_panel": panel})


@callback
def async_setup_kiosk_ws(hass: HomeAssistant) -> None:
    for command in (ws_get, ws_create, ws_password, ws_set):
        websocket_api.async_register_command(hass, command)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/get"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], await _async_info(hass))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/create", vol.Required("password"): PASSWORD})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_create(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Gebruiker kiosk maken: alleen thuis, alleen kijken."""
    provider = auth_ha.async_get_provider(hass)
    try:
        await provider.async_add_auth(USERNAME, msg["password"])
    except auth_ha.InvalidUser:
        connection.send_error(msg["id"], "exists", "Er is al een gebruiker met de naam kiosk")
        return
    user = None
    try:
        user = await hass.auth.async_create_user("Kiosk", group_ids=[GROUP_ID_READ_ONLY], local_only=True)
        await hass.auth.async_link_user(
            user, await provider.async_get_or_create_credentials({"username": USERNAME}))
    except Exception:
        # geen half account achterlaten, anders lukt een tweede poging nooit
        await provider.async_remove_auth(USERNAME)
        if user is not None:
            await hass.auth.async_remove_user(user)
        raise
    store = await async_user_store(hass, user.id)
    await store.async_set_item("sidebar", {
        "panelOrder": [URL_START, URL_PRIJZEN],
        "hiddenPanels": [URL_SYSTEEM, "energy", "map", "media-browser", "todo", "logbook", "history", "calendar"]})
    await _async_save(hass, user, dict(DEFAULTS))
    _LOGGER.info("Gebruiker kiosk gemaakt (alleen thuisnetwerk, alleen kijken)")
    connection.send_result(msg["id"], await _async_info(hass))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/password", vol.Required("password"): PASSWORD})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_password(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Nieuw wachtwoord. Een simpel wachtwoord kan alleen als het account niet van buiten te gebruiken is en
    niets mag bedienen, dus dat zetten we meteen (weer) goed."""
    if (user := await _usable(hass, connection, msg)) is None:
        return
    await hass.auth.async_update_user(user, group_ids=[GROUP_ID_READ_ONLY], local_only=True)
    await auth_ha.async_get_provider(hass).async_change_password(USERNAME, msg["password"])
    connection.send_result(msg["id"], await _async_info(hass))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/set", **OPTIONS})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (user := await _usable(hass, connection, msg)) is None:
        return
    options = (await _async_info(hass))["options"]
    await _async_save(hass, user, {k: msg.get(k, options[k]) for k in DEFAULTS})
    connection.send_result(msg["id"], await _async_info(hass))


async def _usable(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> User | None:
    """De kioskgebruiker, maar nooit een beheerder die toevallig kiosk heet."""
    user = await _async_find(hass)
    if user is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Er is nog geen gebruiker kiosk")
    elif user.is_admin:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "De gebruiker kiosk is beheerder")
        return None
    return user
