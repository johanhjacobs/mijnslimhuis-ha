"""Kiosk: een vast scherm aan de muur (bv. een oude iPad) dat inlogt als gebruiker "kiosk".

De gebruiker heeft een simpel wachtwoord en mag daarom alleen vanaf het thuisnetwerk inloggen
(local_only) en alleen kijken (groep system-read-only: apparaten bedienen weigert Home Assistant).

De kiosk heeft een eigen dashboard (URL_KIOSK, niet in de zijbalk) en een beheerpagina (URL_KIOSK_BEHEER, alleen voor
beheerders) met alle keuzes en een voorbeeld. De instellingen staan in de gebruikersdata van de kiosk zelf, net als de zijbalk. De module
frontend/msh-kiosk.js abonneert zich daarop, dus een wijziging op die pagina werkt meteen op het scherm.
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
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.loader import async_get_integration
from homeassistant.util import slugify

from .const import DOMAIN
from .dashboards import URL_KIOSK, URL_PRIJZEN, URL_START, URL_SYSTEEM
from .kiosk_wekken import PROEF, SCHERM_ID, SIGNAAL, WEKKER, Wekker
from .prices import BLOCK_HOURS

_LOGGER = logging.getLogger(__name__)

USERNAME = "kiosk"
USER_DATA_KEY = f"{DOMAIN}_kiosk"      # ook in frontend/msh-kiosk.js
MIN_PASSWORD = 4
SCREENS = {"kiosk": URL_KIOSK, "start": URL_START, "prijzen": URL_PRIJZEN}
TILES = ("prijs", "nu", "regels", "apparaten", "verloop", "zon", "sensoren")
# per keuze: (standaard, wat mag)
OPTIONS: dict[str, tuple[Any, Any]] = {
    "enabled": (True, bool),
    # welke schermen, en om de hoeveel seconden hij wisselt als het er meer zijn
    "screens": (["kiosk"], vol.All([vol.In(list(SCREENS))], vol.Length(min=1), vol.Unique())),
    "swap": (30, vol.All(int, vol.Range(10, 600))),
    # wat er op het kioskdashboard staat
    "tiles": (["prijs", "nu", "regels", "apparaten", "verloop"], vol.All([vol.In(TILES)], vol.Unique())),
    "size": (120, vol.All(int, vol.Range(60, 300))),           # cijfers, procent
    "view": ("getallen", vol.In(["getallen", "wijzers", "energiestroom"])),
    "calm": (5, vol.All(int, vol.In([0, 5, 10, 30]))),         # seconden: getallen tegelijk verversen, met het gemiddelde
    "price_by": ("blokken", vol.In(["blokken", "prijs"])),     # waar het prijsvlak naar kleurt
    "hours": (3, vol.All(int, vol.In(BLOCK_HOURS))),           # lengte van het blok in het prijsvlak
    "ct": (True, bool),
    "tint": (False, bool),                                     # hele scherm in de kleur van de prijs
    "control": (True, bool),                                   # tik op een apparaat: zelf ingrijpen (ingrijpen.py)
    "only_busy": (True, bool),                                 # grootverbruikers: alleen wat aan staat of klaar is
    "alert": (True, bool),                                     # bericht als een apparaat begint
    "clock": (True, bool),
    "weather": (True, bool),
    "text": ("", vol.All(str, vol.Length(max=60))),
    "sensors": ([], vol.All([vol.Match(r"^[a-z_]+\.[a-z0-9_]+$")], vol.Length(max=6))),
    "theme": ("auto", vol.In(["auto", "licht", "donker"])),
    # scherm echt uit, en wekken met een melding (kiosk_wekken.py)
    "wake_tablet": ("", vol.Any("", vol.Match(r"^notify\.mobile_app_[a-z0-9_]+$"))),
    "notes": (True, bool),                                     # berichten van slimme regels op het scherm
    "sound": (True, bool),
    "chime": ("drie", vol.In(["bel", "drie", "gong", "druppels", "vogeltje", "gitaar", "staafjes", "gloed"])),  # msh-geluid.js
    "note_for": (20, vol.All(int, vol.Range(5, 600))),         # seconden
}
DEFAULTS: dict[str, Any] = {k: v[0] for k, v in OPTIONS.items()}
HOLD = ["beide", "film", "stroom", "nee"]                    # waarmee de pagina het scherm aan houdt (msh-wakker.js)
PASSWORD = vol.All(str, vol.Length(min=MIN_PASSWORD))


async def _async_find(hass: HomeAssistant) -> User | None:
    for user in await hass.auth.async_get_users():
        if is_kiosk(user):
            return user
    return None


def is_kiosk(user: User) -> bool:
    return any(c.auth_provider_type == "homeassistant" and str(c.data.get("username", "")).lower() == USERNAME for c in user.credentials)


async def async_had_kiosk(hass: HomeAssistant) -> bool:
    """Is er op de pagina Kiosk al eens een kiosk gemaakt?"""
    user = await _async_find(hass)
    return user is not None and isinstance((await async_user_store(hass, user.id)).data.get(USER_DATA_KEY), dict)


async def async_kiosk_mag(hass: HomeAssistant, user: User) -> bool:
    """Mag de kiosk bij slimme regels ingrijpen? Zijn wachtwoord is simpel, dus nooit als hij ook van buitenshuis in kan."""
    if not user.local_only:
        return False
    options = _options((await async_user_store(hass, user.id)).data.get(USER_DATA_KEY))
    return options["enabled"] and options["control"]


def _options(saved: Any) -> dict[str, Any]:
    """Opgeslagen keuzes, aangevuld met de standaard. Oude of onbekende sleutels vallen weg. Heeft de gebruiker nog
    nooit een kiosk gehad, dan staat die uit."""
    saved = saved if isinstance(saved, dict) else {"enabled": False}
    return {k: saved.get(k, d) for k, d in DEFAULTS.items()}


async def async_options(hass: HomeAssistant) -> dict[str, Any]:
    return (await _async_info(hass))["options"]


async def async_complete_options(hass: HomeAssistant) -> None:
    """Na een update kunnen er keuzes bij zijn. Het scherm leest de opgeslagen keuzes, dus die vullen we aan."""
    if (user := await _async_find(hass)) is None:
        return
    saved = (await async_user_store(hass, user.id)).data.get(USER_DATA_KEY)
    if isinstance(saved, dict) and saved != (options := _options(saved)):
        await _async_save(hass, user, options)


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
        "options": _options(store.data.get(USER_DATA_KEY)),
        "url": url,
        "tablets": _tablets(hass, user),
        "awake": (w := hass.data.get(WEKKER)) is not None and w.in_beeld,
        "wake_result": w.uitslag if w is not None else None,
        "screen": er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, SCHERM_ID),
        "sound_by": w.klonk if w is not None else None,
        "sound_last": w.laatste_geluid if w is not None else None,
        "hold": w.vast if w is not None and w.in_beeld else None,
        "sound_may": w.mag_geluid if w is not None else None,
        "wake_error": w.fout if w is not None else None,
    }


def _tablets(hass: HomeAssistant, user: User) -> list[dict[str, Any]]:
    """Telefoons en tablets met de app van Home Assistant; `kiosk` is waar kiosk is ingelogd."""
    diensten = hass.services.async_services_for_domain("notify")
    gevonden = {f"mobile_app_{slugify(e.data.get('device_name', ''))}": e for e in hass.config_entries.async_entries("mobile_app")}
    return sorted(({"id": f"notify.{d}", "name": gevonden[d].title if d in gevonden else d.removeprefix("mobile_app_").replace("_", " "),
                    "kiosk": d in gevonden and gevonden[d].data.get("user_id") == user.id}
                   for d in diensten if d.startswith("mobile_app_")), key=lambda t: (not t["kiosk"], t["name"].lower()))


async def _async_save(hass: HomeAssistant, user: User, options: dict[str, Any]) -> None:
    store = await async_user_store(hass, user.id)
    await store.async_set_item(USER_DATA_KEY, options)
    # het adres zonder pad opent dan meteen het goede dashboard
    panel = SCREENS[options["screens"][0]]
    core = store.data.get("core")
    core = dict(core) if isinstance(core, dict) else {}
    if core.get("default_panel") != panel:
        await store.async_set_item("core", {**core, "default_panel": panel})
    if (wekker := hass.data.get(WEKKER)) is not None:
        wekker.async_options(options)


async def async_start_wekker(hass: HomeAssistant) -> CALLBACK_TYPE:
    """Vanaf nu bijhouden of het scherm van de tablet aan moet. Geeft terug hoe dat weer stopt."""
    wekker = hass.data[WEKKER] = Wekker(hass, await async_options(hass) if await _async_find(hass) else {**DEFAULTS, "enabled": False})
    wekker.async_start()

    @callback
    def stop() -> None:
        wekker.async_stop()
        hass.data.pop(WEKKER, None)

    return stop


@callback
def async_setup_kiosk_acties(hass: HomeAssistant) -> None:
    """Acties voor eigen automatiseringen: wanneer het scherm aan moet, verschilt per huis."""

    def _wekker() -> Wekker:
        wekker = hass.data.get(WEKKER)
        if wekker is None or not wekker.o["enabled"]:
            raise ServiceValidationError("De kiosk staat uit. Zet hem aan op het dashboard Systeem, en daarna op de pagina Kiosk.")
        return wekker

    @callback
    def wekken(_call: ServiceCall) -> None:
        wekker = _wekker()
        if not wekker.o["wake_tablet"]:
            raise ServiceValidationError("Kies eerst op de pagina Kiosk welke tablet het is.")
        wekker.async_wek()

    @callback
    def bericht(call: ServiceCall) -> None:
        _wekker().async_bericht(call.data["titel"], call.data["tekst"], call.data["soort"], call.data["geluid"], call.data["wekken"])

    hass.services.async_register(DOMAIN, "kiosk_wekken", wekken, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, "kiosk_bericht", bericht, schema=vol.Schema({
        vol.Required("titel"): cv.string,
        vol.Optional("tekst", default=""): cv.string,
        vol.Optional("soort", default=""): cv.string,
        vol.Optional("geluid", default=True): cv.boolean,
        vol.Optional("wekken", default=True): cv.boolean,
    }))


@callback
def async_setup_kiosk_ws(hass: HomeAssistant) -> None:
    for command in (ws_get, ws_create, ws_password, ws_set, ws_alive, ws_away, ws_notes, ws_sounded, ws_try):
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


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/kiosk/set",
    **{vol.Optional(k): wat for k, (_, wat) in OPTIONS.items()},
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (user := await _usable(hass, connection, msg)) is None:
        return
    options = (await _async_info(hass))["options"]
    await _async_save(hass, user, {k: msg.get(k, options[k]) for k in DEFAULTS})
    connection.send_result(msg["id"], await _async_info(hass))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/alive", vol.Optional("app", default=False): bool,
                                  vol.Optional("sound"): vol.In(["altijd", "tik", "nee"]),
                                  vol.Optional("hold"): vol.In(HOLD), vol.Optional("age", default=0): vol.Coerce(int)})
@websocket_api.async_response
async def ws_alive(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Teken van de tablet dat het scherm aan is. Alleen van de kiosk zelf."""
    user, wekker = await _async_find(hass), hass.data.get(WEKKER)
    if user is None or wekker is None or connection.user.id != user.id:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Alleen voor de kiosk")
        return
    version = (await async_get_integration(hass, DOMAIN)).version
    connection.send_result(msg["id"], {**wekker.async_teken(msg["app"], msg.get("sound"), msg.get("hold"), msg["age"]), "version": str(version)})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/away",
                                  vol.Optional("hold"): vol.In(HOLD), vol.Optional("age", default=0): vol.Coerce(int)})
@websocket_api.async_response
async def ws_away(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """De tablet gaat slapen."""
    user, wekker = await _async_find(hass), hass.data.get(WEKKER)
    if user is None or wekker is None or connection.user.id != user.id:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Alleen voor de kiosk")
        return
    wekker.async_weg(msg.get("hold"), msg["age"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/notes"})
@websocket_api.async_response
async def ws_notes(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Nieuwe berichten meteen op het scherm. Na het wekken haalt de pagina het bericht op met `alive`."""
    user = await _async_find(hass)
    if user is None or connection.user.id != user.id:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Alleen voor de kiosk")
        return

    @callback
    def door(note: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], note))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAAL, door)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/sounded", vol.Required("page"): bool,
                                  vol.Optional("why", default=""): vol.All(str, vol.Length(max=60))})
@websocket_api.async_response
async def ws_sounded(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Bij een bericht: heeft de pagina zelf geluid gespeeld, of hield de tablet dat tegen?"""
    user, wekker = await _async_find(hass), hass.data.get(WEKKER)
    if user is None or wekker is None or connection.user.id != user.id:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "Alleen voor de kiosk")
        return
    wekker.async_geluid(msg["page"], msg["why"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/kiosk/try"})
@websocket_api.require_admin
@callback
def ws_try(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Proefbericht: wekt de tablet en staat in de strook onderaan."""
    if (wekker := hass.data.get(WEKKER)) is not None:
        wekker.async_bericht("Proefbericht", "Zo zie je straks een bericht van de vaatwasser.", PROEF, geluid=wekker.o["sound"])
    connection.send_result(msg["id"])


async def _usable(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> User | None:
    """De kioskgebruiker, maar nooit een beheerder die toevallig kiosk heet."""
    user = await _async_find(hass)
    if user is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Er is nog geen gebruiker kiosk")
    elif user.is_admin:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_ALLOWED, "De gebruiker kiosk is beheerder")
        return None
    return user
