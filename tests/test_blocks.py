"""Groene en rode blokken: dezelfde uitkomst als de simulatie, eenmaal gekozen blijft staan, entiteiten en kaart."""
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import pytest

from custom_components.mijnslimhuis.blokken import GROEN, KWARTIER, ROOD, Planner, eenheden
from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL

from .conftest import setup
from .test_prices import CATALOG, _entry, _nordpool

UTC = timezone.utc
ZONE = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2026, 12, 13, 0, 0, tzinfo=ZONE)   # middernacht lokaal
ECHT = json.loads(gzip.decompress((Path(__file__).parent / "data" / "blokken-strategie-15.json.gz").read_bytes()))
VANAF = int(datetime.fromisoformat(ECHT["vanaf"]).timestamp()) // KWARTIER


def _h(n: float) -> datetime:
    return T0 + timedelta(hours=n)


def _dagen() -> dict[date, dict[int, int]]:
    out: dict[date, dict[int, int]] = {}
    for i, p in enumerate(ECHT["prijzen"]):
        q = VANAF + i
        out.setdefault(datetime.fromtimestamp(q * KWARTIER, ZONE).date(), {})[q] = eenheden(p / 1000)
    return out


DAGEN = _dagen()


def _tekst(q: int) -> str:
    return datetime.fromtimestamp(q * KWARTIER, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _herstart(p: Planner, uren: int, per_uur: bool) -> Planner:
    nieuw = Planner(uren, per_uur, ZONE)
    nieuw.lees(json.loads(json.dumps(p.naar_dict())))
    return nieuw


@pytest.mark.parametrize("uren", [1, 2, 3, 4])
@pytest.mark.parametrize("afrekening", ["uur", "kwartier"])
def test_same_blocks_as_the_simulation_and_never_changed(afrekening, uren):
    """15 maanden echte prijzen, elke dag met alleen wat dan bekend is en met een herstart ertussen."""
    p, alles, dagen = Planner(uren, afrekening == "uur", ZONE), {}, sorted(DAGEN)
    for vandaag, morgen in zip(dagen, dagen[1:]):
        p.stap(vandaag, {vandaag: DAGEN[vandaag], morgen: DAGEN[morgen]})
        p = _herstart(p, uren, afrekening == "uur")
        nu = {(soort, b.begin): b for soort, rij in p.blokken.items() for b in rij}
        assert all(nu.get(k, b) == b for k, b in alles.items())                    # gekozen = vast
        assert not [k for k, b in alles.items() if k not in nu and _tekst(b.eind)[:10] >= vandaag.isoformat()]
        assert not any(g.begin < r.eind and r.begin < g.eind for g in p.blokken[GROEN] for r in p.blokken[ROOD])
        alles.update(nu)
    for soort, kleur in ((GROEN, "groen"), (ROOD, "rood")):
        zelf = sorted([_tekst(b.begin), b.keus, _tekst(b.gekozen)] for (s, _), b in alles.items() if s == soort)
        assert zelf == sorted(x[:3] for x in ECHT["blokken"][afrekening][str(uren)][kleur])


def test_a_first_start_needs_only_a_few_days():
    """Een nieuwe installatie kiest hetzelfde als een die al maanden loopt."""
    dagen = sorted(DAGEN)
    for uren in (1, 3):
        lang = Planner(uren, False, ZONE)
        for i in range(len(dagen) - 1):
            lang.stap(dagen[i], {d: DAGEN[d] for d in dagen[i:i + 2]})
            if i < 5 or i % 7:
                continue
            vers = Planner(uren, False, ZONE)
            for j in (i - 1, i):
                vers.stap(dagen[j], {d: DAGEN[d] for d in dagen[i - 2:i + 2]})
            nu = lang.laatste and next(q for q in DAGEN[dagen[i]] if datetime.fromtimestamp(q * KWARTIER, ZONE).hour == 13)
            zie = lambda p: [(b.soort, b.begin, b.keus, b.verwacht) for s in (GROEN, ROOD) for b in p.komend(s, nu)]  # noqa: E731
            assert zie(vers) == zie(lang), dagen[i]


def _echte_rijen(dag: date) -> list[dict]:
    """Zoals nordpool.get_prices_for_date ze geeft (EUR/MWh)."""
    iso = lambda q: datetime.fromtimestamp(q * KWARTIER, UTC).isoformat()  # noqa: E731
    return [{"start": iso(q), "end": iso(q + 1), "price": ECHT["prijzen"][q - VANAF]} for q in DAGEN[dag]]


def _verwacht(kleur: str, uren: int, na: str, keus: int = 1) -> str:
    """Eerste blok uit de simulatie dat na dit moment nog loopt of komt."""
    eind = datetime.fromisoformat(na) - timedelta(hours=uren)
    return next(x[0] for x in ECHT["blokken"]["kwartier"][str(uren)][kleur]
                if x[1] == keus and datetime.fromisoformat(x[0]) > eind)[:16]


OPTIES = dict(dynamic_price=True, price_supplier="groen", price_vat=21, price_resolution="kwartier")


async def _start(hass, aioclient_mock, freezer, nu: str, dagen: list[date]):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(nu)
    aioclient_mock.get(STROOMTARIEVEN_URL, json=CATALOG)
    prijzen = {d.isoformat(): _echte_rijen(d) for d in dagen}
    _nordpool(hass, prijzen)
    return prijzen


def _get(hass, domain, uid):
    return hass.states.get(er.async_get(hass).async_get_entity_id(domain, DOMAIN, uid))


async def test_block_sensors_follow_the_simulation(hass, admin, aioclient_mock, freezer):
    dagen = [date(2026, 12, d) for d in range(5, 9)]
    prijzen = await _start(hass, aioclient_mock, freezer, "2026-12-07T12:20:00+01:00", dagen)
    morgen = prijzen.pop("2026-12-08")
    # een oude 6-uursensor van een vorige versie verdwijnt
    entry, reg = _entry(hass, **OPTIES), er.async_get(hass)
    for domain, uid in (("sensor", "msh_block_duur_6h"), ("binary_sensor", "msh_block_goedkoop_6h_active")):
        reg.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
    await setup(hass, entry)
    for domain, uid in (("sensor", "msh_block_duur_6h"), ("binary_sensor", "msh_block_goedkoop_6h_active")):
        assert reg.async_get_entity_id(domain, DOMAIN, uid) is None

    vroeg = {(k, h): _get(hass, "sensor", f"msh_block_{k}_{h}h").attributes["blokken"]
             for k in ("goedkoop", "duur") for h in (1, 2, 3, 4)}
    prijzen["2026-12-08"] = morgen                                        # 13:00: de prijzen van morgen
    freezer.move_to("2026-12-07T13:01:00+01:00")
    await entry.runtime_data.prices.async_refresh()
    await hass.async_block_till_done()
    for (k, h), oud in vroeg.items():
        s = _get(hass, "sensor", f"msh_block_{k}_{h}h")
        assert s.state[:16] == _verwacht("groen" if k == "goedkoop" else "rood", h, "2026-12-07T12:01:00+00:00")
        assert s.attributes["uren"] == h and s.attributes["gemiddelde_prijs"] > 0
        begin = datetime.fromisoformat(s.state)
        assert datetime.fromisoformat(s.attributes["eind"]) - begin == timedelta(hours=h)
        for b in oud:                                                     # wat vastlag staat er nog precies zo
            if not b["verwacht"] and datetime.fromisoformat(b["eind"]) > _h(-24 * 6 + 13.1):
                assert b in s.attributes["blokken"]

    s = _get(hass, "sensor", "msh_block_goedkoop_3h")
    assert _get(hass, "binary_sensor", "msh_block_goedkoop_3h_active").state == "off"
    freezer.move_to(datetime.fromisoformat(s.state) + timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _get(hass, "binary_sensor", "msh_block_goedkoop_3h_active").state == "on"
    assert _get(hass, "binary_sensor", "msh_block_duur_3h_active").state == "off"


async def test_nothing_is_chosen_while_a_day_is_missing(hass, admin, aioclient_mock, freezer):
    dagen = [date(2026, 12, d) for d in range(5, 9)]
    prijzen = await _start(hass, aioclient_mock, freezer, "2026-12-07T13:20:00+01:00", dagen)
    weg = prijzen.pop("2026-12-05")                                       # eergisteren is niet op te halen
    entry = _entry(hass, **OPTIES)
    await setup(hass, entry)
    assert _get(hass, "sensor", "msh_block_goedkoop_3h").state == "unknown"
    prijzen["2026-12-05"] = weg
    await entry.runtime_data.prices.async_refresh()
    await hass.async_block_till_done()
    assert _get(hass, "sensor", "msh_block_goedkoop_3h").state[:16] == _verwacht("groen", 3, "2026-12-07T12:20:00+00:00")


async def test_blocks_survive_a_restart_and_missed_days(hass, admin, aioclient_mock, freezer):
    dagen = [date(2026, 12, d) for d in range(5, 13)]
    await _start(hass, aioclient_mock, freezer, "2026-12-07T13:20:00+01:00", dagen)
    entry = _entry(hass, **OPTIES)
    await setup(hass, entry)
    prices = entry.runtime_data.prices
    bewaard = json.loads(json.dumps(prices._blocks_to_save()))
    vast = {k: [b for b in prices.blocks(k, 3) if not b.expected] for k in (GROEN, ROOD)}

    class _Store:
        async def async_load(self):
            return bewaard

        def async_delay_save(self, *_):
            pass

    prices._store, prices._planners = _Store(), prices._new_planners()
    await prices._load_blocks()
    assert {k: [b for b in prices.blocks(k, 3) if not b.expected] for k in (GROEN, ROOD)} == vast
    for nu in ("2026-12-09T20:00:00+01:00", "2026-12-11T14:00:00+01:00"):  # een dag gemist: inhalen
        freezer.move_to(nu)
        await prices.async_refresh()
        for soort, kleur in ((GROEN, "groen"), (ROOD, "rood")):
            assert prices.block(soort, 3).start.isoformat()[:16] == _verwacht(kleur, 3, nu)

    # onleesbaar of het oude formaat: opnieuw kiezen in plaats van een fout
    for kapot in ({"planners": {"uur_1": {"laatste": 3}}}, {"blocks": {"goedkoop_1": []}, "planned": {}}, {}):
        bewaard = kapot
        prices._planners = prices._new_planners()
        await prices._load_blocks()
        assert prices.blocks(GROEN, 1) == []
    await prices.async_reset_blocks()
    assert prices.block(GROEN, 3).start.isoformat()[:16] == _verwacht("groen", 3, "2026-12-11T14:00:00+01:00")


def test_solar_periods_above_threshold():
    from custom_components.mijnslimhuis.solar_forecast import periods_above

    w = {_h(i): (_h(i + 1), v) for i, v in enumerate([0, 500, 1200, 2500, 900, 1500])}
    assert periods_above(w, 1000) == [(_h(2), _h(4)), (_h(5), _h(6))]            # hele uren boven de drempel


async def test_solcast_detailed_forecast(hass):
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.mijnslimhuis.solar_forecast import forecast_watts, periods_above

    MockConfigEntry(domain="solcast_solar").add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "solcast_solar", "today", suggested_object_id="solcast_today")
    hass.states.async_set("sensor.solcast_today", "12", {"detailedForecast": [
        {"period_start": "2026-12-15T11:00:00+01:00", "pv_estimate": 0.8},
        {"period_start": "2026-12-15T11:30:00+01:00", "pv_estimate": 1.4},
        {"period_start": "2026-12-15T12:00:00+01:00", "pv_estimate": 1.1},
        {"period_start": "2026-12-15T12:30:00+01:00", "pv_estimate": 0.6}]})
    (start, end), = periods_above(forecast_watts(hass), 1000)
    assert (start.hour, start.minute, end.hour, end.minute) == (11, 0, 12, 0)          # half uur, kW -> Wh per uur

