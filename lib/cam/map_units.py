"""Read-only map projections, with spotting restrictions for mobile units.

Category grouping and base-scenario loading follow frag_helper. Stored spotting
bits and country-to-team mapping follow OpenCAM's UNI and TEA records.
"""
from __future__ import annotations

import logging
import math
import time
from pathlib import Path

from openchart import api as openchart_api
from lib.progress import ProgressCallback

from .opencam.cam_container import CamContainer
from .opencam.obj_parser import ObjectiveRecord, parse_obj_records
from .opencam.obd_parser import ObjectiveDeltaRecord, parse_obd_records
from .opencam.objective_state import merge_objective_deltas
from .opencam.support_files import SupportData, detect_container_version
from .opencam.tea_parser import TeamInfo, parse_tea_record
from .opencam.uni_wrappers import FlightUnit, Unit
from .flight_speed import flight_campaign_speed_knots
from .sam_types import ThreatType, load_sam_types
from .types import ParsedCmpData, SavedMapUnit, SavedMapUnits

logger_ui = logging.getLogger("ui_logger")
logger = logging.getLogger("html_brief_log")


# Broad display categories from frag_helper; unknown classes retain a generic sign.
GROUND_SYMBOLS = {
    "aaa": "ad", "air defense": "ad", "shorad": "ad",
    "armored": "armor", "armored cavalry": "armor", "cavalry": "armor", "tank": "armor",
    "amphibian assault": "inf", "base defense": "inf", "infantry": "inf",
    "marine": "inf", "mech": "inf", "motor rifle": "inf",
    "engineer": "eng", "hq": "hq", "missile": "missile", "ss missile": "missile",
    "rocket": "art", "rocket artillery": "art", "sp guns": "art",
    "towed artillery": "art", "towed gun": "art",
}


def add_airfield_runways(
    result: SavedMapUnits, *, data_root: Path | None, source_path: Path,
    warnings: list[str], progress: ProgressCallback | None = None,
) -> None:
    """Resolve precise airfield anchors and layouts once for all saved team views."""
    airfields: dict[str, list[SavedMapUnit]] = {}
    for view in [result, *result.get("team_views", {}).values()]:
        for item in view["items"]:
            if item["category"] == "airfield":
                airfields.setdefault(item["id"], []).append(item)
    if not airfields or data_root is None:
        return
    started = time.perf_counter()
    loaded = 0

    def warn(reason):
        message = f"Map runways unavailable: {reason}"
        warnings.append(message)
        logger_ui.warning("%s; Save: %s", message, source_path)

    if progress:
        progress(stage="runways", message="Runways", current=0, total=len(airfields))
    try:
        source = openchart_api.TheaterSource(data_root)
    except Exception as exc:
        warn(exc)
        return
    for index, copies in enumerate(airfields.values(), 1):
        item = copies[0]
        try:
            east, north = item["position"]
            airfield = source.resolve_airfield(openchart_api.AirfieldQuery(
                position_x=north * 1000 / 0.3048, position_y=east * 1000 / 0.3048,
            ))
            runways = [{
                "start": [value * 0.0003048 for value in runway.start_offset_ft],
                "end": [value * 0.0003048 for value in runway.end_offset_ft],
                "designators": list(runway.designators),
            } for runway in source.airfield_runways(airfield)]
            origin = source.airfield_position(airfield)
            endpoints = [point for runway in runways for point in (runway["start"], runway["end"])]
            center = [(min(point[i] for point in endpoints) + max(point[i] for point in endpoints)) / 2
                      if endpoints else 0.0 for i in range(2)]
            position = [origin[i] * 0.0003048 + center[i] for i in range(2)]
            for runway in runways:
                for endpoint in ("start", "end"):
                    runway[endpoint] = [value - center[i] for i, value in enumerate(runway[endpoint])]
            for copy in copies:
                copy["position"] = position
                copy["runways"] = runways
            loaded += 1
        except Exception as exc:
            warn(f"{item['label']}: {exc}")
        if progress:
            progress(stage="runways", message="Runways", current=index, total=len(airfields))
    logger.info("Map runways loaded: %d/%d airfields in %.2fs; Save: %s",
                loaded, len(airfields), time.perf_counter() - started, source_path)


def entry_by_extension(container: CamContainer, extension: str):
    return next((entry for entry in container.entries
                 if Path(entry.name).suffix.lower() == extension), None)


def load_map_units(
    container: CamContainer, *, source_path: Path, cmp: ParsedCmpData,
    units: tuple[Unit, ...], support: SupportData | None,
    campaign_directories: list[Path], warnings: list[str],
) -> SavedMapUnits:
    empty: SavedMapUnits = {"owner_team_id": None, "items": []}

    def warn(message: str) -> None:
        warnings.append(message)
        logger_ui.warning("%s; Save: %s", message, source_path)

    entry = entry_by_extension(container, ".tea")
    if entry is None or support is None:
        warn("Map units unavailable: missing team or theater support data")
        return empty
    version = detect_container_version(container)
    try:
        teams = tuple(record.team for record in parse_tea_record(
            entry, container_version=version).team_records)
        sam_types = load_sam_types(support)
        result = project_map_unit_views(units, (), (), teams, cmp, support, sam_types=sam_types)
    except Exception as exc:
        warn(f"Map units unavailable: {exc}")
        return empty
    if not result.get("team_views"):
        warn("Map units unavailable: missing flight team data")
        return result
    try:
        objectives = load_objectives(container, source_path, cmp.scenario, campaign_directories)
        delta_entry = entry_by_extension(container, ".obd")
        deltas = parse_obd_records(delta_entry, container_version=version) if delta_entry else ()
        return project_map_unit_views(units, objectives, deltas, teams, cmp, support, sam_types=sam_types)
    except Exception as exc:
        # Missing airfield context must not hide the valid mobile unit layer.
        warn(f"Map airfields unavailable: {exc}")
        return result


def load_objectives(container: CamContainer, source_path: Path, scenario: str,
                    campaign_directories: list[Path]) -> tuple[ObjectiveRecord, ...]:
    entry = entry_by_extension(container, ".obj")
    if entry is not None:
        return parse_obj_records(entry, container_version=detect_container_version(container))
    filename = scenario.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename:
        raise ValueError("base scenario not recorded in save")
    if Path(filename).suffix.lower() not in {".cam", ".tac", ".trn"}:
        filename += ".tac" if source_path.suffix.lower() in {".tac", ".trn"} else ".cam"
    for directory in dict.fromkeys([source_path.parent, *campaign_directories]):
        if not directory.is_dir():
            continue
        path = next((p for p in directory.iterdir() if p.name.casefold() == filename.casefold()), None)
        if path is None or path.resolve() == source_path.resolve():
            continue
        base = CamContainer.from_path(path)
        entry = entry_by_extension(base, ".obj")
        if entry is None:
            raise ValueError(f"base scenario {path.name} has no objectives")
        return parse_obj_records(entry, container_version=detect_container_version(base))
    raise ValueError(f"base scenario {filename} not found in save or theater directory")


def project_map_unit_views(
    units: tuple[Unit, ...], objectives: tuple[ObjectiveRecord, ...],
    deltas: tuple[ObjectiveDeltaRecord, ...], teams: tuple[TeamInfo, ...],
    cmp: ParsedCmpData, support: SupportData,
    *, sam_types: dict[int, ThreatType] | None = None,
) -> SavedMapUnits:
    """Keep team views in the loaded summary; select the briefing team at render."""
    result = project_map_units(units, objectives, deltas, teams, cmp, support, sam_types=sam_types)
    teams_by_id = {team.who: team for team in teams if 0 <= team.who < 8}
    flight_teams = {}
    for unit in units:
        if not isinstance(unit, FlightUnit):
            continue
        team = teams_by_id.get(unit.owner_country_id)
        if team is not None and team.cteam in teams_by_id:
            flight_teams[f"{unit.unit_id[0]}:{unit.unit_id[1]}"] = team.cteam
    if flight_teams:
        result["flight_teams"] = flight_teams
        result["team_views"] = {
            str(team_id): {"owner_team_id": team_id, "items": result["items"]}
            if team_id == result["owner_team_id"] else project_map_units(
                units, objectives, deltas, teams, cmp, support, viewpoint_team_id=team_id, sam_types=sam_types,
            ) for team_id in sorted(set(flight_teams.values()))
        }
    return result


def project_map_units(
    units: tuple[Unit, ...], objectives: tuple[ObjectiveRecord, ...],
    deltas: tuple[ObjectiveDeltaRecord, ...], teams: tuple[TeamInfo, ...],
    cmp: ParsedCmpData, support: SupportData,
    *, viewpoint_team_id: int | None = None, sam_types: dict[int, ThreatType] | None = None,
) -> SavedMapUnits:
    teams_by_id = {team.who: team for team in teams if 0 <= team.who < 8}

    def coalition(country: int) -> int | None:
        team = teams_by_id.get(country)
        return team.cteam if team is not None and team.cteam in teams_by_id else None

    squadron = next((unit for unit in units
                     if unit.kind == "squadron" and unit.unit_id == cmp.player_squadron_id), None)
    # CMP active_team is a team count, not the player's team index.
    owner_team = viewpoint_team_id
    if owner_team is None and squadron is not None:
        owner_team = coalition(squadron.owner_country_id)
    if owner_team not in teams_by_id:
        return {"owner_team_id": None, "items": []}
    owner = teams_by_id[owner_team]
    items: list[SavedMapUnit] = []

    def side_for(country: int) -> str | None:
        team_id = coalition(country)
        if team_id is None:
            return None
        relation = owner.stance_name(team_id)
        return "friend" if team_id == owner_team or relation in {"Allied", "Friendly"} else {
            "Hostile": "hostile", "At War": "hostile", "Neutral": "neutral",
        }.get(relation, "unknown")

    def append(identifier, category, position, country, side, symbol, label, *,
               heading_deg=None, altitude_ft=None, speed_knots=None, sam_type=None):
        x, y = position
        if x < 0 or y < 0 or (x == 0 and y == 0):
            return
        team_id = coalition(country)
        team_name = cmp.team_names[team_id] if team_id < len(cmp.team_names) else ""
        item: SavedMapUnit = {"id": f"{category}:{identifier[0]}:{identifier[1]}",
                              "category": category, "position": [x, y], "symbol": symbol,
                              "side": side, "label": label, "team": team_name or f"Team {team_id}"}
        if heading_deg is not None:
            item["heading_deg"] = heading_deg
        if altitude_ft is not None and math.isfinite(altitude_ft):
            item["altitude_ft"] = altitude_ft
        if speed_knots is not None:
            item["speed_knots"] = speed_knots
        if sam_type:
            item["sam_type"] = sam_type.label
            item["threat_radius_m"] = sam_type.radius_feet * 0.3048
        items.append(item)

    for unit in units:
        if unit.kind not in {"battalion", "task_force", "flight"}:
            continue
        if unit.has_unit_flag("dead") or unit.inactive:
            continue
        country = unit.owner_country_id
        side = side_for(country)
        if side is None:
            continue
        identified = unit.has_identified_team_bit(owner_team)
        unit_class = unit.unit_class
        # Permanently stationary battalions need neither spotting nor identification.
        # Missing class data must not grant that exemption.
        static_battalion = (unit.kind == "battalion" and unit_class is not None
                            and unit_class.move_type == 0)
        if side != "friend" and not static_battalion:
            # Identification does not imply current spotting.
            if not unit.has_spotted_team_bit(owner_team):
                continue
            if unit.kind in {"battalion", "task_force"} and not identified:
                continue
        name = unit_class.name if unit_class else ""
        symbol = "generic"
        heading_deg = None
        altitude_ft = None
        speed_knots = None
        sam_type = None
        label = f"{unit.name_id} {name or unit.kind.replace('_', ' ')}".strip()
        if unit.kind == "battalion":
            symbol = GROUND_SYMBOLS.get(" ".join(name.replace("_", " ").lower().split()), "generic")
            if symbol == "ad" and unit_class:
                sam_type = (sam_types or {}).get(unit_class.number)
                if sam_type:
                    label += f" ({sam_type.label})"
        elif isinstance(unit, FlightUnit):
            symbol = "flight"
            # Saved campaign direction: N, NE, E, ..., NW; 8 means "Here".
            direction = unit.last_direction_code
            if 0 <= direction < 8:
                heading_deg = direction * 45
            altitude_ft = unit.flight_altitude_ft
            speed_knots = flight_campaign_speed_knots(unit, cmp.current_time_ms)
            if side == "friend":
                callsign = unit.callsign_view
                label = str(callsign["name"]) if callsign else f"Flight {unit.campaign_id}"
                if unit.aircraft_name:
                    label += f" · {unit.aircraft_name}"
            elif identified:
                label = unit.aircraft_name or "Unknown flight"
            else:
                label = "Unknown flight"
        append(unit.unit_id, unit.kind, unit.campaign_position, country, side, symbol, label,
               heading_deg=heading_deg, altitude_ft=altitude_ft, speed_knots=speed_knots, sam_type=sam_type)

    for objective in merge_objective_deltas(objectives, deltas, support=support):
        if objective.base.airfield_kind not in {"airbase", "airstrip"}:
            continue
        country = objective.owner
        # Airfield locations are public; ownership still determines their side.
        side = side_for(country)
        if side is None:
            continue
        label = objective.name.strip()
        append(objective.objective_id, "airfield", (objective.base.x, objective.base.y),
               country, side, "ab", label or f"Airfield {objective.camp_id}")
    return {"owner_team_id": owner_team, "items": items}
