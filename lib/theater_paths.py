from __future__ import annotations

import logging
import re
from pathlib import Path

from openchart.vendor.opencam.theater import (
    TheaterDataError,
    load_magnetic_variation_grid,
    resolve_theater_data_paths,
)

logger = logging.getLogger("html_brief_log")

_CENTER_PATTERNS = {
    "center_latitude": re.compile(r"^\s*center\s+latitude\s*=\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE),
    "center_longitude": re.compile(r"^\s*center\s+longitude\s*=\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE),
    "theater_size_km": re.compile(r"^\s*theater\s+size\s+in\s+km\s*=\s*(\d+(?:\.\d+)?)", re.IGNORECASE),
}


def _definition_dir(base_dir: str | Path | None) -> Path | None:
    if not base_dir:
        return None
    return Path(base_dir).expanduser() / "Data" / "TerrData" / "TheaterDefinition"


def _split_rel_path(value: str) -> list[str]:
    return [part for part in re.split(r"[\\/]+", value.strip().strip("\"'")) if part]


def _resolve_case_insensitive(root: Path, rel_parts: list[str]) -> Path | None:
    current = root
    for part in rel_parts:
        candidate = current / part
        if candidate.exists():
            current = candidate
            continue
        try:
            current = next(child for child in current.iterdir() if child.name.lower() == part.lower())
        except (FileNotFoundError, NotADirectoryError, PermissionError, StopIteration):
            return None
    return current


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:
        logger.warning("Failed to read theater file %s: %s", path, exc)
        return []


def read_theater_list(base_dir: str | Path | None) -> tuple[list[str], Path | None]:
    definition_dir = _definition_dir(base_dir)
    if definition_dir is None:
        return [], None
    for filename in ("theater.lst", "Theater.lst"):
        path = definition_dir / filename
        if path.is_file():
            lines = _read_lines(path)
            logger.debug("Loaded theater list from %s entries=%d", path, len(lines))
            return lines, path
    logger.debug("Theater list not found under %s", definition_dir)
    return [], None


def resolve_theater_tdf_path(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> Path | None:
    if not base_dir or not theater_name:
        return None
    list_lines, _ = read_theater_list(base_dir)
    wanted_suffix = f"{theater_name}.tdf".lower()
    data_root = Path(base_dir).expanduser() / "Data"
    for raw_line in list_lines:
        text = raw_line.strip()
        if not text or text.startswith(";"):
            continue
        rel_parts = _split_rel_path(text)
        if not rel_parts or rel_parts[-1].lower() != wanted_suffix:
            continue
        resolved = _resolve_case_insensitive(data_root, rel_parts)
        if resolved is not None and resolved.is_file():
            logger.debug("Resolved theater TDF for %s: %s", theater_name, resolved)
            return resolved
    logger.debug("Theater TDF not found for %s", theater_name)
    return None


def resolve_theater_data_root(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> Path | None:
    """Return the support-data root consumed by OpenChart.

    Stock theaters keep their TDF under ``Data/TerrData/TheaterDefinition`` and
    use ``Data`` as the root. Add-on theaters keep it directly under an add-on
    folder's ``TheaterDefinition`` directory and use that add-on folder.
    """
    tdf_path = resolve_theater_tdf_path(base_dir, theater_name)
    if tdf_path is None:
        return None
    definition_parent = tdf_path.parent.parent
    if definition_parent.name.casefold() == "terrdata":
        return definition_parent.parent
    return definition_parent


def read_tdf_value(
    base_dir: str | Path | None,
    theater_name: str | None,
    key: str,
) -> tuple[str | None, Path | None]:
    tdf_path = resolve_theater_tdf_path(base_dir, theater_name)
    if tdf_path is None:
        return None, None
    key_l = key.lower()
    for raw_line in _read_lines(tdf_path):
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if not line.lower().startswith(key_l):
            continue
        parts = line.split(None, 1)
        value = parts[1] if len(parts) > 1 else ""
        value = value.lstrip("= ").strip().strip("\"'")
        logger.debug("Resolved %s from %s: %s", key, tdf_path, value)
        return value or None, tdf_path
    logger.debug("Key %s not found in %s", key, tdf_path)
    return None, tdf_path


def magnetic_variation_for_steerpoints(base_dir, theater_name, steerpoints):
    """Use the chart grid's signed variation at each DTC campaign position."""
    root = resolve_theater_data_root(base_dir, theater_name)
    if root is None:
        return {}
    try:
        paths = resolve_theater_data_paths(root)
        if paths is None or paths.magnetic_variation_path is None:
            return {}
        grid = load_magnetic_variation_grid(paths.magnetic_variation_path)
    except (OSError, UnicodeError, TheaterDataError) as exc:
        logger.warning("Magnetic variation: %s", exc)
        return {}
    variations = {}
    for point in steerpoints:
        try:
            variations[str(point.number)] = grid.variation_at_campaign_position(
                float(point.coord_x), float(point.coord_y),
            )
        except (TypeError, ValueError, IndexError):
            continue
    return variations


def resolve_data_directory_from_theater(
    base_dir: str | Path | None,
    theater_name: str | None,
    key: str,
) -> Path | None:
    """Resolve a declared data directory; do not replace a broken declaration."""
    value, _ = read_tdf_value(base_dir, theater_name, key)
    if not value or not base_dir:
        return None
    resolved = _resolve_case_insensitive(
        Path(base_dir).expanduser() / "Data", _split_rel_path(value),
    )
    if resolved is None or not resolved.is_dir():
        raise FileNotFoundError(f"{key}: {value}")
    return resolved.resolve()


def resolve_campaign_folder_from_theater(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> Path | None:
    campaigndir, _ = read_tdf_value(base_dir, theater_name, "campaigndir")
    if not campaigndir or not base_dir:
        return None
    resolved = _resolve_case_insensitive(
        Path(base_dir).expanduser() / "Data",
        _split_rel_path(campaigndir),
    )
    if resolved is not None and resolved.is_dir():
        return resolved
    return None


def resolve_target_folder_from_theater(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> Path | None:
    datadir, _ = read_tdf_value(base_dir, theater_name, "3ddatadir")
    if not datadir or not base_dir:
        return None
    resolved = _resolve_case_insensitive(
        Path(base_dir).expanduser() / "Data",
        _split_rel_path(datadir) + ["KoreaObj"],
    )
    if resolved is not None and resolved.exists():
        logger.debug("Resolved target folder for %s: %s", theater_name, resolved)
        return resolved
    logger.debug("Target folder not found for %s (3ddatadir=%s)", theater_name, datadir)
    return None


def resolve_theater_txt_path(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> Path | None:
    terraindir, _ = read_tdf_value(base_dir, theater_name, "terraindir")
    if not terraindir or not base_dir:
        return None
    resolved = _resolve_case_insensitive(
        Path(base_dir).expanduser() / "Data",
        _split_rel_path(terraindir) + ["NewTerrain", "Theater.txt"],
    )
    if resolved is not None and resolved.is_file():
        logger.debug("Resolved Theater.txt for %s: %s", theater_name, resolved)
        return resolved
    logger.debug("Theater.txt not found for %s (terraindir=%s)", theater_name, terraindir)
    return None


def read_theater_center(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> tuple[float | None, float | None, Path | None]:
    info = read_theater_map_info(base_dir, theater_name)
    return info["center_latitude"], info["center_longitude"], info["source_path"]


def read_theater_map_info(
    base_dir: str | Path | None,
    theater_name: str | None,
) -> dict[str, float | Path | None]:
    theater_txt_path = resolve_theater_txt_path(base_dir, theater_name)
    if theater_txt_path is None:
        return {
            "center_latitude": None,
            "center_longitude": None,
            "theater_size_km": None,
            "source_path": None,
        }

    center_latitude: float | None = None
    center_longitude: float | None = None
    theater_size_km: float | None = None
    for raw_line in _read_lines(theater_txt_path):
        if center_latitude is None:
            match = _CENTER_PATTERNS["center_latitude"].match(raw_line)
            if match:
                center_latitude = float(match.group(1))
        if center_longitude is None:
            match = _CENTER_PATTERNS["center_longitude"].match(raw_line)
            if match:
                center_longitude = float(match.group(1))
        if theater_size_km is None:
            match = _CENTER_PATTERNS["theater_size_km"].match(raw_line)
            if match:
                theater_size_km = float(match.group(1))
        if center_latitude is not None and center_longitude is not None and theater_size_km is not None:
            break

    logger.debug(
        "Parsed theater map info for %s: lat=%r lng=%r size_km=%r file=%s",
        theater_name,
        center_latitude,
        center_longitude,
        theater_size_km,
        theater_txt_path,
    )
    return {
        "center_latitude": center_latitude,
        "center_longitude": center_longitude,
        "theater_size_km": theater_size_km,
        "source_path": theater_txt_path,
    }


__all__ = [
    "magnetic_variation_for_steerpoints",
    "read_theater_center",
    "read_theater_map_info",
    "read_theater_list",
    "read_tdf_value",
    "resolve_campaign_folder_from_theater",
    "resolve_target_folder_from_theater",
    "resolve_theater_data_root",
    "resolve_theater_tdf_path",
    "resolve_theater_txt_path",
]
