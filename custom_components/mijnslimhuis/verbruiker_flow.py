"""Grootverbruiker toevoegen: een sjabloon kiezen en de eigen sensoren invullen. Alleen voor beheer."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.helpers import selector

from .verbruikers import (
    ANDERS, DOEL, ICOON, KLAAR_OM, LAADNIVEAU, NAAM, SJABLONEN, SOORT, STATUS, TEMPERATUUR, VANAF, VERMOGEN, WATER, WATERDOEL)

NAMEN = {s: s.capitalize() for s in SJABLONEN} | {ANDERS: "Apparaat"}
WARM = [selector.EntityFilterSelectorConfig(domain="sensor", device_class="temperature"),
        selector.EntityFilterSelectorConfig(domain=["climate", "water_heater"])]


def _entiteit(**filter_: Any) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(**filter_))


VELDEN: dict[str, Any] = {
    KLAAR_OM: _entiteit(domain="sensor"),
    TEMPERATUUR: _entiteit(filter=WARM),
    DOEL: _entiteit(filter=[selector.EntityFilterSelectorConfig(domain="sensor", device_class="temperature"),
                            selector.EntityFilterSelectorConfig(domain="number")]),
    WATER: _entiteit(filter=WARM),
    WATERDOEL: _entiteit(filter=[*WARM, selector.EntityFilterSelectorConfig(domain=["number", "input_number"])]),
    LAADNIVEAU: _entiteit(domain="sensor", device_class="battery"),
}


class VerbruikerFlow(ConfigSubentryFlow):
    def __init__(self) -> None:
        self._soort = ANDERS
        self._oud: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self.async_show_menu(step_id="user", menu_options=list(SJABLONEN))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        self._oud, self._soort = {**sub.data, NAAM: sub.title}, sub.data[SOORT]
        return await self.async_step_sensoren()

    async def async_step_sensoren(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        sjabloon, fouten = SJABLONEN[self._soort], {}
        if user_input is not None:
            naam = user_input[NAAM].strip()
            if not naam:
                fouten[NAAM] = "naam_leeg"
            elif not user_input.get(VERMOGEN) and not user_input.get(STATUS):
                fouten["base"] = "sensor_leeg"
            else:
                data = {SOORT: self._soort, **{v: w for v, w in user_input.items() if v != NAAM and w not in (None, "")}}
                if self.source == SOURCE_RECONFIGURE:
                    return self.async_update_and_abort(self._get_entry(), self._get_reconfigure_subentry(), title=naam, data=data)
                return self.async_create_entry(title=naam, data=data)
        velden: dict[Any, Any] = {vol.Required(NAAM): selector.TextSelector()}
        if self._soort == ANDERS:
            velden[vol.Optional(ICOON)] = selector.IconSelector()
        velden |= {
            vol.Optional(VERMOGEN): _entiteit(domain="sensor", device_class="power"),
            vol.Required(VANAF, default=sjabloon.vanaf): selector.NumberSelector(selector.NumberSelectorConfig(
                min=1, max=5000, step=1, unit_of_measurement="W", mode=selector.NumberSelectorMode.BOX)),
            vol.Optional(STATUS): _entiteit(domain=["sensor", "binary_sensor", "climate", "switch"]),
            **{vol.Optional(v): VELDEN[v] for v in sjabloon.velden},
        }
        return self.async_show_form(
            step_id="sensoren", errors=fouten, last_step=True, description_placeholders={"soort": NAMEN[self._soort]},
            data_schema=self.add_suggested_values_to_schema(vol.Schema(velden), user_input or self._oud or {NAAM: NAMEN[self._soort]}))


def _stap(soort: str) -> Any:
    async def stap(self: VerbruikerFlow, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        self._soort = soort
        return await self.async_step_sensoren()

    return stap


for _soort in SJABLONEN:                               # elke keuze in het menu heeft een eigen stap nodig
    setattr(VerbruikerFlow, f"async_step_{_soort}", _stap(_soort))
