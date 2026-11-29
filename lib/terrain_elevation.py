from __future__ import annotations

import logging
import math
import mmap
import re
import struct
import threading
from dataclasses import dataclass
from pathlib import Path

from lib.terrain_leveling import TerrainLeveling, TerrainLevelingError, grid_spacing
from lib.terrain_los_bounds import TerrainHeightBounds, read_height_bounds
from lib.theater_paths import resolve_data_directory_from_theater, resolve_theater_txt_path


logger = logging.getLogger("html_brief_log")

FEET_TO_METERS = 0.3048
DEFAULT_HEIGHTMAP_SIZE = 32768


class TerrainElevationError(RuntimeError):
    """Base error for BMS terrain elevation lookup failures."""


class HeightmapNotFoundError(TerrainElevationError):
    """Raised when the active theater heightmap cannot be resolved."""


class CoordinateOutOfBoundsError(TerrainElevationError):
    """Raised when a BMS coordinate is outside the active theater bounds."""


class HeightmapReadError(TerrainElevationError):
    """Raised when a heightmap sample cannot be read."""


@dataclass(frozen=True)
class HeightmapSpec:
    path: Path
    width: int
    height: int
    max_north_feet: float
    max_east_feet: float


class HeightmapSampler:
    def __init__(self, spec: HeightmapSpec, water_spec: HeightmapSpec | None = None,
                 leveling: TerrainLeveling | None = None):
        self.spec = spec
        self.water_spec = water_spec
        self.leveling = leveling
        self._files = {}
        self._lock = threading.Lock()
        self._los_bounds: TerrainHeightBounds | None = None
        self._los_bounds_loaded = False

    def elevation_feet(self, north_feet: float, east_feet: float) -> int:
        return round(self.surface_elevation_feet(north_feet, east_feet))

    def surface_elevation_feet(self, north_feet: float, east_feet: float) -> float:
        """Unrounded surface height for slope/line-of-sight calculations."""
        if north_feet < 0 or north_feet > self.spec.max_north_feet or east_feet < 0 or east_feet > self.spec.max_east_feet:
            raise CoordinateOutOfBoundsError(
                "Coordinates outside theater bounds: "
                f"north={north_feet:.1f}, east={east_feet:.1f}, "
                f"max_north={self.spec.max_north_feet:.1f}, max_east={self.spec.max_east_feet:.1f}"
            )

        east_ratio = east_feet / self.spec.max_east_feet if self.spec.max_east_feet else 0
        north_ratio = north_feet / self.spec.max_north_feet if self.spec.max_north_feet else 0
        # BMS grid spacing is theater size / sample count, with north flipped.
        pixel_x = east_ratio * self.spec.width
        pixel_y = self.spec.height - 1 - north_ratio * self.spec.height
        pixel_x = max(0, min(self.spec.width - 1, pixel_x))
        pixel_y = max(0, min(self.spec.height - 1, pixel_y))
        x0, y0 = int(pixel_x), int(pixel_y)
        x1, y1 = min(x0 + 1, self.spec.width - 1), min(y0 + 1, self.spec.height - 1)
        dx, dy = pixel_x - x0, pixel_y - y0
        with self._lock:
            h00 = self._surface_height(x0, y0)
            h10 = self._surface_height(x1, y0)
            h01 = self._surface_height(x0, y1)
            h11 = self._surface_height(x1, y1)
        top = h00 + (h10 - h00) * dx
        bottom = h01 + (h11 - h01) * dx
        return top + (bottom - top) * dy

    def _surface_height(self, pixel_x: int, pixel_y: int) -> int:
        terrain = self._read_sample(self.spec, pixel_x, pixel_y)
        if self.leveling is not None:
            terrain = self.leveling.elevation(pixel_x, pixel_y, terrain)
        if self.water_spec is None:
            return terrain
        # Raise each leveled terrain sample to its water cell before interpolation.
        water_x = pixel_x * self.water_spec.width // self.spec.width
        water_y = pixel_y * self.water_spec.height // self.spec.height
        water = self._read_sample(self.water_spec, water_x, water_y)
        return max(terrain, water)

    def surface_grid_height(self, column: int, row: int) -> int:
        """One grid vertex, with the same leveling/water corrections as point lookup."""
        if not (0 <= column < self.spec.width and 0 <= row < self.spec.height):
            raise CoordinateOutOfBoundsError(f"Heightmap vertex outside grid: {column}, {row}")
        with self._lock:
            return self._surface_height(column, row)

    def los_height_bounds(self) -> TerrainHeightBounds | None:
        """Load the small native bounds grid once per sampler, when available."""
        with self._lock:
            if not self._los_bounds_loaded:
                path = _resolve_case_insensitive(self.spec.path.parent, ["LOSMax.raw"])
                if path is not None:
                    sources = [self.spec.path]
                    if self.water_spec is not None:
                        sources.append(self.water_spec.path)
                    if self.leveling is not None:
                        sources.extend(self.leveling.source_paths)
                    try:
                        self._los_bounds = read_height_bounds(path, self.spec.width, self.spec.height, tuple(sources))
                        logger.info("LOS terrain bounds: %s (%s)", path,
                                    "loaded" if self._los_bounds is not None else "stale or incompatible; using fallback")
                    except (OSError, ValueError) as exc:
                        logger.warning("LOS terrain bounds unavailable; using fallback: %s", exc)
                self._los_bounds_loaded = True
            return self._los_bounds

    def _read_sample(self, spec: HeightmapSpec, pixel_x: int, pixel_y: int) -> int:
        offset = (pixel_y * spec.width + pixel_x) * 2
        heightmap = self._files.get(spec.path)
        if heightmap is None:
            try:
                with spec.path.open("rb") as source:
                    heightmap = mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)
            except (OSError, ValueError) as exc:
                raise HeightmapReadError(f"Could not open heightmap {spec.path}: {exc}") from exc
            self._files[spec.path] = heightmap
        try:
            return struct.unpack_from("<h", heightmap, offset)[0]
        except (OSError, struct.error) as exc:
            raise HeightmapReadError(f"Could not read heightmap {spec.path}: {exc}") from exc


_SAMPLER_CACHE: dict[tuple[str, str], HeightmapSampler] = {}
_CACHE_LOCK = threading.Lock()
_THEATER_VALUE_RE = re.compile(r"^\s*([^=]+?)\s*=\s*(.*?)\s*$")


def get_terrain_elevation_feet(
    base_dir: str | Path | None,
    theater_name: str | None,
    north_feet: float,
    east_feet: float,
    theater_size_km: float | None = None,
) -> int:
    sampler = get_heightmap_sampler(base_dir, theater_name, theater_size_km=theater_size_km)
    return sampler.elevation_feet(float(north_feet), float(east_feet))


def get_heightmap_sampler(
    base_dir: str | Path | None,
    theater_name: str | None,
    theater_size_km: float | None = None,
) -> HeightmapSampler:
    if not base_dir or not theater_name:
        raise HeightmapNotFoundError("BMS base directory or theater name is not configured")

    key = (str(Path(base_dir).expanduser().resolve()), str(theater_name).lower())
    with _CACHE_LOCK:
        sampler = _SAMPLER_CACHE.get(key)
        if sampler is None:
            spec = _resolve_heightmap_spec(base_dir, theater_name, theater_size_km)
            sampler = HeightmapSampler(spec, _resolve_water_heightmap_spec(spec),
                                       _resolve_leveling(base_dir, theater_name, spec))
            _SAMPLER_CACHE[key] = sampler
        return sampler


def _resolve_leveling(base_dir, theater_name, spec: HeightmapSpec) -> TerrainLeveling | None:
    leveling = TerrainLeveling(spec.width, spec.height,
                               grid_spacing(spec.max_north_feet, spec.height),
                               grid_spacing(spec.max_east_feet, spec.width))
    packed = _resolve_case_insensitive(spec.path.parent, ["TerrainLevelingData.bin"])
    packed_error = None
    if packed is not None:
        try:
            leveling.load_packed(packed)
            logger.info("Loaded terrain leveling: %s", packed)
            return leveling
        except (OSError, TerrainLevelingError) as exc:
            packed_error = exc
            logger.warning("Terrain leveling cache: %s", exc)
    try:
        objects = resolve_data_directory_from_theater(base_dir, theater_name, "objectdir")
        if objects is None:
            objects = _resolve_case_insensitive(Path(base_dir), ["Data", "TerrData", "Objects"])
        directory = _resolve_case_insensitive(objects, ["TerrainRelatedData"]) if objects else None
        paths = [p for p in directory.iterdir()
                 if p.is_file() and p.name.lower().startswith("tld") and p.suffix.lower() == ".tpb"] if directory else []
        if paths:
            leveling.load_polygons(paths)
            logger.info("Loaded terrain leveling: %s (%d files)", directory, len(paths))
            return leveling
        if packed_error is not None:
            raise TerrainLevelingError(str(packed_error))
    except (OSError, TerrainLevelingError) as exc:
        logging.getLogger("ui_logger").warning("Terrain leveling: %s", exc)
        raise HeightmapReadError(f"Terrain leveling: {exc}") from exc
    return None


def _resolve_heightmap_spec(
    base_dir: str | Path,
    theater_name: str,
    theater_size_km: float | None,
) -> HeightmapSpec:
    theater_txt = resolve_theater_txt_path(base_dir, theater_name)
    if theater_txt is None:
        raise HeightmapNotFoundError(f"Theater.txt could not be resolved for theater {theater_name!r}")

    theater_values = _read_theater_values(theater_txt)
    size_km = _float_or_none(theater_values.get("theater size in km")) or theater_size_km
    if not size_km or size_km <= 0:
        raise HeightmapNotFoundError(f"Theater size is missing from {theater_txt}")

    heightmap_path = _find_heightmap_path(theater_txt.parent)
    width, height = _resolve_heightmap_dimensions(
        heightmap_path,
        _int_or_none(theater_values.get("map size in pixels")),
    )
    max_feet = size_km * 1000 / FEET_TO_METERS
    spec = HeightmapSpec(
        path=heightmap_path,
        width=width,
        height=height,
        max_north_feet=max_feet,
        max_east_feet=max_feet,
    )
    logger.info("Resolved BMS heightmap for %s: %s (%dx%d)", theater_name, heightmap_path, width, height)
    return spec


def _resolve_water_heightmap_spec(terrain_spec: HeightmapSpec) -> HeightmapSpec | None:
    path = _resolve_case_insensitive(terrain_spec.path.parent, ["WaterHeightMap.raw"])
    if path is None:
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise HeightmapReadError(f"Could not stat {path}: {exc}") from exc
    side = math.isqrt(size // 2)
    if (side == 0 or side * side * 2 != size
            or terrain_spec.width % side or terrain_spec.height % side):
        raise HeightmapReadError(f"Invalid water heightmap dimensions: {path}")
    return HeightmapSpec(
        path=path,
        width=side,
        height=side,
        max_north_feet=terrain_spec.max_north_feet,
        max_east_feet=terrain_spec.max_east_feet,
    )


def _read_theater_values(theater_txt: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = theater_txt.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise HeightmapNotFoundError(f"Could not read {theater_txt}: {exc}") from exc
    for line in lines:
        match = _THEATER_VALUE_RE.match(line)
        if match:
            values[match.group(1).strip().lower()] = match.group(2).strip()
    return values


def _find_heightmap_path(newterrain_dir: Path) -> Path:
    path = _resolve_case_insensitive(newterrain_dir, ["HeightMaps", "HeightMap.raw"])
    if path is not None and path.is_file():
        return path
    try:
        for candidate in newterrain_dir.rglob("*"):
            if candidate.is_file() and candidate.name.lower() == "heightmap.raw":
                return candidate
    except OSError:
        pass
    raise HeightmapNotFoundError(f"HeightMap.raw not found under {newterrain_dir}")


def _resolve_heightmap_dimensions(heightmap_path: Path, configured_size: int | None) -> tuple[int, int]:
    if configured_size and configured_size > 0:
        return configured_size, configured_size
    try:
        samples = heightmap_path.stat().st_size // 2
    except OSError as exc:
        raise HeightmapReadError(f"Could not stat {heightmap_path}: {exc}") from exc
    side = int(math.isqrt(samples))
    if side > 0 and side * side == samples:
        return side, side
    logger.warning("Could not infer square heightmap size from %s; using %d", heightmap_path, DEFAULT_HEIGHTMAP_SIZE)
    return DEFAULT_HEIGHTMAP_SIZE, DEFAULT_HEIGHTMAP_SIZE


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


def _float_or_none(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(float(value)) if value not in (None, "") else None
    except ValueError:
        return None


__all__ = [
    "CoordinateOutOfBoundsError",
    "HeightmapNotFoundError",
    "HeightmapReadError",
    "HeightmapSampler",
    "HeightmapSpec",
    "TerrainElevationError",
    "get_heightmap_sampler",
    "get_terrain_elevation_feet",
]
