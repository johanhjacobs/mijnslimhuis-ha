"""Slim apparaat koppelen: de knop "Slim apparaat toevoegen" op de pagina van de integratie (alleen voor beheer).

Hooguit drie korte schermen: 1. wat voor apparaat en welke entiteit, 2. welke stand hoort bij aan en uit (hangt af van
de entiteit), 3. de sensor die het resultaat laat zien en andere extra's. Alles is later te wijzigen met "Opnieuw instellen".
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.const import UnitOfPower
from homeassistant.helpers import selector

from . import regels
from .const import CONF_DYNAMIC_PRICE, CONF_SMART_RULES
from .koppelen import (
    AAN_UIT, ACTIES_IN, ACTIES_UIT, ALLEEN_ALS, BERICHT_NAAR, DEELT, DOEL, DOEL_GEWOON, ENTITEIT, EXTRA, EXTRA_WAARDE,
    GEMETEN, GETAL, GRADEN_HOGER, GRADEN_LAGER, HOOGSTE, INGESTELD, KEUZE, KLAARZETTEN, KNOP, KNOPJE, LAAGSTE, NAAM, PANELEN_MANIER,
    REMOTE, RESULTAAT, RESULTAAT_WAARDE, SOORT, TERUG_KNOP, TOESTEL, VERMOGEN, VERWARMING, WAARDE_IN, WAARDE_UIT, WANNEER, WARM, domein,
    grenzen, resultaat, voorstel, waarde_nu, warmtepomp, weergavenaam, zelfde,
)
from .vaatwasser import HOME_CONNECT, NODIG, entiteiten, vaatwassers

EIGEN_ACTIES = "eigen_acties"                          # alleen een vinkje in het scherm, wordt niet bewaard
NAMEN = {
    regels.BOILER: "Boiler", regels.AUTO: "Laadpaal", regels.APPARAAT: "Apparaat", regels.WARMTE: VERWARMING,
    regels.ZON: "Zonnepanelen", regels.BATTERIJ: "Thuisbatterij", regels.SEINTJE: "Seintje op de telefoon",
    regels.VAATWASSER: "Vaatwasser",
}
SCHAKELBAAR = [*AAN_UIT, *KEUZE, *GETAL, *KNOP]
SENSOR_ALS = ["binary_sensor", "input_boolean", "switch", "device_tracker"]
BEKENDE_LAADSTAND = ("to_full", "manual")              # HomeWizard, Zendure: alvast invullen


def _kies(opties: list[str], sleutel: str | None = None) -> selector.SelectSelector:
    if sleutel is None:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=opties, mode=selector.SelectSelectorMode.DROPDOWN))
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=opties, translation_key=sleutel, mode=selector.SelectSelectorMode.LIST))


def _entiteit(domeinen: list[str], **extra: Any) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domeinen, **extra))


def _getal(laag: float, hoog: float, stap: float | str, eenheid: str | None) -> selector.NumberSelector:
    config = selector.NumberSelectorConfig(min=laag, max=hoog, step=stap, mode=selector.NumberSelectorMode.BOX)
    if eenheid:
        config["unit_of_measurement"] = eenheid
    return selector.NumberSelector(config)


class SlimApparaatFlow(ConfigSubentryFlow):
    def __init__(self) -> None:
        self._k: dict[str, Any] = {}                   # wat er tot nu toe is ingevuld
        self._oud: dict[str, Any] = {}                 # bij opnieuw instellen: de huidige koppeling

    # ---- begin ----
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        # de knop zelf is niet te verbergen: Home Assistant onthoudt tot een herstart wat een integratie kan
        if not self._get_entry().options.get(CONF_SMART_RULES):
            return self.async_abort(reason="staat_uit")
        if not self._get_entry().options.get(CONF_DYNAMIC_PRICE):
            return self.async_abort(reason="geen_prijzen")
        return self.async_show_menu(step_id="user", menu_options=list(regels.SOORTEN))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._get_entry().options.get(CONF_SMART_RULES):
            return self.async_abort(reason="staat_uit")
        self._oud = dict(self._get_reconfigure_subentry().data)
        return await getattr(self, f"async_step_{self._oud[SOORT]}")()

    async def async_step_boiler(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.BOILER, user_input)

    async def async_step_auto(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.AUTO, user_input)

    async def async_step_apparaat(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.APPARAAT, user_input)

    async def async_step_vaatwasser(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._oud and not self.hass.config_entries.async_entries(HOME_CONNECT):
            return self.async_abort(reason="geen_home_connect")
        return await self._wat(regels.VAATWASSER, user_input)

    async def async_step_warmte(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.WARMTE, user_input)

    async def async_step_zon(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.ZON, user_input)

    async def async_step_batterij(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.BATTERIJ, user_input)

    async def async_step_seintje(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._wat(regels.SEINTJE, user_input)

    # ---- scherm 1: wat is het? ----
    async def _wat(self, soort: str, invoer: dict[str, Any] | None) -> SubentryFlowResult:
        fouten: dict[str, str] = {}
        if invoer is not None:
            fouten = self._fout_wat(soort, invoer)
            if not fouten:
                eigen = invoer.pop(EIGEN_ACTIES, False)
                self._k = {SOORT: soort, **invoer, NAAM: invoer[NAAM].strip()}
                if not self._k.get(BERICHT_NAAR):
                    self._k.pop(BERICHT_NAAR, None)
                if self._k.get(KLAARZETTEN) == REMOTE:     # de gewone manier staat er niet bij, zoals bij oudere koppelingen
                    self._k.pop(KLAARZETTEN)
                if soort == regels.SEINTJE:
                    return self._klaar()
                if soort == regels.VAATWASSER:
                    return await self.async_step_resultaat()
                if soort == regels.WARMTE:
                    if domein(self._k[ENTITEIT]) == "climate":
                        return await self.async_step_warmte_thermostaat()
                    return await self.async_step_warmte_graden()
                if eigen:
                    self._k.pop(ENTITEIT, None)
                    return await self.async_step_acties()
                return await self.async_step_knop() if domein(self._k[ENTITEIT]) in KNOP else await self.async_step_stand()
        voor = invoer or {**self._oud, EIGEN_ACTIES: ACTIES_IN in self._oud}
        return self.async_show_form(
            step_id=soort, errors=fouten, last_step=soort == regels.SEINTJE,
            data_schema=self.add_suggested_values_to_schema(self._schema_wat(soort), voor))

    def _schema_wat(self, soort: str) -> vol.Schema:
        velden: dict[Any, Any] = {vol.Required(NAAM, default=NAMEN[soort]): selector.TextSelector()}
        if soort in regels.VERBRUIKERS:
            velden[vol.Required(WANNEER, default=regels.ALLEEN_GROEN if soort == regels.AUTO else regels.BEHALVE_ROOD)] = (
                _kies([regels.BEHALVE_ROOD, regels.ALLEEN_GROEN], "slim_wanneer"))
        elif soort == regels.ZON:
            velden[vol.Required(PANELEN_MANIER, default=regels.BEGRENZEN)] = (
                _kies([regels.BEGRENZEN, regels.UITZETTEN], "slim_manier"))
        elif soort == regels.WARMTE:
            velden[vol.Required(ENTITEIT)] = _entiteit([*WARM, *GETAL])
            return vol.Schema(velden)
        elif soort == regels.VAATWASSER:
            gevonden = vaatwassers(self.hass)          # is er maar één, dan staat hij al ingevuld
            velden[vol.Required(TOESTEL, description={"suggested_value": gevonden[0] if len(gevonden) == 1 else None})] = (
                selector.DeviceSelector(selector.DeviceSelectorConfig(integration=HOME_CONNECT)))
            velden[vol.Required(KLAARZETTEN, default=REMOTE)] = _kies([REMOTE, KNOPJE], "slim_klaarzetten")
            velden[vol.Optional(BERICHT_NAAR)] = self._kies_telefoons()
            return vol.Schema(velden)
        elif soort == regels.SEINTJE:
            velden[vol.Required(BERICHT_NAAR)] = self._kies_telefoons()
            return vol.Schema(velden)
        velden[vol.Optional(ENTITEIT)] = _entiteit(SCHAKELBAAR)
        velden[vol.Optional(EIGEN_ACTIES, default=False)] = selector.BooleanSelector()
        return vol.Schema(velden)

    def _kies_telefoons(self) -> selector.SelectSelector:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=self._telefoons(), multiple=True, mode=selector.SelectSelectorMode.DROPDOWN))

    def _telefoons(self) -> list[selector.SelectOptionDict]:
        """Telefoons met de app van Home Assistant eerst, dan de rest waar een bericht heen kan."""
        diensten = [f"notify.{d}" for d in self.hass.services.async_services_for_domain("notify")
                    if d not in ("send_message", "persistent_notification", "notify")]
        entiteiten = [s.entity_id for s in self.hass.states.async_all("notify")]
        alles = [*diensten, *entiteiten, *self._oud.get(BERICHT_NAAR, [])]
        return [selector.SelectOptionDict(value=d, label=self._telefoon_naam(d))
                for d in sorted(dict.fromkeys(alles), key=lambda d: ("mobile_app" not in d, d))]

    def _telefoon_naam(self, doel: str) -> str:
        if (st := self.hass.states.get(doel)) is not None:
            return st.name
        kaal = doel.removeprefix("notify.")
        return kaal.removeprefix("mobile_app_").replace("_", " ") + (" (telefoon)" if "mobile_app" in kaal else "")

    def _fout_wat(self, soort: str, invoer: dict[str, Any]) -> dict[str, str]:
        if not invoer[NAAM].strip():
            return {NAAM: "naam_leeg"}
        if soort == regels.SEINTJE:
            return {} if invoer[BERICHT_NAAR] else {BERICHT_NAAR: "telefoon_leeg"}
        if soort == regels.VAATWASSER:
            if any(wat not in entiteiten(self.hass, invoer[TOESTEL]) for wat in NODIG):
                return {TOESTEL: "geen_remote_start"}
            return {TOESTEL: "al_gekoppeld"} if self._al_gekoppeld(invoer[TOESTEL], TOESTEL) else {}
        if invoer.get(EIGEN_ACTIES):
            return {}
        entiteit = invoer.get(ENTITEIT)
        if not entiteit:
            return {ENTITEIT: "entiteit_leeg"}
        if self.hass.states.get(entiteit) is None:
            return {ENTITEIT: "entiteit_weg"}
        return {ENTITEIT: "al_gekoppeld"} if self._al_gekoppeld(entiteit, ENTITEIT, EXTRA) else {}

    def _al_gekoppeld(self, wat: str, *velden: str) -> bool:
        zelf = self._get_reconfigure_subentry().subentry_id if self.source == SOURCE_RECONFIGURE else None
        return any(sid != zelf and wat in [sub.data.get(v) for v in velden]
                   for sid, sub in self._get_entry().subentries.items())

    # ---- scherm 2 bij verwarming en warm water ----
    async def async_step_warmte_thermostaat(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Aan een thermostaat draait de bewoner zelf, dus daar gaan we iets boven of onder zitten."""
        fouten: dict[str, str] = {}
        if user_input is not None:
            if user_input[GRADEN_HOGER] or user_input[GRADEN_LAGER]:
                self._k |= user_input
                return await self.async_step_resultaat()
            fouten[GRADEN_HOGER] = "graden_nul"
        return self.async_show_form(
            step_id="warmte_thermostaat", errors=fouten, last_step=False,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Required(GRADEN_HOGER, default=0.5): _getal(0, 5, 0.1, "°C"),
                vol.Required(GRADEN_LAGER, default=0.5): _getal(0, 5, 0.1, "°C"),
            }), user_input or self._oud))

    async def async_step_warmte_graden(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Drie losse temperaturen. De bewoner kan ze later zelf wijzigen, binnen de grenzen van de beheerder."""
        entiteit, fouten = self._k[ENTITEIT], {}
        if user_input is not None:
            laag, hoog = grenzen(self.hass, {ENTITEIT: entiteit, **user_input})
            fouten = {v: "buiten_grens" for v in DOEL.values() if not laag <= user_input[v] <= hoog}
            if not fouten:
                self._k |= user_input
                return await self.async_step_resultaat()
        laag, hoog = grenzen(self.hass, {ENTITEIT: entiteit})
        veld = _getal(laag, hoog, 0.5, "°C")
        return self.async_show_form(
            step_id="warmte_graden", errors=fouten, last_step=False,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                **{vol.Required(v): veld for v in DOEL.values()}, vol.Optional(LAAGSTE): veld, vol.Optional(HOOGSTE): veld,
            }), user_input or self._graden_nu(entiteit)),
            description_placeholders={"laag": f"{laag:g}", "hoog": f"{hoog:g}"})

    def _graden_nu(self, entiteit: str) -> dict[str, Any]:
        """Wat er nu ingevuld is, ook als de bewoner het op het dashboard veranderde."""
        if self._oud.get(ENTITEIT) != entiteit:
            return {DOEL_GEWOON: waarde_nu(self.hass, entiteit)}
        regelaar = self._get_entry().runtime_data.regelaar
        r = regelaar.regels.get(self._get_reconfigure_subentry().subentry_id) if regelaar else None
        return r.nu if r else self._oud

    # ---- scherm 2: welke stand hoort bij aan en uit? ----
    async def async_step_stand(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Schakelaar, keuzelijst of getal. Verbruikers krijgen een stand voor aan en uit; panelen en batterij alleen
        de stand voor het ingrijpen, want daarna gaan ze terug naar hoe het stond."""
        entiteit = self._k[ENTITEIT]
        verbruiker = self._k[SOORT] in regels.VERBRUIKERS
        stap = f"stand_{'verbruiker' if verbruiker else self._k[SOORT]}"
        fouten: dict[str, str] = {}
        if user_input is not None:
            if verbruiker and zelfde(user_input[WAARDE_IN], user_input[WAARDE_UIT]):
                fouten[WAARDE_UIT] = "zelfde_stand"
            elif user_input.get(EXTRA) and user_input.get(EXTRA_WAARDE) is None:
                fouten[EXTRA_WAARDE] = "extra_leeg"
            elif user_input.get(EXTRA) and user_input[EXTRA] == entiteit:
                fouten[EXTRA] = "extra_zelfde"
            else:
                if not user_input.get(EXTRA):
                    user_input.pop(EXTRA_WAARDE, None)
                self._k |= user_input
                return await self._verder()
        kiezer, aan, uit = self._waarden(entiteit)
        velden: dict[Any, Any] = {vol.Required(WAARDE_IN, description={"suggested_value": aan}): kiezer}
        if verbruiker:
            velden[vol.Required(WAARDE_UIT, description={"suggested_value": uit})] = kiezer
        elif self._k[SOORT] == regels.BATTERIJ:
            velden[vol.Optional(EXTRA)] = _entiteit(list(GETAL))
            velden[vol.Optional(EXTRA_WAARDE)] = _getal(-30000, 30000, "any", None)
        zelfde_als_eerst = self._oud.get(ENTITEIT) == entiteit
        voor = user_input or (self._oud if zelfde_als_eerst else {})
        st = self.hass.states.get(entiteit)
        return self.async_show_form(
            step_id=stap, errors=fouten, last_step=False,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(velden), voor),
            description_placeholders={"apparaat": st.name if st else entiteit, "nu": self._nu(st)})

    async_step_stand_verbruiker = async_step_stand
    async_step_stand_zon = async_step_stand
    async_step_stand_batterij = async_step_stand

    @staticmethod
    def _nu(st: Any) -> str:
        return {"on": "aan", "off": "uit"}.get(st.state, st.state) if st else "onbekend"

    def _waarden(self, entiteit: str) -> tuple[selector.Selector, Any, Any]:
        """Invoerveld met alleen wat dit apparaat kent, en ons voorstel voor aan en uit."""
        d, st = domein(entiteit), self.hass.states.get(entiteit)
        attrs = st.attributes if st else {}
        zon = self._k[SOORT] == regels.ZON
        if d in AAN_UIT:
            # een schakelaar bij panelen is meestal "omvormer aan", dus ingrijpen is dan uit
            return _kies(["on", "off"], "slim_aan_uit"), "off" if zon else "on", "off"
        if d in KEUZE:
            opties = list(attrs.get("options", []))
            bekend = next((o for o in BEKENDE_LAADSTAND if o in opties), None)
            return _kies(opties), bekend if self._k[SOORT] == regels.BATTERIJ else None, None
        return (_getal(attrs.get("min", 0), attrs.get("max", 100), attrs.get("step", "any"), attrs.get("unit_of_measurement")),
                0 if zon and attrs.get("min", 0) <= 0 else None, None)

    async def async_step_knop(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Een knop, script of scène zet iets in gang; er is er nog een nodig om terug te gaan."""
        entiteit = self._k[ENTITEIT]
        fouten: dict[str, str] = {}
        if user_input is not None:
            if user_input[TERUG_KNOP] == entiteit:
                fouten[TERUG_KNOP] = "zelfde_knop"
            else:
                self._k |= user_input
                return await self._verder()
        st = self.hass.states.get(entiteit)
        return self.async_show_form(
            step_id="knop", errors=fouten, last_step=False,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(TERUG_KNOP): _entiteit(list(KNOP))}), user_input or self._oud),
            description_placeholders={"apparaat": st.name if st else entiteit})

    async def async_step_acties(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Voor alles wat niet met één entiteit gaat: dezelfde actiebouwer als bij automatiseringen."""
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = {v: "acties_leeg" for v in (ACTIES_IN, ACTIES_UIT) if not user_input.get(v)}
            if not fouten:
                self._k |= user_input
                return await self._verder()
        return self.async_show_form(
            step_id="acties", errors=fouten, last_step=False,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Required(ACTIES_IN): selector.ActionSelector(), vol.Required(ACTIES_UIT): selector.ActionSelector(),
            }), user_input or self._oud))

    async def _verder(self) -> SubentryFlowResult:
        return await (self.async_step_meer() if self._k[SOORT] in regels.VERBRUIKERS else self.async_step_resultaat())

    # ---- laatste scherm: het resultaat, en bij verbruikers wat extra's; mag leeg blijven ----
    async def async_step_meer(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self._k |= {v: w for v, w in user_input.items() if w} | {RESULTAAT: user_input.get(RESULTAAT)}
            return await self._na_resultaat()
        velden: dict[Any, Any] = {**self._veld_resultaat(), vol.Optional(ALLEEN_ALS): _entiteit(SENSOR_ALS)}
        if self._k[WANNEER] == regels.ALLEEN_GROEN:
            velden[vol.Optional(VERMOGEN)] = _getal(0, 25000, 10, UnitOfPower.WATT)
        stap = "meer_groen" if self._k[WANNEER] == regels.ALLEEN_GROEN else "meer"
        return self.async_show_form(step_id=stap, last_step=True, data_schema=self.add_suggested_values_to_schema(
            vol.Schema(velden), {**self._oud, RESULTAAT: self._resultaat_nu()}))

    async_step_meer_groen = async_step_meer

    async def async_step_resultaat(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            self._k[RESULTAAT] = user_input.get(RESULTAAT)
            if user_input.get(DEELT) is False:
                self._k[DEELT] = False
            return await self._na_resultaat()
        velden = self._veld_resultaat()
        zelf = self._get_reconfigure_subentry().subentry_id if self.source == SOURCE_RECONFIGURE else None
        andere = [dict(sub.data) for sid, sub in self._get_entry().subentries.items() if sid != zelf and SOORT in sub.data]
        if warmtepomp(self.hass, self._k, andere):     # verwarming, en het warme water komt van een warmtepomp
            velden[vol.Required(DEELT, default=self._oud.get(DEELT, True))] = selector.BooleanSelector()
        return self.async_show_form(step_id="resultaat", last_step=True, data_schema=self.add_suggested_values_to_schema(
            vol.Schema(velden), {RESULTAAT: self._resultaat_nu()}))

    async def _na_resultaat(self) -> SubentryFlowResult:
        return await self.async_step_resultaat_waarde() if domein(self._k[RESULTAAT]) in WARM else self._klaar()

    async def async_step_resultaat_waarde(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Een thermostaat heeft twee temperaturen; welke is het resultaat?"""
        if user_input is not None:
            self._k |= user_input
            return self._klaar()
        return self.async_show_form(step_id="resultaat_waarde", last_step=True, data_schema=vol.Schema({
            vol.Required(RESULTAAT_WAARDE, default=self._oud.get(RESULTAAT_WAARDE, GEMETEN)): _kies(
                [GEMETEN, INGESTELD], "slim_temperatuur")}))

    @staticmethod
    def _veld_resultaat() -> dict[Any, Any]:
        return {vol.Optional(RESULTAAT): _entiteit(["sensor", "binary_sensor", *WARM])}

    def _resultaat_nu(self) -> str | None:
        """Wat er al gekozen was, en bij een nieuw of ander apparaat ons voorstel."""
        zelfde_apparaat = self._oud and all(self._oud.get(v) == self._k.get(v) for v in (ENTITEIT, TOESTEL))
        return resultaat(self.hass, self._oud) if zelfde_apparaat else voorstel(self.hass, self._k)

    # ---- opslaan ----
    def _klaar(self) -> SubentryFlowResult:
        titel = weergavenaam(self._k, self._k[NAAM])
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_and_abort(
                self._get_entry(), self._get_reconfigure_subentry(), title=titel, data=self._k)
        return self.async_create_entry(title=titel, data=self._k)
