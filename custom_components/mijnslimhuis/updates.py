"""Welke updates kunnen veilig, en wat zeg je daarover tegen de klant.

Zuivere logica (geen Home Assistant nodig), overgenomen van de template-sensor
"Updates beschikbaar" uit de golden machine. De teksten zijn Nederlands: ze staan op
het dashboard van de klant.

Uitgesloten van "kan nu veilig":
- ESPHome-firmware (doet Mijn Slim Huis zelf, per apparaat)
- de Supervisor (gaat vanzelf)
- een verse Core x.0-release (even wachten op x.1)
"""
from __future__ import annotations

from dataclasses import dataclass

CORE = "update.home_assistant_core_update"
OS = "update.home_assistant_operating_system_update"
SUPERVISOR = "update.home_assistant_supervisor_update"


@dataclass(frozen=True)
class UpdateInfo:
    entity_id: str
    name: str
    installed: str
    latest: str
    pending: bool          # state == "on"
    in_progress: bool
    esphome: bool = False
    custom: bool = False   # via de Marketplace: werkt pas na een herstart van Home Assistant


def _fresh_major(latest: str) -> bool:
    """True bij een verse x.y.0-release."""
    parts = str(latest).split(".")
    return len(parts) > 2 and parts[2] == "0"


def _excluded(u: UpdateInfo) -> bool:
    return u.esphome or u.entity_id == SUPERVISOR or (u.entity_id == CORE and _fresh_major(u.latest))


def installable(infos: list[UpdateInfo]) -> list[UpdateInfo]:
    return [u for u in infos if u.pending and not _excluded(u)]


def is_busy(infos: list[UpdateInfo], flag: bool = False) -> bool:
    return flag or any(u.in_progress for u in infos)


def listing(infos: list[UpdateInfo]) -> str:
    lines = []
    for u in infos:
        if not u.pending:
            continue
        line = f"- {u.name}: {u.installed} → {u.latest}"
        if u.esphome:
            line += " *(doet Mijn Slim Huis)*"
        elif u.entity_id == SUPERVISOR:
            line += " *(gaat vanzelf)*"
        elif u.entity_id == CORE and _fresh_major(u.latest):
            line += " *(even wachten)*"
        lines.append(line)
    return "\n".join(lines)


def advice(infos: list[UpdateInfo], busy: bool) -> str:
    pending = [u for u in infos if u.pending]
    ready = installable(infos)
    sentences: list[str]
    if busy:
        sentences = ["Er wordt nu bijgewerkt. Niet herstarten of uitzetten."]
    elif not pending:
        sentences = ["Alles is bijgewerkt."]
    elif not ready:
        sentences = ["Er is nu niets te doen: de updates die er staan wachten nog even of doet Mijn Slim Huis."]
    else:
        n = len(ready)
        sentences = [f"{n} {'update kan' if n == 1 else 'updates kunnen'} nu veilig."]
        if any(u.entity_id in (CORE, OS) for u in ready):
            sentences.append("Home Assistant herstart daarbij zelf en is dan een paar minuten niet bereikbaar.")
        sentences.append("Niet herstarten of uitzetten tijdens het bijwerken.")
    core = next((u for u in pending if u.entity_id == CORE), None)
    if not busy and core is not None and _fresh_major(core.latest):
        new = str(core.latest)
        sentences.append(f"Home Assistant {new} is net uit: wacht op {new[:-1]}1, die gaat dan automatisch mee.")
    return " ".join(sentences)
