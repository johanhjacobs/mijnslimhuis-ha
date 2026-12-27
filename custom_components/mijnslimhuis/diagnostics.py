"""Diagnostics: laat zien welke bronnen de integratie gevonden heeft."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from . import MshConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: MshConfigEntry) -> dict[str, Any]:
    hub = entry.runtime_data.hub
    return {
        "options": dict(entry.options),
        "p1": asdict(hub.p1) if hub.p1 else None,
        "solar_energy": list(hub.solar_energy_ids),
        "solar_power": list(hub.solar_power_ids),
        "solar_power_signs": dict(hub.solar_signs),
        "slimme_regels": r.diagnose() if (r := entry.runtime_data.regelaar) else None,
        "thuisbatterij": {"stand": s.stand, **s.toestand()} if (s := entry.runtime_data.accusturing) else None,
        "kwartieren": k.stand if (k := entry.runtime_data.kwartieren) else None,
        "system": {k: str(v) for k, v in entry.runtime_data.coordinator.data.items()},
    }
