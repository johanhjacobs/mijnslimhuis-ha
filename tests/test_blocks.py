"""Groene en rode blokken: dezelfde uitkomst als de simulatie, eenmaal gekozen blijft staan, entiteiten en kaart."""
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import pytest

from custom_components.mijnslimhuis.blokken import GROEN, KWARTIER, REGELS, ROOD, Planner, eenheden
from custom_components.mijnslimhuis.const import DOMAIN, STROOMTARIEVEN_URL

from .conftest import setup
from .test_prices import CATALOG, _entry, _nordpool

UTC = timezone.utc
ZONE = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2026, 12, 13, 0, 0, tzinfo=ZONE)   # middernacht lokaal
ECHT = json.loads(gzip.decompress((Path(__file__).parent / "data" / "blokken-simulatie.json.gz").read_bytes()))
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
    nieuw = type(p)(uren, per_uur, ZONE)
    nieuw.lees(json.loads(json.dumps(p.naar_dict())))
    return nieuw


def _zichtbaar(p: Planner) -> dict:
    """Wat meetelt, ook van de afgelopen week."""
    return {(soort, b.begin): b for soort, rij in p.blokken.items() for b in rij if b.telt}


def _paren(blokken: dict, soort: str) -> list:
    return [x for x in blokken.items() if x[0][0] == soort]


@pytest.mark.parametrize("uren", [1, 2, 3, 4, 6])
@pytest.mark.parametrize("afrekening", ["uur", "kwartier"])
@pytest.mark.parametrize("regel", list(REGELS))
def test_same_blocks_as_the_simulation_and_never_changed(regel, afrekening, uren):
    """15 maanden echte prijzen, elke dag met alleen wat dan bekend is en met een herstart ertussen."""
    p, alles, dagen = REGELS[regel](uren, afrekening == "uur", ZONE), {}, sorted(DAGEN)
    for vandaag, morgen in zip(dagen, dagen[1:]):
        p.stap(vandaag, {vandaag: DAGEN[vandaag], morgen: DAGEN[morgen]})
        p = _herstart(p, uren, afrekening == "uur")
        nu = _zichtbaar(p)
        assert all(nu.get(k, b) == b for k, b in alles.items())                    # gekozen = vast
        assert not [k for k, b in alles.items() if k not in nu and _tekst(b.eind)[:10] >= vandaag.isoformat()]
        assert not any(g.begin < r.eind and r.begin < g.eind for (_, g) in _paren(nu, GROEN) for (_, r) in _paren(nu, ROOD))
        alles.update(nu)
    for soort, kleur in ((GROEN, "groen"), (ROOD, "rood")):
        zelf = sorted([_tekst(b.begin), _tekst(b.vangnet or b.gekozen)] for _, b in _paren(alles, soort))
        assert zelf == sorted(ECHT["blokken"][regel][afrekening][str(uren)][kleur])
        begin = [datetime.fromisoformat(b[0]) for b in zelf]
        # het vangnet: hooguit 30 uur van begin tot begin; bij 6 uur past dat een enkele keer niet
        assert max(b - a for a, b in zip(begin, begin[1:])) <= timedelta(hours=30 if uren < 6 else 34.25)


@pytest.mark.parametrize("regel", ["golf", "kalenderdag"])
def test_a_first_start_needs_only_a_few_days(regel):
    """Een nieuwe installatie kiest hetzelfde als een die al maanden loopt."""
    dagen = sorted(DAGEN)
    for uren in (1, 3, 6):
        lang = REGELS[regel](uren, False, ZONE)
        for i in range(len(dagen) - 1):
            lang.stap(dagen[i], {d: DAGEN[d] for d in dagen[i:i + 2]})
            if i < 12 or i % 7:
                continue
            vers = REGELS[regel](uren, False, ZONE)
            for j in range(i - vers.AANLOOP, i + 1):
                vers.stap(dagen[j], {d: DAGEN[d] for d in dagen[i - vers.AANLOOP - 1:i + 2]})
            nu = lang.laatste and next(q for q in DAGEN[dagen[i]] if datetime.fromtimestamp(q * KWARTIER, ZONE).hour == 13)
            zie = lambda p: [(b.soort, b.begin, b.verwacht) for s in (GROEN, ROOD) for b in p.komend(s, nu)]  # noqa: E731
            assert zie(vers) == zie(lang), dagen[i]


def _oud_formaat(p: Planner) -> dict:
    """Zoals 0.23.31b6 het bewaarde: zonder vangnet en zonder de velden die erbij kwamen."""
    d = json.loads(json.dumps(p.naar_dict()))
    del d["net"]
    d["blokken"] = [{k: v for k, v in b.items() if k not in ("reserve", "hoog", "vangnet")} for b in d["blokken"] if b["keus"] != 3]
    return d


def test_an_update_keeps_the_chosen_blocks_and_adds_the_safety_net():
    """Laatste twee maanden, elke dag alsof er dan wordt bijgewerkt: er komt hooguit iets bij."""
    dagen, erbij = sorted(DAGEN), 0
    for regel in ("golf", "kalenderdag"):
        p = REGELS[regel](3, False, ZONE)
        for vandaag, morgen in zip(dagen[-60:], dagen[-59:]):
            prijzen = {vandaag: DAGEN[vandaag], morgen: DAGEN[morgen]}
            p.stap(vandaag, prijzen)
            oud = REGELS[regel](3, False, ZONE)
            oud.lees(_oud_formaat(p))
            assert oud.zonder_net and oud.laatste == vandaag
            voor = _zichtbaar(oud)
            oud.haal_net_in(prijzen)
            assert not oud.zonder_net and not _herstart(oud, 3, False).zonder_net
            na = _zichtbaar(oud)
            assert set(voor) <= set(na)                                   # wat gekozen was blijft
            erbij += len(na) - len(voor)
    assert erbij > 0


def test_spacing_after_a_long_gap():
    """Meer dan een week stil: de speling hangt niet aan een blok van toen, maar begint opnieuw."""
    dagen, p = sorted(DAGEN), REGELS["speling"](3, False, ZONE)
    for i in (20, 21, 40, 41, 42):
        p.stap(dagen[i], {d: DAGEN[d] for d in dagen[i:i + 2]})
    for rij in p.blokken.values():
        begin = [b.begin for b in rij if b.begin >= min(DAGEN[dagen[40]])]
        assert len(begin) >= 2 and all(18 * 4 <= b - a <= 30 * 4 for a, b in zip(begin, begin[1:]))


def _echte_rijen(dag: date) -> list[dict]:
    """Zoals nordpool.get_prices_for_date ze geeft (EUR/MWh)."""
    iso = lambda q: datetime.fromtimestamp(q * KWARTIER, UTC).isoformat()  # noqa: E731
    return [{"start": iso(q), "end": iso(q + 1), "price": ECHT["prijzen"][q - VANAF]} for q in DAGEN[dag]]


def _verwacht(kleur: str, uren: int, na: str, regel: str = "golf") -> str | None:
    """Eerste blok uit de simulatie dat na dit moment nog loopt of komt, en dan al gekozen was."""
    nu = datetime.fromisoformat(na)
    return next((x[0][:16] for x in sorted(ECHT["blokken"][regel]["kwartier"][str(uren)][kleur])
                if datetime.fromisoformat(x[0]) > nu - timedelta(hours=uren) and datetime.fromisoformat(x[1]) <= nu), None)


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
    dagen = [date(2026, 11, 29) + timedelta(days=d) for d in range(10)]
    prijzen = await _start(hass, aioclient_mock, freezer, "2026-12-07T12:20:00+01:00", dagen)
    morgen = prijzen.pop("2026-12-08")
    # de schakelaar "2e keus tonen" van een vorige versie verdwijnt
    entry, reg = _entry(hass, **OPTIES, block_second_choice=True), er.async_get(hass)
    reg.async_get_or_create("switch", DOMAIN, "msh_switch_block_second_choice", config_entry=entry)
    await setup(hass, entry)
    assert reg.async_get_entity_id("switch", DOMAIN, "msh_switch_block_second_choice") is None

    vroeg = {(k, h): _get(hass, "sensor", f"msh_block_{k}_{h}h").attributes["blokken"]
             for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)}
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
    dagen = [date(2026, 11, 29) + timedelta(days=d) for d in range(10)]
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
    dagen = [date(2026, 11, 29) + timedelta(days=d) for d in range(14)]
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

    # opgeslagen door 0.23.28b3: alleen de golf, zonder naam ervoor. Die blokken blijven staan.
    nieuw = prices._blocks_to_save()["planners"]
    bewaard = json.loads(json.dumps({"planners": {k[5:]: v for k, v in nieuw.items() if k.startswith("golf_")}}))
    vast = prices.blocks(GROEN, 3)
    prices._planners = prices._new_planners()
    await prices._load_blocks()
    assert vast and prices.blocks(GROEN, 3) == vast

    # onleesbaar of het oude formaat: opnieuw kiezen in plaats van een fout
    for kapot in ({"planners": {"golf_kwartier_1": {"laatste": 3}}}, {"planners": [1]}, {"blocks": {"goedkoop_1": []}, "planned": {}}, {}):
        bewaard = kapot
        prices._planners = prices._new_planners()
        await prices._load_blocks()
        assert prices.blocks(GROEN, 1) == []
    await prices.async_reset_blocks()
    assert prices.block(GROEN, 3).start.isoformat()[:16] == _verwacht("groen", 3, "2026-12-11T14:00:00+01:00")


async def test_update_from_a_version_without_the_safety_net(hass, admin, aioclient_mock, freezer):
    """Bijwerken om 09:00 op 1 december 2026: meteen de blokken van de simulatie, en niets van gisteren verschuift."""
    nu = "2026-12-01T09:00:00+01:00"
    await _start(hass, aioclient_mock, freezer, nu, [date(2026, 11, 20) + timedelta(days=d) for d in range(12)])
    oud, verwacht = {}, {}
    for regel, cls in REGELS.items():
        for uren in (1, 2, 3, 4):                                         # 6 uur bestond toen niet
            p = cls(uren, False, ZONE)
            for d in (date(2026, 11, 21) + timedelta(days=i) for i in range(10)):
                p.stap(d, {x: DAGEN[x] for x in (d - timedelta(days=1), d, d + timedelta(days=1))})
            oud[f"{regel}_kwartier_{uren}"] = _oud_formaat(p) if p.MET_NET else json.loads(json.dumps(p.naar_dict()))
    entry = _entry(hass, **OPTIES)
    await setup(hass, entry)
    prices = entry.runtime_data.prices

    class _Store:
        async def async_load(self):
            return {"planners": oud}

        def async_delay_save(self, data, *_):
            verwacht.update(data())

    prices._store, prices._planners = _Store(), prices._new_planners()
    await prices._load_blocks()
    voor = {(k, h): {b.start for b in prices.blocks(k, h) if not b.expected} for k in (GROEN, ROOD) for h in (1, 2, 3, 4, 6)}
    await prices.async_refresh()
    for (k, h), begin in voor.items():
        na = {b.start for b in prices.blocks(k, h) if not b.expected}
        assert begin <= na
        blok = prices.block(k, h)
        assert (blok and blok.start.isoformat()[:16]) == _verwacht("groen" if k == GROEN else "rood", h, nu), (k, h)
    assert prices.block(ROOD, 6)                                          # ook 6 uur is er meteen
    assert all(p["net"] for key, p in verwacht["planners"].items() if key.startswith(("golf", "kalenderdag")))


async def test_customer_chooses_the_rule_and_nothing_moves(hass, admin, aioclient_mock, freezer):
    nu = "2026-12-07T13:20:00+01:00"
    await _start(hass, aioclient_mock, freezer, nu, [date(2026, 11, 29) + timedelta(days=d) for d in range(10)])
    entry = _entry(hass, **OPTIES)
    await setup(hass, entry)
    eid = er.async_get(hass).async_get_entity_id("select", DOMAIN, "msh_select_block_rule")
    assert hass.states.get(eid).state == "golf" and hass.states.get(eid).attributes["options"] == list(REGELS)

    def zie():
        return {(k, h): (s.state, s.attributes["blokken"]) for k in ("goedkoop", "duur") for h in (1, 2, 3, 4, 6)
                for s in [_get(hass, "sensor", f"msh_block_{k}_{h}h")]}

    async def kies(regel):
        await hass.services.async_call("select", "select_option", {"entity_id": eid, "option": regel}, blocking=True)
        await hass.async_block_till_done()
        return zie()

    golf = zie()
    dag = await kies("kalenderdag")                                       # meteen, zonder nieuwe prijzen
    assert hass.states.get(eid).state == "kalenderdag" and dag != golf
    for (k, h), (begin, _) in dag.items():
        assert begin[:16] == _verwacht("groen" if k == "goedkoop" else "rood", h, nu, regel="kalenderdag")
    speling = await kies("speling")
    assert all(s[0] != "unknown" for s in speling.values())
    assert await kies("kalenderdag") == dag and await kies("golf") == golf  # terug: precies dezelfde blokken
    assert entry.options["block_rule"] == "golf"
    hass.config_entries.async_update_entry(entry, options={**entry.options, "block_rule": "bestaat niet"})
    assert entry.runtime_data.prices.block_rule == "golf"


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

