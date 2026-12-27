"""Het scherm van de kiosk wekken met een actie, en berichten tonen, zonder onnodige meldingen."""
import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.mijnslimhuis.const import EVENT_BERICHT
from custom_components.mijnslimhuis.kiosk import WEKKER, _options

from .conftest import setup

AVOND = "2026-12-25 20:00:00+01:00"


@pytest.fixture
async def kiosk(hass, entry, admin, local_auth, hass_ws_client, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    hass.config_entries.async_update_entry(entry, options={"kiosk": True})
    await setup(hass, entry)
    client = await hass_ws_client(hass)                 # eerst inloggen, daarna pas de klok verzetten
    freezer.move_to(AVOND)
    pushes = async_mock_service(hass, "notify", "mobile_app_ipad")

    class Kiosk:
        async def call(self, what, **data):
            await client.send_json_auto_id({"type": f"mijnslimhuis/kiosk/{what}", **data})
            return await client.receive_json()

        async def verder(self, seconden, scherm=False, tv=False):
            """Tijd vooruit; met `scherm` is de pagina in beeld, met `tv` vraagt een automatisering steeds om het scherm."""
            for i in range(0, seconden, 10):
                freezer.tick(10)
                if tv and i % 30 == 0:
                    await self.actie("wekken")
                if scherm:
                    self.wekker.async_teken(True)
                async_fire_time_changed(hass)
                await hass.async_block_till_done()

        @property
        def wekker(self):
            return hass.data[WEKKER]

        @property
        def geluid(self):
            return [p.data["data"]["push"]["sound"] for p in self.pushes]

        async def actie(self, wat, **data):
            await hass.services.async_call("mijnslimhuis", f"kiosk_{wat}", data, blocking=True)
            await hass.async_block_till_done()

        async def regel(self):
            hass.bus.async_fire(EVENT_BERICHT, {"soort": "vaatwasser", "apparaat": "Vaatwasser",
                                                "titel": "Vaatwasser is begonnen", "tekst": "Klaar om 05:00."})
            await hass.async_block_till_done()

    k = Kiosk()
    k.pushes = pushes
    await k.call("create", password="1234")
    res = await k.call("set", wake_tablet="notify.mobile_app_ipad")
    assert res["success"], res
    return k


async def test_wakes_only_when_asleep(kiosk):
    await kiosk.verder(120)
    assert not kiosk.pushes
    await kiosk.actie("wekken")
    assert kiosk.geluid == ["none"]
    await kiosk.verder(900, scherm=True, tv=True)       # zolang het scherm aan is niets sturen
    assert len(kiosk.pushes) == 1
    await kiosk.verder(70, tv=True)                     # automatisch slot: binnen een minuut weer aan, zonder piepje
    assert kiosk.geluid == ["none", "none"]
    await kiosk.verder(60, tv=True)                     # stil hielp niet: een keer met geluid
    assert kiosk.geluid == ["none", "none", "none", "default"]
    await kiosk.verder(1800)                            # niemand vraagt er nog om: laten slapen
    assert len(kiosk.pushes) == 4


async def test_stays_on_while_asked(kiosk):
    """Zolang een automatisering vraagt (alarm uit), gaat het scherm na het automatisch slot binnen seconden weer aan."""
    await kiosk.verder(10, scherm=True)
    await kiosk.verder(60, scherm=True, tv=True)
    assert not kiosk.pushes
    assert kiosk.wekker.async_teken(True, "tik", "film")["keep"]
    await kiosk.actie("wekken")
    await kiosk.call("away")                            # een ander dan de kiosk telt niet
    assert kiosk.wekker.in_beeld
    kiosk.wekker.async_weg("stroom", 90)                # de pagina meldt zelf dat het scherm uitgaat
    assert not kiosk.wekker.in_beeld and not kiosk.pushes
    await kiosk.verder(10)
    assert kiosk.geluid == ["none"]
    await kiosk.verder(10, scherm=True)
    assert kiosk.wekker.waardoor == {"waardoor": "automatisering", "aanhouden": "stroom", "geladen": 90}
    await kiosk.verder(120, scherm=True)                # alarm aan: niemand vraagt meer, dus mag hij uit
    assert not kiosk.wekker.async_teken(True)["keep"]
    kiosk.wekker.async_weg()
    await kiosk.verder(600)
    assert len(kiosk.pushes) == 1
    assert (await kiosk.call("away"))["error"]["code"] == "not_allowed"


async def test_no_answer_means_fewer_tries(kiosk):
    await kiosk.verder(3 * 3600, tv=True)
    assert 10 <= len(kiosk.pushes) <= 18
    await kiosk.verder(200)                             # tv uit en weer aan: meteen opnieuw
    was = len(kiosk.pushes)
    await kiosk.actie("wekken")
    assert len(kiosk.pushes) == was + 1


async def test_message_wakes_then_page_sounds(kiosk):
    await kiosk.regel()
    note = kiosk.wekker.async_teken(True)["note"]       # het scherm is aan: de pagina toont het en speelt het geluid
    assert (note["title"], note["text"], note["kind"], note["sound"]) == ("Vaatwasser is begonnen", "Klaar om 05:00.", "vaatwasser", True)
    kiosk.wekker.async_geluid(True)
    await kiosk.verder(10, scherm=True)
    assert kiosk.geluid == ["none"]
    await kiosk.verder(60, scherm=True)
    assert kiosk.wekker.async_teken(True)["note"]["sound"] is False     # niet nog eens, een minuut later
    await kiosk.verder(700)
    assert kiosk.wekker.async_teken(True)["note"] is None


async def test_tablet_blocks_sound_then_push(hass, kiosk):
    kiosk.wekker.async_teken(True)
    await kiosk.regel()
    assert not kiosk.pushes                             # scherm was al aan
    kiosk.wekker.async_geluid(False)
    await hass.async_block_till_done()
    assert kiosk.geluid == ["default"] and kiosk.pushes[0].data["title"] == "Vaatwasser is begonnen"
    assert (await kiosk.call("get"))["result"]["sound_by"] == "melding"
    assert (await kiosk.call("sounded", page=True))["error"]["code"] == "not_allowed"
    assert kiosk.pushes[-1].data["data"]["push"]["interruption-level"] == "time-sensitive"
    # de pagina zegt ook vooraf of geluid mag, voor de beheerpagina
    kiosk.wekker.async_teken(True, "nee")
    assert (await kiosk.call("get"))["result"]["sound_may"] == "nee"


async def test_silent_wake_fails_then_beep(kiosk):
    await kiosk.regel()
    await kiosk.verder(20)
    assert kiosk.geluid == ["none", "default"]
    await kiosk.verder(10, scherm=True)
    assert (await kiosk.call("get"))["result"]["wake_result"] == {"seconds": 30, "sound": True}


async def test_automation_decides(kiosk):
    """Berichten uit: dan doet de slimme regel zelf niets op de kiosk, maar de actie wel."""
    await kiosk.call("set", notes=False)
    await kiosk.regel()
    await kiosk.verder(20)
    assert not kiosk.pushes and kiosk.wekker.async_teken(False)["note"] is None
    await kiosk.actie("bericht", titel="Was klaar", geluid=False)
    await kiosk.verder(20)
    assert kiosk.geluid == ["none"]
    await kiosk.actie("bericht", titel="Stil", wekken=False)
    await kiosk.verder(20)
    assert len(kiosk.pushes) == 1
    assert kiosk.wekker.async_teken(False)["note"]["title"] == "Stil"


async def test_actions_say_what_is_missing(kiosk):
    await kiosk.call("set", wake_tablet="")
    with pytest.raises(ServiceValidationError, match="welke tablet"):
        await kiosk.actie("wekken")
    await kiosk.call("set", enabled=False)
    with pytest.raises(ServiceValidationError, match="staat uit"):
        await kiosk.actie("bericht", titel="Hallo")


async def test_only_the_kiosk_reports(kiosk):
    assert (await kiosk.call("alive", app=True))["error"]["code"] == "not_allowed"     # beheerder
    kiosk.wekker.async_teken(False)                     # browser elders
    assert not kiosk.wekker.in_beeld


async def test_choices_of_older_betas_are_dropped():
    """beta.8 en beta.9 hadden apparaten, nacht en alarm op de pagina Kiosk; dat zijn nu eigen automatiseringen."""
    assert not {"wake_by", "wake_night", "alarm"} & set(_options({"wake_by": [], "wake_night": False, "alarm": "x.y"}))


async def test_page_hears_why_sending_failed(hass, kiosk):
    async def kapot(_call):
        raise ValueError("Geen verbinding")

    hass.services.async_register("notify", "mobile_app_ipad", kapot)
    await kiosk.actie("wekken")
    assert (await kiosk.call("get"))["result"]["wake_error"] == "Geen verbinding"


async def test_open_page_gets_message_at_once(hass, kiosk, hass_ws_client, freezer):
    """Alleen de kiosk zelf mag meeluisteren; die krijgt een bericht zonder op het volgende teken te wachten."""
    assert (await kiosk.call("notes"))["error"]["code"] == "not_allowed"
    user = next(u for u in await hass.auth.async_get_users() if u.name == "Kiosk")
    refresh = await hass.auth.async_create_refresh_token(user, "http://x")
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await client.send_json_auto_id({"type": "mijnslimhuis/kiosk/notes"})
    assert (await client.receive_json())["success"]
    await kiosk.call("try")
    assert (await client.receive_json())["event"]["title"] == "Proefbericht"


async def test_screen_sensor_remembers_why(hass, kiosk):
    """De sensor bewaart wanneer het scherm aan was en waardoor."""
    sensor = (await kiosk.call("get"))["result"]["screen"]

    def stand():
        st = hass.states.get(sensor)
        return st.state, st.attributes.get("waardoor"), st.attributes.get("bericht")

    kiosk.wekker.async_stop()                           # opnieuw starten, nu met de verzette klok
    kiosk.wekker.async_start()
    assert stand()[0] == "unknown"                      # net gestart: de tablet mag nog verbinden
    await kiosk.verder(120)
    assert stand() == ("off", None, None)
    await kiosk.regel()
    await kiosk.verder(10, scherm=True)
    assert stand() == ("on", "bericht", "Vaatwasser is begonnen")
    await kiosk.verder(60, scherm=True)
    assert stand()[0] == "on"
    await kiosk.verder(40)
    assert stand() == ("off", None, None)
    kiosk.wekker.async_teken(False)                     # een browser elders telt niet
    assert stand()[0] == "off"
    await kiosk.verder(10, scherm=True)                 # niemand vroeg erom: aangeraakt
    assert stand()[:2] == ("on", "hand")
    await kiosk.verder(40)
    await kiosk.actie("wekken")
    await kiosk.verder(10, scherm=True)
    assert stand()[:2] == ("on", "automatisering")
    await kiosk.verder(40)
    await kiosk.call("try")
    await kiosk.verder(10, scherm=True)
    assert stand()[:2] == ("on", "proefbericht")


async def test_keep_after_restart(kiosk):
    """Net na een herstart weet niemand nog of het scherm aan moet: dan verandert de pagina niets."""
    kiosk.wekker.gestart = dt_util.utcnow()
    assert kiosk.wekker.async_teken(True)["keep"] is None
    await kiosk.verder(160, scherm=True)
    assert kiosk.wekker.async_teken(True)["keep"] is False
    await kiosk.actie("wekken")
    assert kiosk.wekker.async_teken(True)["keep"] is True
