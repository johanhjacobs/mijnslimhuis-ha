"""Slimme regels: de vaatwasser via Home Connect start één keer, in een groen blok, en alleen als hij klaargezet is."""
from dataclasses import replace
from datetime import timedelta

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
import pytest

from custom_components.mijnslimhuis import koppelen as K, vaatwasser as V

from .test_slimme_regels import _loop, huis  # noqa: F401

KORT = timedelta(minutes=20)
START = "start_selected_program"


class Vaatwasser:
    """Een nagemaakte vaatwasser met de entiteiten zoals Home Connect ze maakt."""

    def __init__(self, hass, programmas=("dishcare_dishwasher_program_eco_50",), ha_id="SIEMENS-1"):
        self.hass, self.e = hass, {}
        entry = MockConfigEntry(domain=V.HOME_CONNECT, title="Home Connect")
        entry.add_to_hass(hass)
        self.id = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(V.HOME_CONNECT, ha_id)}, name="Vaatwasser keuken").id
        for wat, domein in ((V.REMOTE_START, "binary_sensor"), (V.TOESTAND, "sensor"), (V.DEUR, "sensor"), (V.PROGRAMMA, "select")):
            self.e[wat] = er.async_get(hass).async_get_or_create(
                domein, V.HOME_CONNECT, f"{ha_id}-{wat}", config_entry=entry, device_id=self.id,
                capabilities={"options": list(programmas)} if domein == "select" else None).entity_id
        self.stand(remote="off", toestand="ready", deur="closed", programma=programmas[0])
        self.k = {K.SOORT: "vaatwasser", K.NAAM: "Vaatwasser", V.TOESTEL: self.id}

    def stand(self, **stand):
        """In de volgorde waarin je ze noemt: nieuwere Home Assistant-versies reageren op elke wijziging meteen."""
        namen = {"remote": V.REMOTE_START, "toestand": V.TOESTAND, "deur": V.DEUR, "programma": V.PROGRAMMA}
        for wat, waarde in stand.items():
            self.hass.states.async_set(self.e[namen[wat]], waarde)

    async def zet(self, **stand):
        self.stand(**stand)
        await self.hass.async_block_till_done(wait_background_tasks=True)


async def test_starts_once_in_a_green_block(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    await huis.alsof("gewoon")
    assert huis.regel().besluit.reden == "remote_uit"
    await v.zet(remote="on")
    assert huis.regel().besluit.reden == "wacht" and huis.regel().besluit.tekst.startswith("Klaargezet. Start")
    await huis.alsof("rood")
    assert not starts
    await huis.alsof("groen")
    assert [s.data for s in starts] == [{"device_id": v.id}]
    assert huis.regelaar.log[-1]["tekst"].startswith("Gestart. Stroom is nu goedkoop")
    await v.zet(toestand="run")
    assert huis.regel().besluit.reden == "bezig"
    await v.zet(toestand="finished")                   # Remote Start staat nog aan: dit is de schone vaat
    await huis.straks()
    assert len(starts) == 1 and huis.regel().besluit.reden == "remote_opnieuw"
    await v.zet(deur="open", remote="off")             # uitruimen, weer inruimen en opnieuw drukken
    await v.zet(deur="closed", toestand="ready", remote="on")
    assert len(starts) == 2


async def test_nothing_happens_when_not_ready_or_only_watching(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k, aan=False)
    await huis.alsof("groen")
    await v.zet(remote="on")
    await huis.straks()
    assert not starts and [x["tekst"].split(".")[0] for x in huis.regelaar.log] == ["Zou nu starten"]
    await v.zet(deur="open")
    huis.regelaar.zet_optie(huis.regel(), "meekijken", False)
    await huis.hass.async_block_till_done()
    assert not starts and huis.regel().besluit.reden == "deur_open"
    await v.zet(remote="unavailable", deur="closed")
    assert not starts and huis.regel().besluit.reden == "onbekend"
    await v.zet(remote="on")                           # weer bereikbaar: nog steeds klaargezet
    assert len(starts) == 1


async def test_permanent_remote_start_never_starts_by_itself(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    v.stand(remote="on")
    await huis.start(v.k)
    await huis.alsof("groen")
    assert not starts and huis.regel().besluit.reden == "remote_opnieuw"


async def test_does_not_start_when_green_is_almost_over(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    groen = next(g for g in huis.regelaar.beeld(3).groen if g.begin > huis.regelaar.beeld(3).nu)
    huis.freezer.move_to(groen.eind - KORT)
    await huis.tik()
    await v.zet(remote="on")
    assert not starts and huis.regel().besluit.reden == "wacht"


async def test_real_green_block_on_a_real_day(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    await v.zet(remote="on")
    b = huis.regelaar.beeld(3)
    groen = min(g.begin for g in b.groen if g.begin > b.nu)
    assert huis.regel().besluit.tot == groen and not starts
    huis.freezer.move_to(groen - KORT)
    await huis.tik()
    assert not starts
    huis.freezer.move_to(groen)
    await huis.tik()
    assert len(starts) == 1


async def test_retries_and_says_why(huis):  # noqa: F811
    async def stuk(_call):
        raise HomeAssistantError("SDK.Error.RemoteControlStartNotAllowed")

    v = Vaatwasser(huis.hass)
    huis.hass.services.async_register(V.HOME_CONNECT, START, stuk)
    await huis.start(v.k)
    await v.zet(remote="on")
    await huis.alsof("groen")
    await huis.straks()
    assert [x["soort"] for x in huis.regelaar.log] == ["fout"] and "NotAllowed" in huis.regel().fout
    starts = async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.straks()
    assert len(starts) == 1 and huis.regel().fout is None


async def test_older_home_assistant_and_start_now(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, "set_program_and_options")
    await huis.start(v.k)
    await huis.alsof("rood")
    uid = f"msh_regel_{huis.regel().id}_nu_starten"
    with pytest.raises(HomeAssistantError, match="Remote Start staat uit"):
        await huis.dienst("button", "press", uid)
    await v.zet(remote="on")
    await huis.dienst("button", "press", uid)
    assert [s.data for s in starts] == [
        {"device_id": v.id, "affects_to": "active_program", "program": "dishcare_dishwasher_program_eco_50"}]
    await huis.dienst("button", "press", f"msh_regel_{huis.regel().id}_testen")
    assert huis.regelaar.log[-1]["tekst"] == "Gezien: Remote Start aan, deur dicht, programma eco_50, niet bezig."
    assert len(starts) == 1


async def test_ready_survives_a_restart(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    await huis.alsof("gewoon")
    await v.zet(remote="on")
    await huis.hass.config_entries.async_reload(huis.entry.entry_id)
    await huis.hass.async_block_till_done()
    assert huis.regel().besluit.reden == "wacht" and not starts


async def test_coupling_is_two_screens(huis):  # noqa: F811
    await huis.start()
    assert (await _loop(huis, "vaatwasser"))["reason"] == "geen_home_connect"
    v, was = Vaatwasser(huis.hass), Vaatwasser(huis.hass, ("laundry_care_washer_program_cotton",), "SIEMENS-2")
    assert V.vaatwassers(huis.hass) == [v.id]
    res = await _loop(huis, "vaatwasser")
    veld = next(x for x in res["data_schema"].schema if x == V.TOESTEL)
    assert veld.description["suggested_value"] == v.id and was.id != v.id
    er.async_get(huis.hass).async_remove(was.e[V.REMOTE_START])
    flows = huis.hass.config_entries.subentries
    res = await flows.async_configure(res["flow_id"], {K.NAAM: "Vaatwasser", V.TOESTEL: was.id})
    assert res["errors"] == {V.TOESTEL: "geen_remote_start"}
    res = await flows.async_configure(res["flow_id"], {K.NAAM: "Vaatwasser", V.TOESTEL: v.id})
    assert res["step_id"] == "resultaat"
    res = await flows.async_configure(res["flow_id"], {K.RESULTAAT: "sensor.stekker_energie"})
    assert res["type"] == "create_entry" and dict(res["data"]) == {**v.k, K.RESULTAAT: "sensor.stekker_energie"}
    await huis.hass.async_block_till_done()
    assert huis.regel().meekijken and huis.eid("button", f"msh_regel_{huis.regel().id}_nu_starten")
    assert huis.regel().k.get(K.KLAARZETTEN) is None and huis.eid("switch", f"msh_regel_{huis.regel().id}_klaargezet") is None
    assert (await _loop(huis, "vaatwasser", {K.NAAM: "Nog een", V.TOESTEL: v.id}))["errors"] == {
        V.TOESTEL: "al_gekoppeld"}


async def test_message_when_it_really_runs(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await v.zet(remote="on")
    await huis.alsof("groen")
    berichten.clear()                                        # dat hij klaarstaat
    assert len(starts) == 1                                  # het startsein is gegeven, maar hij draait nog niet
    await v.zet(remote="off")
    await v.zet(toestand="run")
    await huis.straks()
    assert [m.data["title"] for m in berichten] == ["Vaatwasser is begonnen"]
    assert berichten[0].data["message"].startswith("Stroom is nu goedkoop, tot")
    await v.zet(toestand="finished")
    await v.zet(toestand="run")                              # zelf nog eens gestart: geen bericht
    assert len(berichten) == 1


async def test_message_when_it_does_not_start(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await v.zet(remote="on")
    berichten.clear()
    await huis.alsof("groen")
    for _ in range(8):
        await huis.straks()
    assert len(starts) == 1 and [m.data["title"] for m in berichten] == ["Vaatwasser is niet begonnen"]
    await v.zet(toestand="run")                              # toch nog
    assert [m.data["title"] for m in berichten][1:] == ["Vaatwasser is begonnen"]


async def test_message_after_errors_comes_once(huis):  # noqa: F811
    async def stuk(_call):
        raise HomeAssistantError("geen verbinding")

    v = Vaatwasser(huis.hass)
    huis.hass.services.async_register(V.HOME_CONNECT, START, stuk)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await v.zet(remote="on")
    berichten.clear()
    await huis.alsof("groen")
    for _ in range(3):
        await huis.straks()
    assert not berichten                                     # een hapering van even is geen bericht waard
    for _ in range(5):
        await huis.straks()
    assert len(berichten) == 1 and "geen verbinding" in berichten[0].data["message"]


async def test_choosing_a_phone_keeps_the_dishwasher_ready(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start(v.k)
    await huis.alsof("gewoon")
    await v.zet(remote="on")
    sub = next(iter(huis.entry.subentries.values()))
    res = await huis.entry.start_subentry_reconfigure_flow(huis.hass, sub.subentry_id)
    res = await huis.hass.config_entries.subentries.async_configure(res["flow_id"], {
        K.NAAM: "Vaatwasser", V.TOESTEL: v.id, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    res = await huis.hass.config_entries.subentries.async_configure(res["flow_id"], {})
    assert res["type"] == "abort" and res["reason"] == "reconfigure_successful"
    await huis.hass.async_block_till_done()
    assert huis.regel().besluit.reden == "wacht" and not huis.regel().meekijken
    berichten.clear()
    await huis.dienst("button", "press", f"msh_regel_{huis.regel().id}_testen")
    assert berichten[0].data["title"].startswith("Proefbericht")


async def test_message_with_the_start_time_when_ready(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await v.zet(deur="open", remote="on")
    assert not berichten                                     # pas als de deur dicht is
    await v.zet(deur="closed")
    b = huis.regelaar.beeld(3)
    start = min(g.begin for g in b.groen if g.begin > b.nu)
    assert [m.data["title"] for m in berichten] == ["Vaatwasser staat klaar"]
    assert berichten[0].data["message"] == f"Start {b.om(start)}, in het groene blok."
    await v.zet(remote="unavailable")                        # even weg, herladen: niet nog een keer
    await v.zet(remote="on")
    await huis.hass.config_entries.async_reload(huis.entry.entry_id)
    await huis.hass.async_block_till_done()
    await huis.straks()
    assert len(berichten) == 1 and huis.regel().besluit.reden == "wacht"
    await v.zet(remote="off")
    await v.zet(remote="on")                                 # opnieuw gedrukt: opnieuw een bevestiging
    assert len(berichten) == 2


async def test_message_when_the_start_time_becomes_known_or_changes(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    echt = huis.regelaar.beeld
    huis.regelaar.beeld = lambda uren: replace(echt(uren), groen=(), verwacht=())
    await v.zet(remote="on")
    assert "nog niet bekend" in berichten[0].data["message"]
    huis.regelaar.beeld = echt
    await huis.straks()
    assert len(berichten) == 1                               # eerst even aankijken
    await huis.straks()
    await huis.straks()
    assert [m.data["title"] for m in berichten] == ["Vaatwasser staat klaar", "Vaatwasser: nieuwe starttijd"]
    assert berichten[1].data["message"].startswith("Start ")


async def test_no_message_when_only_watching(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]}, aan=False)
    await v.zet(remote="on")
    await huis.straks()
    assert not berichten


async def test_message_when_no_longer_ready(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await huis.alsof("gewoon")
    await v.zet(remote="on")
    await v.zet(remote="off", deur="open")
    await huis.straks(2)
    await v.zet(remote="on", deur="closed")                  # snel weer klaargezet: alleen de bevestiging
    await huis.straks(6)
    assert [m.data["title"] for m in berichten] == ["Vaatwasser staat klaar"] * 2
    await v.zet(remote="off")
    for _ in range(8):
        await huis.straks()
    assert [m.data["title"] for m in berichten][2:] == ["Vaatwasser staat niet meer klaar"]
    berichten.clear()
    await v.zet(remote="on")
    await v.zet(remote="unavailable")
    for _ in range(20):
        await huis.straks()
    assert [m.data["title"] for m in berichten] == ["Vaatwasser staat klaar", "Vaatwasser is niet bereikbaar"]
    await v.zet(remote="on")
    assert [m.data["title"] for m in berichten][2:] == ["Vaatwasser staat klaar"]


async def test_no_lost_message_when_it_runs(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_telefoon")
    await huis.start({**v.k, K.BERICHT_NAAR: ["notify.mobile_app_telefoon"]})
    await huis.alsof("gewoon")
    await v.zet(remote="on")
    await v.zet(remote="off")                                # zelf op Start gedrukt
    await v.zet(toestand="run")
    await v.zet(toestand="finished")
    for _ in range(8):
        await huis.straks()
    assert not starts and [m.data["title"] for m in berichten] == ["Vaatwasser staat klaar"]


# ---- klaarzetten met de knop, Remote Start altijd aan ----

def _met_knop(huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    v.stand(remote="on")
    v.k[K.KLAARZETTEN] = K.KNOPJE
    return v, starts


async def _druk(huis, klaar=True):  # noqa: F811
    await huis.dienst("switch", "turn_on" if klaar else "turn_off", f"msh_regel_{huis.regel().id}_klaargezet")
    await huis.hass.async_block_till_done(wait_background_tasks=True)


async def test_button_starts_exactly_once(huis):  # noqa: F811
    v, starts = _met_knop(huis)
    await huis.start(v.k)
    await huis.alsof("groen")
    assert not starts and huis.regel().besluit.reden == "niet_klaargezet"
    await v.zet(remote="off", deur="open")              # deur open en dicht zegt hier niets
    await v.zet(remote="on", deur="closed")
    assert not starts
    await huis.alsof("rood")
    await _druk(huis)
    assert not starts and huis.regel().besluit.reden == "wacht"
    await huis.alsof("groen")
    assert len(starts) == 1 and not huis.regel().nieuwe_vaat
    await huis.straks()                                 # startsein gegeven, status nog niet binnen
    await v.zet(toestand="run")
    await v.zet(toestand="finished")
    await v.zet(remote="off", deur="open")
    await v.zet(remote="on", deur="closed", toestand="ready")
    await huis.alsof("rood")
    await huis.alsof("groen")
    assert len(starts) == 1 and huis.regel().besluit.reden == "niet_klaargezet"


async def test_button_can_be_undone(huis):  # noqa: F811
    v, starts = _met_knop(huis)
    await huis.start(v.k)
    await huis.alsof("rood")
    await _druk(huis)
    await _druk(huis, False)
    await huis.alsof("groen")
    assert not starts and huis.regel().besluit.reden == "niet_klaargezet"


async def test_button_ends_when_somebody_starts_it(huis):  # noqa: F811
    v, starts = _met_knop(huis)
    await huis.start(v.k)
    await huis.alsof("rood")
    await _druk(huis)
    await v.zet(toestand="run")
    assert not huis.regel().nieuwe_vaat
    with pytest.raises(HomeAssistantError, match="al bezig"):
        await _druk(huis)
    await v.zet(toestand="finished")
    await _druk(huis)                                   # sommige blijven op klaar staan: de druk telt
    assert huis.regel().nieuwe_vaat
    await _druk(huis, False)
    await v.zet(toestand="ready")
    await _druk(huis)
    await v.zet(toestand="finished")                    # beurt gemist terwijl Home Assistant weg was
    await huis.alsof("groen")
    assert not starts and not huis.regel().nieuwe_vaat


async def test_button_waits_for_the_door_and_says_so(huis):  # noqa: F811
    v, starts = _met_knop(huis)
    berichten = async_mock_service(huis.hass, "notify", "mobile_app_johan")
    v.k[K.BERICHT_NAAR] = ["notify.mobile_app_johan"]
    v.stand(deur="open")
    await huis.start(v.k)
    await _druk(huis)
    assert huis.regel().besluit.reden == "doe_deur_dicht" and not berichten
    await huis.straks(6)
    assert [b.data["title"] for b in berichten] == ["Vaatwasser kan zo niet starten"]
    await v.zet(deur="closed")
    assert berichten[-1].data["title"] == "Vaatwasser staat klaar" and len(berichten) == 2
    await v.zet(deur="open", remote="off")              # vergeten kopje: niets kwijt en geen nieuw bericht
    await v.zet(deur="closed", remote="on")
    assert huis.regel().besluit.reden == "wacht" and len(berichten) == 2
    await v.zet(remote="off")
    assert huis.regel().besluit.reden == "remote_moet_aan"
    await v.zet(remote="on")
    await huis.alsof("groen")
    assert len(starts) == 1


async def test_button_only_watching_is_one_turn(huis):  # noqa: F811
    v, starts = _met_knop(huis)
    await huis.start(v.k, aan=False)
    await huis.alsof("rood")
    await _druk(huis)
    await huis.alsof("groen")
    await huis.straks()
    assert not starts and not huis.regel().nieuwe_vaat
    assert [x["tekst"].split(".")[0] for x in huis.regelaar.log] == ["Klaargezet met de knop", "Zou nu starten"]


async def test_button_survives_restart_and_leaves_with_the_choice(huis):  # noqa: F811
    v, _ = _met_knop(huis)
    entry = await huis.start(v.k)
    await _druk(huis)
    entry = huis.regelaar.entry
    await huis.hass.config_entries.async_reload(entry.entry_id)
    await huis.hass.async_block_till_done(wait_background_tasks=True)
    assert huis.regel().nieuwe_vaat
    uid = f"msh_regel_{huis.regel().id}_klaargezet"
    assert er.async_get(huis.hass).async_get_entity_id("switch", "mijnslimhuis", uid)
    sub = next(iter(entry.subentries.values()))
    huis.hass.config_entries.async_update_subentry(entry, sub, data={k: w for k, w in sub.data.items() if k != K.KLAARZETTEN})
    await huis.hass.async_block_till_done(wait_background_tasks=True)
    assert not huis.regel().nieuwe_vaat and huis.regel().besluit.reden == "remote_opnieuw"
    assert er.async_get(huis.hass).async_get_entity_id("switch", "mijnslimhuis", uid) is None


async def test_choosing_the_button_with_reconfigure(huis):  # noqa: F811
    v = Vaatwasser(huis.hass)
    v.stand(remote="on")
    await huis.start(v.k)
    flows, sid = huis.hass.config_entries.subentries, huis.regel().id
    for manier, reden in ((K.KNOPJE, "niet_klaargezet"), (K.REMOTE, "remote_opnieuw")):
        res = await flows.async_init((huis.entry.entry_id, "slim_apparaat"), context={"source": "reconfigure", "subentry_id": sid})
        res = await flows.async_configure(res["flow_id"], {K.NAAM: "Vaatwasser", V.TOESTEL: v.id, K.KLAARZETTEN: manier})
        res = await flows.async_configure(res["flow_id"], {})
        assert res["reason"] == "reconfigure_successful"
        await huis.hass.async_block_till_done(wait_background_tasks=True)
        assert huis.regel().besluit.reden == reden and ("knop" in huis.regel().k.values()) == (manier == K.KNOPJE)
