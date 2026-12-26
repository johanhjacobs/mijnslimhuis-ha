"""Het scherm van de kiosk wekken met een actie, en berichten tonen, zonder onnodige meldingen."""
import pytest
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.mijnslimhuis.const import EVENT_BERICHT
from custom_components.mijnslimhuis.kiosk import WEKKER, _options

from .conftest import setup

AVOND = "2026-12-25 20:00:00+01:00"


@pytest.fixture
async def kiosk(hass, entry, admin, local_auth, hass_ws_client, freezer):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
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
    assert kiosk.wekker.async_teken(True)["active"] is True
    await kiosk.verder(70, tv=True)                     # automatisch slot: binnen een minuut weer aan
    assert len(kiosk.pushes) == 2
    await kiosk.verder(1800)                            # niemand vraagt er nog om: laten slapen
    assert len(kiosk.pushes) == 2
    assert kiosk.wekker.async_teken(True)["active"] is False


async def test_no_answer_means_fewer_tries(kiosk):
    await kiosk.verder(3 * 3600, tv=True)
    assert 10 <= len(kiosk.pushes) <= 18
    await kiosk.verder(200)                             # tv uit en weer aan: meteen opnieuw
    was = len(kiosk.pushes)
    await kiosk.actie("wekken")
    assert len(kiosk.pushes) == was + 1


async def test_message_wakes_then_sounds(kiosk):
    await kiosk.regel()
    assert kiosk.geluid == ["none"]
    note = kiosk.wekker.async_teken(True)["note"]       # het scherm is aan: nu pas het geluid
    await kiosk.verder(10, scherm=True)
    assert kiosk.geluid == ["none", "default"]
    assert (note["title"], note["text"], note["kind"]) == ("Vaatwasser is begonnen", "Klaar om 05:00.", "vaatwasser")
    await kiosk.verder(700)
    assert kiosk.wekker.async_teken(True)["note"] is None


async def test_message_sounds_without_answer(kiosk):
    await kiosk.regel()
    await kiosk.verder(20)
    assert kiosk.geluid == ["none", "default"]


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
