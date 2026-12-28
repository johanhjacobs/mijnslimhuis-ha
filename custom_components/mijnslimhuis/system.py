"""Lokale systeemmetingen (blokkerend; in een executor draaien)."""
from __future__ import annotations

import glob
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.util import dt as dt_util

# Van de app Mijn Slim Huis Schijfcheck, zie schijf.py
SCHIJF_BESTAND = Path("/share/mijnslimhuis/schijf.json")
SCHIJF_STATUSSEN = ["ok", "let_op", "vervangen", "onbekend", "verouderd"]
# Bewust zonder serienummer: attributen komen in de geschiedenis en in exports terecht.
SCHIJF_ATTRIBUTEN = ("redenen", "model", "firmware", "apparaat", "resterend_procent", "geschreven_tb", "draaiuren",
                     "temperatuur", "reallocated", "pending", "uncorrectable", "gemeten_op")


def cpu_temp() -> float | None:
    temps: list[float] = []
    pkg: float | None = None
    for zone in glob.glob("/sys/class/thermal/thermal_zone*"):
        try:
            with open(f"{zone}/temp") as f:
                t = int(f.read().strip()) / 1000
            with open(f"{zone}/type") as f:
                typ = f.read().strip()
        except (OSError, ValueError):
            continue
        if 0 < t < 125:
            temps.append(t)
            if typ == "x86_pkg_temp":
                pkg = t
    if pkg is None:
        for path in glob.glob("/sys/class/hwmon/hwmon*/temp1_input"):
            try:
                with open(os.path.join(os.path.dirname(path), "name")) as f:
                    name = f.read().strip()
                if name in ("coretemp", "k10temp", "cpu_thermal"):
                    with open(path) as f:
                        pkg = int(f.read().strip()) / 1000
            except (OSError, ValueError):
                pass
    t = pkg if pkg is not None else (max(temps) if temps else None)
    return round(t, 1) if t is not None else None


def disk(path: str) -> tuple[float, float]:
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    return round(free / 1024**3, 1), round(100 * (total - free) / total, 1)


def booted() -> datetime | None:
    try:
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
    except (OSError, ValueError):
        return None
    return datetime.fromtimestamp(time.time() - up, UTC).replace(microsecond=0)


def local_stats(config_dir: str) -> dict:
    out: dict = {"cpu_temp": None, "disk_free_gb": None, "disk_used_pct": None, "booted": None}
    try:
        out["cpu_temp"] = cpu_temp()
    except Exception:  # noqa: BLE001
        pass
    try:
        out["disk_free_gb"], out["disk_used_pct"] = disk(config_dir)
    except Exception:  # noqa: BLE001
        pass
    out["booted"] = booted()
    return out


def schijf(nu: datetime, bestand: Path | None = None) -> dict[str, Any] | None:
    """De laatste meting, of None als de app er (nog) niet is. Blokkerend; in een executor draaien."""
    try:
        inhoud = json.loads((bestand or SCHIJF_BESTAND).read_text(encoding="utf-8"))
        if not isinstance(inhoud, dict):
            raise ValueError("geen object")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as fout:
        return {"status": "onbekend", "redenen": [f"Meting niet leesbaar: {type(fout).__name__}"]}
    uit = {k: inhoud.get(k) for k in SCHIJF_ATTRIBUTEN}
    uit["status"] = inhoud.get("status") if inhoud.get("status") in SCHIJF_STATUSSEN else "onbekend"
    geldig = dt_util.parse_datetime(str(inhoud.get("geldig_tot")))
    if geldig is None or geldig.tzinfo is None or nu > geldig + timedelta(minutes=5):
        uit["status"] = "verouderd"
    return uit
