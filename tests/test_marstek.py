"""Een Marstek via ons kastje (ESPHome): koppelen, overnemen, herhalen, storingen en teruggeven, tegen een nagebootst kastje."""
from datetime import timedelta
from unittest.mock import patch

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mijnslimhuis import accusturing as S
from custom_components.mijnslimhuis.const import DOMAIN
from custom_components.mijnslimhuis.p1 import P1Sources
from custom_components.mijnslimhuis.zendure import ZendureFout

from .conftest import setup

MAC = "aa:bb:cc:dd:ee:ff"
MARSTEK = ConfigSubentryData(subentry_type=S.SUBENTRY, title="Marstek", unique_id=None, data={
    S.MERK: S.MARSTEK, S.ADRES: "", S.SN: MAC, S.INHOUD: 5.12, S.LADEN: 2500, S.ONTLADEN: 800, S.ONDER: 12, S.BOVEN: 100})


class Kastje:
    """Doet wat de firmware doet: grenzen bewaken en na 30 s zonder opdracht de batterij teruggeven."""

    def __init__(self, hass, nu):
        self.hass, self.nu, self.soc, self.w, self.eigen = hass, nu, 50, 0, 150
        self.stuurt, self.stuk, self.draad, self.om, self.kreeg = False, False, True, 0.0, []
        self.entry = MockConfigEntry(domain="esphome", title="Marstek kastje", unique_id=MAC, data={"device_name": "marstek-001"})
        self.entry.add_to_hass(hass)
        dev = dr.async_get(hass).async_get_or_create(config_entry_id=self.entry.entry_id, connections={(dr.CONNECTION_NETWORK_MAC, MAC)})
        self.device_id, reg, self.ids = dev.id, er.async_get(hass), {}
        for i, (soort, naam) in enumerate((
                ("sensor", "Laadtoestand"), ("sensor", "Regelvermogen"), ("sensor", "Gevraagd vermogen"), ("sensor", "Accu inhoud"),
                ("binary_sensor", "Mijn Slim Huis stuurt"), ("binary_sensor", "Verbinding"), ("number", "Ontladen tot"),
                ("number", "Laden tot"), ("number", "Max laadvermogen"), ("number", "Max ontlaadvermogen"))):
            self.ids[naam] = reg.async_get_or_create(soort, "esphome", f"{MAC}-{i}", config_entry=self.entry, device_id=dev.id,
                                                     original_name=naam, suggested_object_id=f"accu_{i}").entity_id

    def acties(self):
        self.hass.services.async_register("esphome", "marstek_001_marstek_vermogen", self._vermogen, vol.Schema({vol.Required("vermogen"): int}))
        self.hass.services.async_register("esphome", "marstek_001_marstek_teruggeven", self._terug)

    async def _vermogen(self, call):
        if self.stuk:
            raise HomeAssistantError("weg")
        w = max(-2500, min(800, call.data["vermogen"]))
        self.kreeg.append(call.data["vermogen"])
        self.w, self.stuurt, self.om = 0 if w > 0 and self.soc <= 12 else w, True, self.nu()

    async def _terug(self, call):
        if self.stuk:
            raise HomeAssistantError("weg")
        self.stuurt = False

    @property
    def levert(self):
        return self.w if self.stuurt else self.eigen

    def meld(self):
        if self.stuurt and self.nu() - self.om >= 30:
            self.stuurt = False
        for naam, st in {"Laadtoestand": self.soc, "Regelvermogen": self.levert, "Gevraagd vermogen": self.w if self.stuurt else 0,
                         "Accu inhoud": 5.12, "Mijn Slim Huis stuurt": "on" if self.stuurt else "off", "Verbinding": "on" if self.draad else "off",
                         "Ontladen tot": 12, "Laden tot": 100, "Max laadvermogen": 2500, "Max ontlaadvermogen": 800}.items():
            self.hass.states.async_set(self.ids[naam], "unavailable" if self.stuk else str(st))


class Huis:
    def __init__(self, hass, freezer):
        self.hass, self.freezer, self.klok, self.vraag, self.meter = hass, freezer, 0.0, 600, True
        self.kast = Kastje(hass, lambda: self.klok)

    async def start(self, accus=(MARSTEK,)):
        self.kast.acties()
        naar = {"target": {"entity_id": self.kast.ids["Max laadvermogen"]}, "data": {"value": 1}}
        await async_setup_component(self.hass, "automation", {"automation": [
            {"alias": "Laden", "triggers": [], "actions": [{"if": "{{ true }}", "then": [{"action": "number.set_value", **naar}]}]},
            {"alias": "Apparaat", "triggers": [], "actions": [{"action": "select.select_option", "target": {"device_id": self.kast.device_id},
                                                                "data": {"option": "AI"}}]},
            {"alias": "Bericht", "triggers": [], "actions": [
                {"condition": "state", "entity_id": self.kast.ids["Verbinding"], "state": "off"}, {"action": "notify.x", "data": {"message": "marstek"}}]},
            {"alias": "Zendure", "triggers": [], "actions": [{"action": "rest_command.zendure"}]}]})
        self.meet()
        self.entry = MockConfigEntry(domain=DOMAIN, title="Mijn Slim Huis", data={}, options={"smart_rules": True}, subentries_data=list(accus))
        self.entry.add_to_hass(self.hass)
        await setup(self.hass, self.entry)

    @property
    def sturing(self):
        return self.entry.runtime_data.accusturing

    def meet(self):
        self.kast.meld()
        if self.meter:
            net = self.vraag - self.kast.levert
            self.hass.states.async_set("sensor.p1_plus", str(max(0, net)), {"unit_of_measurement": "W"}, force_update=True)
            self.hass.states.async_set("sensor.p1_min", str(max(0, -net)), {"unit_of_measurement": "W"}, force_update=True)

    async def loop(self, seconden):
        for _ in range(0, seconden, 4):
            self.freezer.tick(timedelta(seconds=4))
            self.klok += 4
            self.meet()
            async_fire_time_changed(self.hass, dt_util.utcnow())
            await self.hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def huis(hass, admin, freezer):
    freezer.move_to("2026-12-27T10:00:00+01:00")
    h = Huis(hass, freezer)
    p1 = P1Sources("test", (), (), ("sensor.p1_plus",), ("sensor.p1_min",))
    with patch("custom_components.mijnslimhuis.hub.discover_p1", return_value=p1), \
            patch("custom_components.mijnslimhuis.accusturing.monotonic", lambda: h.klok), \
            patch("custom_components.mijnslimhuis.marstek.monotonic", lambda: h.klok):
        yield h
        h.meter = False


async def test_only_reads_until_taken_over(huis):
    await huis.start()
    await huis.loop(120)
    assert huis.sturing.stand == S.UIT and not huis.kast.kreeg and huis.sturing.laadniveau() == 50
    assert huis.sturing.toestand()["batterijen"][0] | {"snelheid": None} == {
        "naam": "Marstek", "bereikbaar": True, "laadniveau": 50, "vermogen": 150, "snelheid": None, "fase": None, "merk": "marstek"}


async def test_take_over_repeats_and_gives_back(huis):
    await huis.start()
    assert [a["naam"] for a in huis.sturing.automatiseringen()] == ["Apparaat", "Laden"]
    await huis.sturing.overnemen()
    assert huis.hass.states.get("automation.laden").state == "off" and huis.kast.kreeg == [0]
    await huis.loop(60)
    assert huis.sturing.stand == S.REGELT and huis.kast.levert == 550
    n = len(huis.kast.kreeg)
    await huis.loop(120)                               # niets verandert: wel herhalen, anders stopt het kastje
    assert huis.kast.stuurt and set(huis.kast.kreeg[n:]) == {550} and 8 <= len(huis.kast.kreeg) - n <= 16
    huis.vraag = -1200
    await huis.loop(240)                               # eerst een poos op een laag pitje, dan pas omdraaien
    assert huis.kast.levert == -1200
    await huis.sturing.teruggeven()
    assert not huis.kast.stuurt and huis.hass.states.get("automation.laden").state == "on"
    n = len(huis.kast.kreeg)
    await huis.loop(60)
    assert len(huis.kast.kreeg) == n and huis.sturing.stand == S.UIT


async def test_box_gone_lets_go_and_goes_on_after(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.kast.stuk = True
    await huis.loop(60)
    assert huis.sturing.stand == S.ACCU_WEG and not huis.kast.stuurt and not huis.sturing.toestand()["batterijen"][0]["bereikbaar"]
    huis.kast.stuk = False
    await huis.loop(120)
    assert huis.sturing.stand == S.REGELT and huis.kast.levert == 550
    huis.kast.draad = False                            # het kastje leeft, maar de kabel naar de batterij niet
    await huis.loop(20)
    assert huis.sturing.stand == S.ACCU_WEG


async def test_a_failed_take_over_changes_nothing(huis):
    await huis.start()
    with patch("custom_components.mijnslimhuis.marstek.Marstek._doe", side_effect=S.ZendureFout("nee")), pytest.raises(ZendureFout):
        await huis.sturing.overnemen()
    assert not huis.sturing.aan and huis.hass.states.get("automation.laden").state == "on"
    await huis.loop(60)
    assert not huis.kast.kreeg


async def test_empty_battery_is_not_someone_else(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    huis.kast.soc = 12
    await huis.loop(200)
    assert huis.sturing.stand == S.REGELT and huis.kast.levert == 0


async def test_stops_when_the_app_takes_over(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    for _ in range(40):
        huis.kast.stuurt = False
        await huis.loop(4)
        if huis.sturing.stand == S.ANDERS:
            break
    assert huis.sturing.stand == S.ANDERS and not huis.sturing.aan and not huis.kast.stuurt


async def test_reload_and_shutdown_let_go(huis):
    await huis.start()
    await huis.sturing.overnemen()
    await huis.loop(60)
    assert await huis.hass.config_entries.async_unload(huis.entry.entry_id) and not huis.kast.stuurt
    with patch.object(S.Store, "async_load", return_value={"aan": True, "uitgezet": []}):
        await huis.hass.config_entries.async_setup(huis.entry.entry_id)
    await huis.loop(120)
    assert huis.sturing.stand == S.REGELT and huis.kast.levert == 550
    await huis.hass.async_stop(force=True)
    assert not huis.kast.stuurt


async def test_link_a_marstek(huis):
    huis.kast.acties()
    await huis.start(accus=())
    start = huis.hass.config_entries.subentries

    async def kies():
        f = await start.async_init((huis.entry.entry_id, S.SUBENTRY), context={"source": "user"})
        return await start.async_configure(f["flow_id"], {"next_step_id": "marstek"})

    f = await kies()
    huis.kast.draad = False
    huis.kast.meld()
    f = await start.async_configure(f["flow_id"], {S.SN: MAC})
    assert f["errors"] == {S.SN: "kastje_zwijgt"}
    huis.kast.draad = True
    huis.kast.meld()
    f = await start.async_configure(f["flow_id"], {S.SN: MAC})
    assert f["step_id"] == "batterij_marstek"
    voor = {str(k): k.description["suggested_value"] for k in f["data_schema"].schema}
    assert voor == {S.NAAM: "Marstek Venus E", S.INHOUD: 5.12, S.LADEN: 2500, S.ONTLADEN: 800, S.ONDER: 12, S.BOVEN: 100}
    with pytest.raises(Exception, match="ontladen"):
        await start.async_configure(f["flow_id"], voor | {S.ONTLADEN: 2500})     # niet ruimer dan de batterij
    f = await start.async_configure(f["flow_id"], voor)
    await huis.hass.async_block_till_done()
    assert f["type"] is FlowResultType.CREATE_ENTRY and huis.sturing.batterijen[0].k[S.MERK] == S.MARSTEK and not huis.kast.kreeg
    assert (await start.async_configure((await kies())["flow_id"], {S.SN: MAC}))["errors"] == {S.SN: "al_gekoppeld"}
    for actie in ("vermogen", "teruggeven"):
        huis.hass.services.async_remove("esphome", f"marstek_001_marstek_{actie}")
    assert (await kies())["reason"] == "geen_kastje"   # oude firmware leest alleen uit
