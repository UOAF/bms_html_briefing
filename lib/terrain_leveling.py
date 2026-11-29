"""Sparse terrain-sample corrections, applied before water and interpolation."""
from __future__ import annotations

from array import array
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import re
import struct


class TerrainLevelingError(ValueError):
    """Invalid terrain-leveling data."""


_RECORD = struct.Struct("<IH2xIh2x")
_FLOAT = struct.Struct("<f")
_BLOCK = 64
_UNSET = -32768


def _single(value: float) -> float:
    return _FLOAT.unpack(_FLOAT.pack(value))[0]


@dataclass(frozen=True)
class LevelingPatch:
    source: int
    height: float
    keep: float
    points: tuple[tuple[float, float], ...]  # north/east feet
    bounds: tuple[int, int, int, int]  # inclusive column/row bounds


class TerrainLeveling:
    def __init__(self, width: int, height: int, north_step: float, east_step: float):
        self.width, self.height = width, height
        self.north_step, self.east_step = north_step, east_step
        self._samples: dict[tuple[int, int], array] = {}
        self._patches: dict[tuple[int, int], list[LevelingPatch]] = {}
        self.source_paths: tuple[Path, ...] = ()
        # Cache polygon membership, independent of raw terrain/water values.
        self._matching = lru_cache(maxsize=65536)(self._find_patches)

    def load_packed(self, path: Path) -> None:
        data = path.read_bytes()
        if len(data) % _RECORD.size:
            raise TerrainLevelingError(f"{path}: invalid record size")
        samples: dict[tuple[int, int], array] = {}
        for index, _tile, _tile_index, elevation in _RECORD.iter_unpack(data):
            if index >= self.width * self.height:
                raise TerrainLevelingError(f"{path}: sample index {index}")
            if elevation <= -2000:
                continue
            row, column = divmod(index, self.width)
            key = (column // _BLOCK, row // _BLOCK)
            block = samples.get(key)
            if block is None:
                block = samples[key] = array("h", [_UNSET]) * (_BLOCK * _BLOCK)
            # Later records replace earlier corrections to the same sample.
            block[(row % _BLOCK) * _BLOCK + column % _BLOCK] = elevation
        self._samples = samples
        self.source_paths = tuple(dict.fromkeys((*self.source_paths, path)))

    def load_polygons(self, paths: list[Path]) -> None:
        patches: dict[tuple[int, int], list[LevelingPatch]] = {}
        for source, path in enumerate(sorted(paths, key=lambda p: p.name.casefold())):
            try:
                entries = _parse(path.read_text(encoding="utf-8-sig"))
                for entry in _messages(entries, "terrain_level_data"):
                    level = _number(entry, "terrain_level", 0)
                    if not -32768 <= level <= 32767:
                        raise TerrainLevelingError("height outside int16")
                    for polygon in _messages(entry, "terrain_level_polygon"):
                        percent = _number(polygon, "terrain_leveling_percentage", 100)
                        if not 0 <= percent <= 100:
                            raise TerrainLevelingError("percentage outside 0..100")
                        points = tuple(
                            (_number(point, "sim_grid_pos_x", 0), _number(point, "sim_grid_pos_y", 0))
                            for point in _messages(polygon, "terrain_level_point")
                        )
                        if len(points) < 3:
                            continue
                        north, east = zip(*points)
                        # The authored scan is limited to 500 samples beyond
                        # each polygon's lower bound; the last row/column is skipped.
                        n0 = math.floor(_single(min(north) / self.north_step))
                        e0 = math.floor(_single(min(east) / self.east_step))
                        n1 = min(n0 + 500, math.ceil(max(north) / self.north_step))
                        e1 = min(e0 + 500, math.ceil(max(east) / self.east_step))
                        bounds = (max(0, e0), max(0, self.height - 1 - n1),
                                  min(self.width - 2, e1), min(self.height - 2, self.height - 1 - n0))
                        x0, y0, x1, y1 = bounds
                        keep = _single(1 - _single(percent * _single(0.01)))
                        patch = LevelingPatch(source, level, keep, points, bounds)
                        for by in range(y0 // _BLOCK, y1 // _BLOCK + 1):
                            for bx in range(x0 // _BLOCK, x1 // _BLOCK + 1):
                                patches.setdefault((bx, by), []).append(patch)
            except (OSError, UnicodeError, ValueError, OverflowError) as exc:
                raise TerrainLevelingError(f"{path}: {exc}") from exc
        self._patches = patches
        self.source_paths = tuple(dict.fromkeys((*self.source_paths, *paths)))
        self._matching.cache_clear()

    def elevation(self, column: int, row: int, raw: int) -> int:
        key = (column // _BLOCK, row // _BLOCK)
        block = self._samples.get(key)
        if block is not None:
            value = block[(row % _BLOCK) * _BLOCK + column % _BLOCK]
            if value != _UNSET:
                return value
        if key not in self._patches:
            return raw
        for patch in self._matching(column, row):
            # Authored blends use single precision and truncate toward zero.
            delta = _single(raw - patch.height)
            raw = int(_single(_single(delta * patch.keep) + patch.height))
        return raw

    def _find_patches(self, column: int, row: int) -> tuple[LevelingPatch, ...]:
        north = _single((self.height - 1 - row) * self.north_step)
        east = _single(column * self.east_step)
        found = []
        source = None
        for patch in self._patches.get((column // _BLOCK, row // _BLOCK), ()):
            x0, y0, x1, y1 = patch.bounds
            if (patch.source != source and x0 <= column <= x1 and y0 <= row <= y1
                    and _contains(patch.points, north, east)):
                found.append(patch)
                source = patch.source  # First covering polygon wins within a file.
        return tuple(found)


def _contains(points: tuple[tuple[float, float], ...], north: float, east: float) -> bool:
    inside = False
    a, b = points[-1]
    for c, d in points:
        cross = (c - a) * (east - b) - (d - b) * (north - a)
        if cross == 0 and min(a, c) <= north <= max(a, c) and min(b, d) <= east <= max(b, d):
            return True
        if (b > east) != (d > east) and north < a + (east - b) * (c - a) / (d - b):
            inside = not inside
        a, b = c, d
    return inside


# Numeric protobuf-text subset used by the leveling files. Parse nested messages
# structurally so one malformed file cannot silently change polygon boundaries.
_TOKEN = re.compile(r"\s+|\#[^\n]*|//[^\n]*|/\*[\s\S]*?\*/|[A-Za-z_][\w]*"
                    r"|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|[{}<>:;,]")


def _parse(text: str) -> dict:
    tokens = []
    offset = 0
    while offset < len(text):
        match = _TOKEN.match(text, offset)
        if match is None:
            raise TerrainLevelingError(f"invalid token at offset {offset}")
        token = match.group()
        if not token.isspace() and not token.startswith(("#", "//", "/*")):
            tokens.append(token)
        offset = match.end()
    position = 0

    def message(end=None, depth=0):
        nonlocal position
        if depth > 8:
            raise TerrainLevelingError("message nesting")
        fields = {}
        while position < len(tokens) and tokens[position] != end:
            name = tokens[position]
            position += 1
            if not re.fullmatch(r"[A-Za-z_]\w*", name) or position == len(tokens):
                raise TerrainLevelingError("invalid field")
            colon = tokens[position] == ":"
            if colon:
                position += 1
            if position == len(tokens):
                raise TerrainLevelingError(f"missing value: {name}")
            token = tokens[position]
            position += 1
            if token in ("{", "<"):
                value = message("}" if token == "{" else ">", depth + 1)
            elif colon:
                value = _single(float(token))
                if not math.isfinite(value):
                    raise TerrainLevelingError(f"non-finite value: {name}")
            else:
                raise TerrainLevelingError(f"missing colon: {name}")
            fields.setdefault(name, []).append(value)
            if position < len(tokens) and tokens[position] in (",", ";"):
                position += 1
        if end is not None:
            if position == len(tokens):
                raise TerrainLevelingError("unclosed message")
            position += 1
        return fields

    return message()


def _messages(node: dict, key: str) -> list[dict]:
    values = node.get(key, [])
    if any(not isinstance(value, dict) for value in values):
        raise TerrainLevelingError(f"expected message: {key}")
    return values


def _number(node: dict, key: str, default: float) -> float:
    values = node.get(key, [default])
    if len(values) != 1 or not isinstance(values[0], (float, int)):
        raise TerrainLevelingError(f"expected number: {key}")
    return values[0]


def grid_spacing(extent_feet: float, samples: int) -> float:
    """Match the authored grid's single-precision conversion from meters."""
    meters = round(extent_feet * 0.3048)
    return _single(_single(meters / samples) * _single(100 / 30.48))
