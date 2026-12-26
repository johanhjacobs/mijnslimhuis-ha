"""Thuisbatterij koppelen: het adres invullen, de rest leest Mijn Slim Huis uit de batterij. Alleen voor beheer."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .accusturing import ADRES, BOVEN, INHOUD, LADEN, NAAM, ONDER, ONTLADEN, SN, accus
from .const import CONF_SMART_RULES
from .zendure import Rapport, Zendure, ZendureFout


def _getal(laag: float, hoog: float, stap: float, eenheid: str) -> selector.NumberSelector:
    return selector.NumberSelector(selector.NumberSelectorConfig(
        min=laag, max=hoog, step=stap, unit_of_measurement=eenheid, mode=selector.NumberSelectorMode.BOX))


class ThuisbatterijFlow(ConfigSubentryFlow):
    def __init__(self) -> None:
        self._oud: dict[str, Any] = {}
        self._k: dict[str, Any] = {}
        self._rapport: Rapport | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._get_entry().options.get(CONF_SMART_RULES):
            return self.async_abort(reason="staat_uit")
        fouten: dict[str, str] = {}
        if user_input is not None:
            adres = user_input[ADRES].strip().removeprefix("http://").strip("/")
            zelf = self._get_reconfigure_subentry().subentry_id if self.source == SOURCE_RECONFIGURE else None
            try:
                self._rapport = await Zendure(async_get_clientsession(self.hass), adres).rapport()
            except ZendureFout:
                fouten[ADRES] = "niet_bereikbaar"
            else:
                if any(k[SN] == self._rapport.sn for i, k in accus(self._get_entry()).items() if i != zelf):
                    fouten[ADRES] = "al_gekoppeld"
                else:
                    self._k = {ADRES: adres, SN: self._rapport.sn}
                    return await self.async_step_batterij()
        return self.async_show_form(step_id="user", errors=fouten, last_step=False, data_schema=self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(ADRES): selector.TextSelector()}), user_input or self._oud))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        self._oud = {**sub.data, NAAM: sub.title}
        return await self.async_step_user()

    async def async_step_batterij(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        r = self._rapport
        assert r is not None
        fouten: dict[str, str] = {}
        if user_input is not None:
            naam = user_input[NAAM].strip()
            if not naam:
                fouten[NAAM] = "naam_leeg"
            elif user_input[BOVEN] - user_input[ONDER] < 10:
                fouten[BOVEN] = "grenzen"
            else:
                data = {**self._k, **{v: w for v, w in user_input.items() if v != NAAM}}
                if self.source == SOURCE_RECONFIGURE:
                    return self.async_update_and_abort(self._get_entry(), self._get_reconfigure_subentry(), title=naam, data=data)
                return self.async_create_entry(title=naam, data=data)
        voor = user_input or {NAAM: r.model, LADEN: r.max_laden or None, ONTLADEN: r.max_ontladen or None, ONDER: r.onder, BOVEN: r.boven,
                              **self._oud}
        return self.async_show_form(
            step_id="batterij", errors=fouten, last_step=True, description_placeholders={"model": r.model, "soc": f"{r.soc:.0f}"},
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Required(NAAM): selector.TextSelector(),
                vol.Required(INHOUD): _getal(0.5, 100, 0.01, "kWh"),
                vol.Required(LADEN): _getal(100, 5000, 10, "W"),
                vol.Required(ONTLADEN): _getal(100, 5000, 10, "W"),
                vol.Required(ONDER): _getal(0, 50, 1, "%"),
                vol.Required(BOVEN): _getal(70, 100, 1, "%"),
            }), voor))
