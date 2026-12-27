"""Start een echte Home Assistant (de geïnstalleerde versie) met deze integratie en twee gekoppelde thuisbatterijen.

Vangt wat de gewone tests missen: die lopen op een iets oudere Home Assistant dan klanten hebben. Beta 0.23.32-beta.56
startte daardoor niet: een functie van Home Assistant zat niet meer op dezelfde plek.
Gebruik: python tests/opstart/start.py
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

WORTEL = Path(__file__).parents[2]
WACHT = 240                                            # s; de eerste keer haalt Home Assistant zelf pakketten op


def _batterij(sid: str, naam: str) -> dict:
    data = {"adres": "127.0.0.1:9", "sn": sid, "inhoud": 5, "laden": 800, "ontladen": 800, "onder": 10, "boven": 100}
    return {"data": data, "subentry_id": sid, "subentry_type": "thuisbatterij", "title": naam, "unique_id": None}


def main() -> int:
    cfg = Path(tempfile.mkdtemp())
    shutil.copytree(WORTEL / "custom_components", cfg / "custom_components", ignore=shutil.ignore_patterns("__pycache__"))
    (cfg / "configuration.yaml").write_text("logger:\n  default: info\nautomation: []\n")
    (cfg / ".storage").mkdir()
    toen = "2026-12-01T00:00:00+00:00"
    entry = {"created_at": toen, "modified_at": toen, "data": {}, "disabled_by": None, "discovery_keys": {}, "domain": "mijnslimhuis",
             "entry_id": "01TESTTESTTESTTESTTESTTEST", "minor_version": 1, "options": {"smart_rules": True}, "version": 1,
             "pref_disable_new_entities": False, "pref_disable_polling": False, "source": "user", "title": "Mijn Slim Huis",
             "unique_id": None, "subentries": [_batterij("01A", "Groot"), _batterij("01B", "Klein")]}
    (cfg / ".storage/core.config_entries").write_text(json.dumps(
        {"version": 1, "minor_version": 5, "key": "core.config_entries", "data": {"entries": [entry]}}))
    uitvoer = cfg / "uitvoer.txt"
    with uitvoer.open("w") as f:
        ha = subprocess.Popen([sys.executable, "-m", "homeassistant", "-c", str(cfg)], cwd=cfg, stdout=f, stderr=subprocess.STDOUT)
        eind = time.monotonic() + WACHT
        while ha.poll() is None and time.monotonic() < eind and "Home Assistant initialized" not in uitvoer.read_text():
            time.sleep(1)
        time.sleep(5)
        ha.send_signal(signal.SIGTERM)
        try:
            ha.wait(60)
        except subprocess.TimeoutExpired:
            ha.kill()
    regels = uitvoer.read_text().splitlines()
    fout = [r for r in regels if " ERROR " in r and ("mijnslimhuis" in r or "Mijn Slim Huis" in r)]
    register = cfg / ".storage/core.entity_registry"
    onze = [e["unique_id"] for e in json.loads(register.read_text())["data"]["entities"]
            if e["platform"] == "mijnslimhuis"] if register.exists() else []
    if fout or len(onze) < 30 or "msh_battery_control" not in onze:
        print("\n".join(regels[-60:]))
        print(f"MIS: {len(onze)} entiteiten", *fout, sep="\n")
        return 1
    print(f"Goed: de integratie start, met {len(onze)} entiteiten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
