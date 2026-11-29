"""Air-defence classification from theater threat names and vehicle templates.

Matching and aliases follow frag_helper/lib/cam/brief_data.py at f492d40.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re

from .opencam.support_files import SupportData


AIR_DEFENCE_CLASSES = {"aaa", "air defense", "shorad"}
CODE_LABELS = {"HWK": "HAWK", "NKE": "Nike", "PAT": "Patriot", "MNP": "ManPad",
               "AAA": "AAA", "ZSU": "ZSU", "SKY": "Skyguard"}
EXTRA_ALIASES = {
    "HAWK": ("MIM23",), "NIKE": ("MIM14",), "PATRIOT": ("MIM104",),
    "MANPAD": ("SA-7", "SA-14", "SA-16", "SA-18", "Strela", "Igla"),
    "ZSU": ("ZSU-23-4", "ZSU23-4", "Shilka"),
    "AAA": ("S-60", "KS-19", "ZU-23"),
    "SA-8": ("9K33", "Osa"), "SA-15": ("9K330", "Tor"),
    "SA-19": ("2S6", "Tunguska"),
}


@dataclass(frozen=True)
class ThreatType:
    label: str
    radius_feet: float
    patterns: tuple[re.Pattern[str], ...]


def canonical_label(code: str, label: str) -> str:
    for value in (label, code):
        value = " ".join(value.replace("_", " ").upper().split())
        number = re.search(r"(?<![A-Z0-9])SA[- ]?(\d+)[A-Z]?(?![A-Z0-9])", value)
        if number:
            return f"SA-{int(number[1])}"
        if value.isdigit():
            return f"SA-{int(value)}"
        if value in CODE_LABELS:
            return CODE_LABELS[value]
        for name in CODE_LABELS.values():
            if value == name.upper():
                return name
    return " ".join(label.split()) or code.upper()


def load_threat_types(campaign_dir: Path) -> tuple[ThreatType, ...]:
    """Read the selected theater's optional catalog; absent data keeps generic icons."""
    try:
        path = next((p for p in campaign_dir.iterdir()
                     if p.name.casefold() == "ppt.ini" and p.is_file()), None)
        if path is None:
            return ()
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ()
    definitions = []
    seen = set()
    for line in lines:
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")):
            continue
        parts = line.split(maxsplit=2)
        if len(parts) < 2:
            continue
        try:
            radius = float(parts[1])
        except ValueError:
            continue
        if not math.isfinite(radius) or radius <= 1:
            continue
        code, raw_label = parts[0], parts[2] if len(parts) > 2 else parts[0]
        label = canonical_label(code, raw_label)
        if label.casefold() in seen:
            continue
        aliases = set()
        for value in (raw_label, label, *EXTRA_ALIASES.get(label.upper(), ())):
            value = " ".join(value.replace("_", " ").upper().split())
            if value:
                aliases.update((value, value.replace("-", "")))
        patterns = []
        for alias in sorted(aliases):
            # Allow one variant letter without confusing SA-2 with SA-20.
            suffix = "[A-Z]?" if re.fullmatch(r"SA-?\d+", alias) else ""
            patterns.append(re.compile(rf"(?<![A-Z0-9]){re.escape(alias)}{suffix}(?![A-Z0-9])"))
        definitions.append(ThreatType(label, radius, tuple(patterns)))
        seen.add(label.casefold())
    return tuple(sorted(definitions, key=lambda item: item.radius_feet, reverse=True))


def load_sam_types(support: SupportData) -> dict[int, ThreatType]:
    """Classify each air-defence unit class once, using its full vehicle template."""
    threats = load_threat_types(support.paths.campaign_dir)
    if not threats:
        return {}
    result = {}
    for number, unit_class in support.ucd_by_number.items():
        name = " ".join(unit_class.name.replace("_", " ").lower().split())
        if name not in AIR_DEFENCE_CLASSES:
            continue
        vehicles = [vehicle.name.replace("_", " ").upper() for ct_index in unit_class.vehicle_ct_indices
                    if (vehicle := support.vcd_by_ct_idx.get(ct_index)) is not None]
        # A mixed battalion is represented by its longest-range matched system.
        match = next((threat for threat in threats
                      if any(pattern.search(vehicle) for vehicle in vehicles for pattern in threat.patterns)), None)
        if match:
            result[number] = match
    return result
