from custom_components.mijnslimhuis import updates as u


def info(eid, name, installed, latest, pending=True, esphome=False, busy=False):
    return u.UpdateInfo(eid, name, installed, latest, pending, busy, esphome)


def test_fresh_core_release_waits():
    core = info(u.CORE, "Core", "2026.11.3", "2026.12.0")
    assert u.installable([core]) == []
    assert "even wachten" in u.listing([core])
    adv = u.advice([core], busy=False)
    assert "wacht op 2026.12.1" in adv and "niets te doen" in adv


def test_patch_core_release_is_installable_with_restart_warning():
    core = info(u.CORE, "Core", "2026.11.2", "2026.11.3")
    addon = info("update.cloudflared", "Cloudflared", "1", "2")
    assert [x.entity_id for x in u.installable([core, addon])] == [u.CORE, "update.cloudflared"]
    adv = u.advice([core, addon], busy=False)
    assert adv.startswith("2 updates kunnen nu veilig.")
    assert "herstart daarbij zelf" in adv


def test_singular_and_no_restart_text_for_addon_only():
    adv = u.advice([info("update.x", "X", "1", "2")], busy=False)
    assert adv.startswith("1 update kan nu veilig.") and "herstart daarbij" not in adv


def test_esphome_and_supervisor_are_excluded():
    infos = [info("update.esp", "ESP", "1", "2", esphome=True), info(u.SUPERVISOR, "Sup", "1", "2")]
    assert u.installable(infos) == []
    listing = u.listing(infos)
    assert "doet Mijn Slim Huis" in listing and "gaat vanzelf" in listing


def test_all_up_to_date_and_busy():
    assert u.advice([info("update.x", "X", "1", "1", pending=False)], busy=False) == "Alles is bijgewerkt."
    assert u.advice([], busy=True).startswith("Er wordt nu bijgewerkt")
    assert u.is_busy([info("update.x", "X", "1", "2", busy=True)])
    assert u.is_busy([], flag=True) and not u.is_busy([])
