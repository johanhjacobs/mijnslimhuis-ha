from custom_components.mijnslimhuis import calc


def getter(d):
    return lambda eid: d.get(eid)


def test_energy_sum_wh_and_kwh():
    g = getter({"a": (1500.0, "Wh"), "b": (2.0, "kWh")})
    assert calc.energy_sum(["a", "b"], g) == 3.5


def test_energy_sum_missing_source_gives_none():
    g = getter({"a": (1.0, "kWh"), "b": None})
    assert calc.energy_sum(["a", "b"], g) is None
    assert calc.energy_sum([], g) is None


def test_dsmr_tariffs_added():
    g = getter({"t1": (100.25, "kWh"), "t2": (50.5, "kWh")})
    assert calc.energy_sum(["t1", "t2"], g) == 150.75


def test_net_power_homewizard_signed():
    assert calc.net_power(["p"], [], getter({"p": (-1200.0, "W")})) == -1200


def test_net_power_dsmr_usage_minus_delivery():
    g = getter({"u": (0.0, "kW"), "d": (2.5, "kW")})
    assert calc.net_power(["u"], ["d"], g) == -2500


def test_solar_power_offline_inverter_is_zero():
    g = getter({"a": (800.0, "W"), "b": None})
    assert calc.solar_power(["a", "b"], g) == 800
    assert calc.solar_power(["b"], g) == 0
    assert calc.solar_power([], g) is None


def test_solar_kw_and_never_negative():
    assert calc.solar_power(["a"], getter({"a": (3.2, "kW")})) == 3200
    assert calc.solar_power(["a"], getter({"a": (-5.0, "W")})) == 0


def test_solar_negative_meters_learn_sign():
    """kWh-meters in de omvormergroep melden opwek als negatief vermogen."""
    g = getter({"beneden": (-170.0, "W"), "boven": (-450.0, "W")})
    signs = calc.learn_solar_signs(["beneden", "boven"], g, {})
    assert signs == {"beneden": -1, "boven": -1}
    assert calc.solar_power(["beneden", "boven"], g, signs) == 620
    # sluimerverbruik 's avonds draait de richting niet om en telt niet als opwek
    g2 = getter({"beneden": (20.0, "W"), "boven": (15.0, "W")})
    assert calc.learn_solar_signs(["beneden", "boven"], g2, signs) is None
    assert calc.solar_power(["beneden", "boven"], g2, signs) == 0


def test_solar_mixed_directions():
    g = getter({"omvormer": (800.0, "W"), "meter": (-300.0, "W")})
    signs = calc.learn_solar_signs(["omvormer", "meter"], g, {})
    assert signs == {"omvormer": 1, "meter": -1}
    assert calc.solar_power(["omvormer", "meter"], g, signs) == 1100
    assert calc.learn_solar_signs(["omvormer", "meter"], g, signs) is None


def test_self_use():
    assert calc.solar_self_use(3000, -1000) == 2000   # 1 kW terug het net op
    assert calc.solar_self_use(3000, 500) == 3000     # afname: alles zelf gebruikt
    assert calc.solar_self_use(100, -1000) == 0
    assert calc.solar_self_use(None, 0) is None


def test_energy_sum_lenient_for_forecasts():
    g = getter({"a": (4200.0, "Wh"), "b": None, "c": (1.5, "kWh")})
    assert calc.energy_sum(["a", "b", "c"], g, lenient=True) == 5.7
    assert calc.energy_sum(["b"], g, lenient=True) is None


def test_accumulate_total_counter_and_daily_counter():
    from custom_components.mijnslimhuis.calc import accumulate

    d, last = accumulate({}, {"a": 10.0, "b": 1.0})
    assert d == 0 and last == {"a": 10.0, "b": 1.0}
    d, last = accumulate(last, {"a": 12.5, "b": None})          # b niet beschikbaar: geen verandering
    assert d == 2.5 and last["b"] == 1.0
    d, last = accumulate(last, {"a": 12.5, "b": 0.4})           # b teruggezet naar 0 en alweer 0.4 geproduceerd
    assert d == 0.4
    d, _ = accumulate({}, {"x": 3.0}, start_value=True)
    assert d == 3.0


def test_accumulate_ignores_a_small_dip_of_a_daily_counter():
    """Een dagteller die even van 1,7 naar 1,6 zakt is geen reset: anders telt de dag dubbel."""
    from custom_components.mijnslimhuis.calc import accumulate

    d1, last = accumulate({"z": 1.7}, {"z": 1.6})
    d2, last = accumulate(last, {"z": 1.7})
    d3, last = accumulate(last, {"z": 1.8})
    assert (d1, d2, d3) == (0, 0, 0.1) and last == {"z": 1.8}


def test_looks_daily():
    from custom_components.mijnslimhuis.calc import looks_daily

    assert looks_daily("sensor.solar_boven_energy_today")
    assert looks_daily("sensor.zon_opbrengst_vandaag")
    assert not looks_daily("sensor.inverter_total_energy")


def test_house_power():
    from custom_components.mijnslimhuis.calc import house_power

    assert house_power(-1500, 4000) == 2500      # 1,5 kW terug naar het net, 4 kW zon: 2,5 kW in huis
    assert house_power(800, 0) == 800            # 's nachts: alles van het net
    assert house_power(300, None) == 300         # zonder zonnepanelen
    assert house_power(-4100, 4000) == 0         # meetruis zakt niet onder nul
    assert house_power(None, 4000) is None
    assert house_power(10, 444, 865) == 1319     # batterij ontlaadt: telt mee bij het huis
    assert house_power(-200, 3000, -1500) == 1300  # batterij laadt: gaat eraf
