"""Conservative bounds from the theater's precomputed surface-height grid."""
from array import array
from dataclasses import dataclass
from pathlib import Path
import sys


_SIDE = 256


@dataclass(frozen=True)
class TerrainHeightBounds:
    columns_per_block: int
    rows_per_block: int
    maximum: int
    heights: array

    def height(self, column: int, row: int) -> int:
        x = max(0, min(_SIDE - 1, column // self.columns_per_block))
        y = max(0, min(_SIDE - 1, row // self.rows_per_block))
        return self.heights[y * _SIDE + x]


def read_height_bounds(path: Path, width: int, height: int,
                       sources: tuple[Path, ...]) -> TerrainHeightBounds | None:
    """Read 256² little-endian signed heights; ignore a stale surface cache.

    The native cache is made after leveling and water correction. Its timestamp
    must cover all source files used by the sampler. Interpolation can use a
    vertex across a block edge, so include the east/south neighboring blocks.
    """
    if width != height or width < _SIDE or width % _SIDE:
        return None
    bounds_mtime = path.stat().st_mtime_ns
    if any(source.stat().st_mtime_ns > bounds_mtime for source in sources):
        return None
    data = path.read_bytes()
    if len(data) != _SIDE * _SIDE * 2:
        raise ValueError(f"{path}: invalid height-bound grid size")
    heights = array("h")
    heights.frombytes(data)
    if sys.byteorder != "little":
        heights.byteswap()
    padded = array("i")
    for y in range(_SIDE):
        y1 = min(y + 1, _SIDE - 1)
        for x in range(_SIDE):
            x1 = min(x + 1, _SIDE - 1)
            # A foot of headroom also covers rounding differences in corrections.
            padded.append(1 + max(heights[y * _SIDE + x], heights[y * _SIDE + x1],
                                 heights[y1 * _SIDE + x], heights[y1 * _SIDE + x1]))
    return TerrainHeightBounds(width // _SIDE, height // _SIDE, max(heights) + 1, padded)
