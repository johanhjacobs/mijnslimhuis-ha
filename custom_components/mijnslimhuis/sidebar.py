"""Standaardvolgorde van de zijbalk: Start, Energie, Systeem.

De zijbalk is een instelling per gebruiker (in de gebruikersdata van Home Assistant).
Voor een gebruiker die zelf nog niets heeft ingesteld, zetten we die eenmalig. Wat een
gebruiker al heeft ingesteld, of later zelf verandert, laten we met rust.
"""
from __future__ import annotations

import logging

from homeassistant.components.frontend.storage import async_user_store
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .dashboards import URL_START, URL_SYSTEEM

_LOGGER = logging.getLogger(__name__)

PANEL_ORDER = [URL_START, "energy", URL_SYSTEEM]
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
