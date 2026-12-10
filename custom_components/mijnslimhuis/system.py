"""Lokale systeemmetingen (blokkerend; in een executor draaien)."""
from __future__ import annotations

import glob
import os
import time
from datetime import UTC, datetime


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


def tunnel_status_from_log(log: str) -> str | None:
    """'verbonden' / 'niet bereikbaar' volgens de laatste verbindingsregel in het Cloudflared-log."""
    log = log.lower()
    goed = max(log.rfind("registered tunnel connection"), log.rfind("connection registered"))
    fout = max(
        log.rfind("unregistered tunnel connection"),
        log.rfind("connection terminated"),
        log.rfind("failed to connect"),
    )
    if goed > fout and goed >= 0:
        return "verbonden"
    if fout >= 0:
        return "niet bereikbaar"
    return None
