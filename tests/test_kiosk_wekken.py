"""Het scherm van de kiosk wekken als er iets aanstaat of een bericht komt, zonder onnodige meldingen."""
from datetime import timedelta

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.mijnslimhuis.const import SIGNAL_BERICHT
from custom_components.mijnslimhuis.kiosk import WEKKER, _options

from .conftest import setup

AVOND, NACHT = "2026-12-25 20:00:00+01:00", "2026-12-26 03:00:00+01:00"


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

        async def verder(self, seconden, scherm=False):
            """Tijd vooruit; met `scherm` is de pagina al die tijd in beeld."""
            for _ in range(0, seconden, 10):
                freezer.tick(10)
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

        async def bericht(self):
            async_dispatcher_send(hass, SIGNAL_BERICHT, "vaatwasser", "Vaatwasser is begonnen", "Klaar om 05:00.")
            await hass.async_block_till_done()

    k = Kiosk()
    k.pushes = pushes
    hass.states.async_set("media_player.tv", "off")
    hass.states.async_set("sensor.bora", "3")
    await k.call("create", password="1234")
    res = await k.call("set", wake_tablet="notify.mobile_app_ipad",
                       wake_by=[{"entity": "media_player.tv"}, {"entity": "sensor.bora", "above": 50}])
    assert res["success"], res
    return k


async def test_wakes_only_when_asleep(hass, kiosk):
    await kiosk.verder(120)
    assert not kiosk.pushes
    hass.states.async_set("sensor.bora", "400")
    await hass.async_block_till_done()
    assert kiosk.geluid == ["none"]
    await kiosk.verder(900, scherm=True)                # zolang het scherm aan is niets sturen
    assert len(kiosk.pushes) == 1
    await kiosk.verder(50)                              # automatisch slot: binnen een minuut weer aan
    assert len(kiosk.pushes) == 2
    await kiosk.verder(10, scherm=True)
    hass.states.async_set("sensor.bora", "3")
    await kiosk.verder(1800)                            # alles uit: laten slapen
    assert len(kiosk.pushes) == 2


async def test_no_answer_means_fewer_tries(hass, kiosk):
    hass.states.async_set("media_player.tv", "on")
    await hass.async_block_till_done()
    await kiosk.verder(3 * 3600)
    assert 10 <= len(kiosk.pushes) <= 18


async def test_message_wakes_then_sounds(hass, kiosk):
    await kiosk.bericht()
    assert kiosk.geluid == ["none"]
    note = kiosk.wekker.async_teken(True)["note"]       # het scherm is aan: nu pas het geluid
    await hass.async_block_till_done()
    assert kiosk.geluid == ["none", "default"]
    assert (note["title"], note["text"]) == ("Vaatwasser is begonnen", "Klaar om 05:00.")
    await kiosk.verder(700)
    assert kiosk.wekker.async_teken(True)["note"] is None
    kiosk.wekker.async_options({**kiosk.wekker.o, "sound": False})
    await kiosk.bericht()
    assert len(kiosk.pushes) == 2


async def test_message_sounds_without_answer(hass, kiosk):
    await kiosk.bericht()
    await kiosk.verder(20)
    assert kiosk.geluid == ["none", "default"]


async def test_message_wakes_at_night_too(hass, kiosk, freezer):
    freezer.move_to(NACHT)
    await kiosk.bericht()
    await kiosk.verder(20)
    assert kiosk.geluid == ["none", "default"]


async def test_only_the_kiosk_reports(hass, kiosk):
    assert (await kiosk.call("alive", app=True))["error"]["code"] == "not_allowed"     # beheerder
    kiosk.wekker.async_teken(False)                     # browser elders
    assert not kiosk.wekker.in_beeld
    assert (await kiosk.call("set", enabled=False))["success"]
    hass.states.async_set("media_player.tv", "on")
    await kiosk.bericht()
    assert not kiosk.pushes


async def test_old_night_choice_is_dropped(hass, kiosk):
    """beta.8 kende een keuze om 's nachts niet te wekken; die mag niets meer doen."""
    assert "wake_night" not in _options({"wake_night": False})


@pytest.mark.parametrize(("entiteit", "aan", "uit"), [
    ("alarm_control_panel.huis", "armed_away", "disarmed"), ("alarm_control_panel.huis", "armed_night", "disarmed"),
    ("binary_sensor.alarm", "on", "off"), ("sensor.alarm", "Aan", "Uit")])
async def test_alarm_means_nothing_at_all(hass, kiosk, entiteit, aan, uit):
    assert (await kiosk.call("set", alarm=entiteit))["success"]
    hass.states.async_set(entiteit, aan)
    hass.states.async_set("media_player.tv", "on")
    await kiosk.bericht()
    await kiosk.verder(600)
    assert not kiosk.pushes
    assert kiosk.wekker.async_teken(True) == {"active": False, "quiet": True, "note": None}
    await kiosk.verder(60)
    hass.states.async_set(entiteit, uit)                # thuis: de tv staat aan, dus het scherm ook
    await kiosk.verder(20)
    assert kiosk.geluid == ["none"]
    assert kiosk.wekker.async_teken(True)["note"] is None


async def test_alarm_stops_the_pending_sound(hass, kiosk):
    await kiosk.call("set", alarm="binary_sensor.alarm")
    await kiosk.bericht()
    hass.states.async_set("binary_sensor.alarm", "on")
    await kiosk.verder(30)
    assert kiosk.geluid == ["none"]
