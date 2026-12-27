"""Thuisbatterij koppelen: het merk kiezen en de batterij aanwijzen, de rest leest Mijn Slim Huis uit de batterij. Alleen voor beheer."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .accusturing import ADRES, BOVEN, INHOUD, LADEN, MARSTEK, MERK, NAAM, ONDER, ONTLADEN, SN, accus
from .const import CONF_SMART_RULES
from .marstek import STANDAARD_MAX, Marstek, MarstekFout, kastjes
from .zendure import Rapport, Zendure, ZendureFout


def _getal(laag: float, hoog: float, stap: float, eenheid: str) -> selector.NumberSelector:
    return selector.NumberSelector(selector.NumberSelectorConfig(
        min=laag, max=hoog, step=stap, unit_of_measurement=eenheid, mode=selector.NumberSelectorMode.BOX))


class ThuisbatterijFlow(ConfigSubentryFlow):
    def __init__(self) -> None:
        self._oud: dict[str, Any] = {}
        self._k: dict[str, Any] = {}
        self._rapport: Rapport | None = None
        self._voor: dict[str, Any] = {}                # wat de batterij zelf al weet

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._get_entry().options.get(CONF_SMART_RULES):
            return self.async_abort(reason="staat_uit")
        return self.async_show_menu(step_id="user", menu_options=["zendure", "marstek"])

    def _al_gekoppeld(self, sn: str) -> bool:
        zelf = self._get_reconfigure_subentry().subentry_id if self.source == SOURCE_RECONFIGURE else None
        return any(k[SN] == sn for i, k in accus(self._get_entry()).items() if i != zelf)

    async def async_step_marstek(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Een Marstek hangt aan ons kastje, dat al in Home Assistant zit."""
        gevonden, fouten = kastjes(self.hass), {}
        if not gevonden:
            return self.async_abort(reason="geen_kastje")
        if user_input is not None:
            sn = user_input[SN]
            if self._al_gekoppeld(sn):
                fouten[SN] = "al_gekoppeld"
            else:
                try:
                    self._rapport = r = Marstek(self.hass, sn).lees()
                except MarstekFout:
                    fouten[SN] = "kastje_zwijgt"
                else:
                    self._k = {MERK: MARSTEK, ADRES: "", SN: sn}
                    self._voor = {INHOUD: r.inhoud, LADEN: r.max_laden or STANDAARD_MAX, ONTLADEN: r.max_ontladen or STANDAARD_MAX}
                    return await self.async_step_batterij_marstek()
        return self.async_show_form(step_id="marstek", errors=fouten, last_step=False, data_schema=self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(SN): selector.SelectSelector(selector.SelectSelectorConfig(
                options=[selector.SelectOptionDict(value=sn, label=naam) for sn, naam in gevonden.items()], mode=selector.SelectSelectorMode.LIST))}),
            user_input or ({SN: self._oud[SN]} if self._oud else {SN: next(iter(gevonden))})))

    async def async_step_zendure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            adres = user_input[ADRES].strip().removeprefix("http://").strip("/")
            try:
                self._rapport = await Zendure(async_get_clientsession(self.hass), adres).rapport()
            except ZendureFout:
                fouten[ADRES] = "niet_bereikbaar"
            else:
                if self._al_gekoppeld(self._rapport.sn):
                    fouten[ADRES] = "al_gekoppeld"
                else:
                    self._k = {ADRES: adres, SN: self._rapport.sn}
                    return await self.async_step_batterij()
        return self.async_show_form(step_id="zendure", errors=fouten, last_step=False, data_schema=self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(ADRES): selector.TextSelector()}), user_input or self._oud))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        self._oud = {**sub.data, NAAM: sub.title}
        return await (self.async_step_marstek() if sub.data.get(MERK) == MARSTEK else self.async_step_zendure())

    async def async_step_batterij_marstek(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Zelfde vragen, met de uitleg voor een Marstek."""
        return await self.async_step_batterij(user_input)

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
                              **self._voor, **self._oud}
        marstek = self._k.get(MERK) == MARSTEK         # daar blijven de grenzen in de batterij staan: niet ruimer kiezen
        laden, ontladen = (r.max_laden or 2500, r.max_ontladen or 2500) if marstek else (5000, 5000)
        onder, boven = (min(50, r.onder), max(70, r.boven)) if marstek else (0, 100)
        return self.async_show_form(
            step_id="batterij_marstek" if marstek else "batterij", errors=fouten, last_step=True,
            description_placeholders={"model": r.model, "soc": f"{r.soc:.0f}"},
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Required(NAAM): selector.TextSelector(),
                vol.Required(INHOUD): _getal(0.5, 100, 0.01, "kWh"),
                vol.Required(LADEN): _getal(100, laden, 10, "W"),
                vol.Required(ONTLADEN): _getal(100, ontladen, 10, "W"),
                vol.Required(ONDER): _getal(onder, 50, 1, "%"),
                vol.Required(BOVEN): _getal(70, boven, 1, "%"),
            }), voor))
