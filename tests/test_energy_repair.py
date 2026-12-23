"""Verwijzingen in het Energiedashboard naar verdwenen sensoren (oud package) herstellen."""
from custom_components.mijnslimhuis.energy_link import repair_sources

DEAD = {"sensor.net_import_totaal", "sensor.net_export_totaal", "sensor.net_vermogen", "sensor.zon_opwek_totaal"}
GRID = ("sensor.msh_in", "sensor.msh_uit", "sensor.msh_w")


def test_dead_grid_goes_to_our_sensors_and_dead_solar_is_reported():
    sources = [
        {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.net_import_totaal", "stat_cost": None}],
         "flow_to": [{"stat_energy_to": "sensor.net_export_totaal"}], "power": [{"stat_rate": "sensor.net_vermogen"}],
         "cost_adjustment_day": 0.0},
        {"type": "solar", "stat_energy_from": "sensor.zon_opwek_totaal"},
    ]
    new, changed, dead_solar = repair_sources(sources, DEAD.__contains__, GRID)
    assert changed
    assert new[0]["flow_from"][0] == {"stat_energy_from": "sensor.msh_in", "stat_cost": None}
    assert new[0]["flow_to"][0]["stat_energy_to"] == "sensor.msh_uit"
    assert new[0]["power"] == [{"stat_rate": "sensor.msh_w"}]
    assert new[1] == sources[1]
    assert dead_solar == ["sensor.zon_opwek_totaal"]


def test_live_sensors_stay_as_they_are():
    sources = [{"type": "grid", "flow_from": [{"stat_energy_from": "sensor.p1_in"}], "flow_to": [], "cost_adjustment_day": 0.0},
               {"type": "solar", "stat_energy_from": "sensor.omvormer_totaal"}]
    new, changed, dead_solar = repair_sources(sources, DEAD.__contains__, GRID)
    assert not changed and new == sources and dead_solar == []


def test_new_grid_form_of_ha_2026_12():
    sources = [{"type": "grid", "stat_energy_from": "sensor.net_import_totaal", "stat_energy_to": "sensor.net_export_totaal",
                "stat_rate": "sensor.net_vermogen", "power_config": {"stat_rate": "sensor.net_vermogen"}, "stat_cost": None}]
    new, changed, _ = repair_sources(sources, DEAD.__contains__, GRID)
    assert changed
    assert new[0]["stat_energy_from"] == "sensor.msh_in" and new[0]["stat_energy_to"] == "sensor.msh_uit"
    assert new[0]["stat_rate"] == "sensor.msh_w" and new[0]["power_config"] == {"stat_rate": "sensor.msh_w"}


def _grid(imp, exp, **extra):
    return {"type": "grid", "stat_energy_from": imp, "stat_energy_to": exp, **extra}


def test_dead_meter_next_to_live_tariffs_is_not_replaced():
    """Tarief 1 en 2 werken nog en de uitgeschakelde P1-meter niet: onze sensor zou alles dubbel tellen."""
    sources = [_grid("sensor.t1_in", "sensor.t1_uit", stat_rate="sensor.p1_w"), _grid("sensor.t2_in", "sensor.t2_uit"),
               _grid("sensor.net_import_totaal", "sensor.net_export_totaal", stat_rate="sensor.net_vermogen")]
    new, changed, _ = repair_sources(sources, DEAD.__contains__, GRID)
    assert not changed and new == sources


def test_dead_flow_next_to_live_flows_is_not_replaced_in_the_old_form():
    sources = [{"type": "grid", "flow_from": [{"stat_energy_from": "sensor.t1_in"}, {"stat_energy_from": "sensor.net_import_totaal"}],
                "flow_to": [{"stat_energy_to": "sensor.t1_uit"}, {"stat_energy_to": "sensor.net_export_totaal"}],
                "power": [{"stat_rate": "sensor.p1_w"}, {"stat_rate": "sensor.net_vermogen"}]}]
    new, changed, _ = repair_sources(sources, DEAD.__contains__, GRID)
    assert not changed and new == sources


def test_two_dead_tariffs_get_our_sensors_only_once():
    dead = {"sensor.t1_in", "sensor.t1_uit", "sensor.t2_in", "sensor.t2_uit"}
    sources = [_grid("sensor.t1_in", "sensor.t1_uit"), _grid("sensor.t2_in", "sensor.t2_uit")]
    new, changed, _ = repair_sources(sources, dead.__contains__, GRID)
    assert changed
    assert new == [_grid("sensor.msh_in", "sensor.msh_uit"), sources[1]]
    again, changed, _ = repair_sources(new, dead.__contains__, GRID)      # tien minuten later: niets meer te doen
    assert not changed and again == new


def test_missing_export_is_still_repaired_when_only_import_works():
    sources = [_grid("sensor.p1_in", "sensor.net_export_totaal")]
    new, changed, _ = repair_sources(sources, DEAD.__contains__, GRID)
    assert changed and new == [_grid("sensor.p1_in", "sensor.msh_uit")]
