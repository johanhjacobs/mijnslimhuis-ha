"""Zelf ingrijpen bij een slimme regel, vanaf de kiosk of de pagina Slimme regels."""
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.mijnslimhuis import ingrijpen, koppelen as K, vaatwasser as V
from custom_components.mijnslimhuis.koppelen import KoppelFout
from custom_components.mijnslimhuis.regelaar import Regelaar
from custom_components.mijnslimhuis.regels import Blokje, Prijs

from .test_slimme_regels import BOILER, huis  # noqa: F401
from .test_vaatwasser import START, Vaatwasser


@pytest.fixture
def blokken(monkeypatch):
    """Vaste dag: goedkoop over 2 tot 5 uur en over 20 tot 23 uur."""
    echt, begin = Regelaar.beeld, {}

    def beeld(self, uren):
        b = echt(self, uren)
        t0 = begin.setdefault("t", b.nu)
        uur = timedelta(hours=1)
        groen = (Blokje(t0 + 2 * uur, t0 + 5 * uur), Blokje(t0 + 20 * uur, t0 + 23 * uur))
        prijzen = tuple(Prijs(t0 + i * uur, t0 + (i + 1) * uur, 0.20 if any(g.loopt(t0 + i * uur) for g in groen) else 0.30, 0.1)
                        for i in range(-1, 40))
        from dataclasses import replace
        return replace(b, groen=groen, rood=(), verwacht=(), prijzen=prijzen)

    monkeypatch.setattr(Regelaar, "beeld", beeld)


def wat(huis, i=0):  # noqa: F811
    r = huis.regel(i)
    return [k["wat"] for k in ingrijpen.keuzes(r, huis.regelaar.beeld(r.uren))]


async def kies(huis, keuze):  # noqa: F811
    await ingrijpen.doe(huis.regelaar, huis.regel(), keuze)
    await huis.hass.async_block_till_done(wait_background_tasks=True)


async def test_dishwasher_later_not_or_now(blokken, huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    assert wat(huis) == []                              # niet klaargezet: niets te kiezen
    with pytest.raises(KoppelFout):
        await kies(huis, "start")
    await v.zet(remote="on")
    assert wat(huis) == ["start", "later", "niet"]
    uitleg = ingrijpen.keuzes(huis.regel(), huis.regelaar.beeld(3))[0]
    assert "Stroom kost nu 30 ct en" in uitleg["uitleg"] and uitleg["uitleg"].endswith("20 ct.") and uitleg["zeker"]
    eerst = huis.regel().besluit.tot
    await kies(huis, "later")
    assert huis.regel().besluit.tot == eerst + timedelta(hours=18)
    await huis.straks(150)                              # midden in het eerste blok
    assert not starts and huis.regel().besluit.reden == "wacht"
    await kies(huis, "niet")
    assert huis.regel().besluit.reden == "overgeslagen" and wat(huis) == ["start", "automatisch"]
    await huis.straks(5)
    assert not starts
    await kies(huis, "automatisch")                     # eerste blok loopt nog
    assert len(starts) == 1 and huis.regel().sla_over is None


async def test_skipping_is_only_for_this_load(blokken, huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    await huis.start(v.k)
    await v.zet(remote="on")
    await kies(huis, "niet")
    await v.zet(remote="off", deur="open")
    await v.zet(remote="on", deur="closed")
    assert huis.regel().besluit.reden == "wacht"
    await kies(huis, "start")
    assert len(starts) == 1


async def test_device_by_hand_ends_by_itself(blokken, huis):  # noqa: F811
    await huis.start({**BOILER, K.WANNEER: "alleen_groen"})
    await huis.straks()
    assert huis.regel().besluit.stand == "uit" and wat(huis) == ["aan", "niet"]
    await kies(huis, "aan")
    assert huis.regel().gezet == "aan" and wat(huis) == ["uit", "automatisch"]
    await kies(huis, "uit")
    assert huis.regel().gezet == "uit" and huis.regel().besluit.tekst.startswith("Zelf uitgezet, tot")
    await kies(huis, "automatisch")
    await kies(huis, "niet")
    await huis.straks(180)                              # goedkoop, maar deze keer overgeslagen
    assert huis.regel().gezet == "uit"
    await huis.straks(18 * 60)
    assert huis.regel().gezet == "aan"


async def test_only_watching_offers_nothing(blokken, huis):  # noqa: F811
    await huis.start(BOILER)
    huis.regel().meekijken = True
    assert wat(huis) == []


async def test_kiosk_may_do_this_and_only_at_home(blokken, huis, hass_ws_client, local_auth):  # noqa: F811
    hass = huis.hass
    await huis.start({**BOILER, K.WANNEER: "alleen_groen"})
    await huis.straks()
    admin = await hass_ws_client(hass)

    async def ws(client, **msg):
        await client.send_json_auto_id(msg)
        return await client.receive_json()

    await ws(admin, type="mijnslimhuis/kiosk/create", password="1234")
    user = next(u for u in await hass.auth.async_get_users() if u.name == "Kiosk")
    token = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(user, "http://x"))
    kiosk, doe = await hass_ws_client(hass, token), {"type": "mijnslimhuis/regel/doe", "regel": huis.regel().id}
    assert (await ws(kiosk, **doe, wat="aan"))["success"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert huis.regel().gezet == "aan"
    assert (await ws(kiosk, **doe, wat="start"))["error"]["message"] == "Dat kan nu niet meer"
    zelf = await ws(kiosk, type="call_service", domain="switch", service="turn_off", target={"entity_id": BOILER[K.ENTITEIT]})
    assert not zelf["success"]                          # rechtstreeks bedienen mag nog steeds niet
    await ws(admin, type="mijnslimhuis/kiosk/set", control=False)
    await hass.auth.async_update_user(user, local_only=False)
    assert (await ws(kiosk, **doe, wat="uit"))["error"]["code"] == "not_allowed"
    assert (await ws(admin, **doe, wat="uit"))["success"]


async def test_dishwasher_with_the_button(blokken, huis):  # noqa: F811
    v, starts = Vaatwasser(huis.hass), async_mock_service(huis.hass, V.HOME_CONNECT, START)
    v.stand(remote="on")
    await huis.start({**v.k, K.KLAARZETTEN: K.KNOPJE})
    assert wat(huis) == ["klaar", "start"]
    klaar = ingrijpen.keuzes(huis.regel(), huis.regelaar.beeld(3))[0]
    assert klaar["naam"] == "Zet klaar" and "Start vanzelf" in klaar["uitleg"] and not klaar["zeker"]
    await kies(huis, "klaar")
    assert wat(huis) == ["start", "later", "niet"] and not starts
    await kies(huis, "niet")                            # per ongeluk gedrukt
    assert wat(huis) == ["klaar", "start"]
    await kies(huis, "klaar")
    await kies(huis, "later")
    assert wat(huis) == ["start", "automatisch", "niet"]
    await kies(huis, "niet")
    assert huis.regel().sla_over is None
    await huis.straks(150)                              # midden in het goedkope blok
    klaar = ingrijpen.keuzes(huis.regel(), huis.regelaar.beeld(3))[0]
    assert klaar["zeker"].startswith("Stroom is nu goedkoop") and not starts
    await kies(huis, "klaar")
    assert len(starts) == 1
    await v.zet(toestand="run")
    assert wat(huis) == []
