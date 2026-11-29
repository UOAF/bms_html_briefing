"""Geometric LOS in the theater's flat east/north coordinate system.

Traverse the bilinear terrain grid instead of taking fixed-distance samples.
Each radial bin stores its maximum required target height MSL, retaining
disconnected visible regions and making altitude changes independent of IO.
No atmospheric/refraction or Earth-curvature model.

Grid traversal: Amanatides & Woo (1987),
https://www.eecs.yorku.ca/~amana/research/grid.pdf
"""
from array import array
import base64
from functools import lru_cache
import math
import sys

from lib.terrain_elevation import HeightmapSampler


def _axis(origin, velocity):
    """Initial cell, direction, first crossing and crossing interval (in feet)."""
    cell = math.floor(origin)
    if velocity == 0:
        return cell, 0, math.inf, math.inf
    if velocity < 0:
        if origin == cell:
            cell -= 1
        return cell, -1, (cell - origin) / velocity, -1 / velocity
    return cell, 1, (cell + 1 - origin) / velocity, 1 / velocity


def _resume_axis(origin, velocity, distance):
    position = origin + velocity * distance
    nearest = round(position)
    # A block crossing must enter the next cell despite floating-point drift.
    if abs(position - nearest) < 1e-9:
        position = nearest
    cell, direction, crossing, interval = _axis(position, velocity)
    return cell, direction, distance + crossing, interval


def _interval(horizon, observer, start, end, height, linear, quadratic):
    """Horizon and maximum required height over one bilinear ray segment.

    Along a straight ray the surface is h(u) = height + linear*u + quadratic*u²,
    with u measured from start. Check endpoints and any interior maxima of both
    h and (h-observer)/distance; grid crossings alone can miss a saddle's crest.
    """
    length = end - start
    if start == 0:
        # Below a raised observer the initial slope tends to negative infinity.
        horizon = linear if height == observer else -math.inf
        required_start = height
    else:
        required_start = observer + horizon * start
    last_height = height + length * (linear + quadratic * length)
    horizon = max(horizon, (last_height - observer) / end)
    highest = max(height, last_height)
    if quadratic < 0:
        # Numerator of the slope derivative, evaluated at the segment start.
        derivative = linear * start - (height - observer)
        if derivative > 0 and derivative + quadratic * length * (2 * start + length) < 0:
            root_squared = -derivative / quadratic
            offset = root_squared / (math.sqrt(start * start + root_squared) + start)
            crest = height + offset * (linear + quadratic * offset)
            horizon = max(horizon, (crest - observer) / (start + offset))
        if linear > 0 and linear + 2 * quadratic * length < 0:
            highest = max(highest, height - linear * linear / (4 * quadratic))
    # Positive slopes project highest at the far end; negative slopes project
    # highest at the blocker itself (or at the start for a previous blocker).
    return horizon, max(required_start, highest, observer + horizon * end)


def _ray(sampler, read, ground, observer, north, east, dn, de, radius, cells, output, offset,
         terrain_ceiling, altitude_ceiling, bounds):
    spec = sampler.spec
    limit = radius
    for origin, direction, extent in ((north, dn, spec.max_north_feet),
                                       (east, de, spec.max_east_feet)):
        if direction > 0:
            limit = min(limit, (extent - origin) / direction)
        elif direction < 0:
            limit = min(limit, -origin / direction)
    gx = east / spec.max_east_feet * spec.width
    gy = spec.height - 1 - north / spec.max_north_feet * spec.height
    vx, vy = de * spec.width / spec.max_east_feet, -dn * spec.height / spec.max_north_feet
    x, sx, next_x, delta_x = _axis(gx, vx)
    y, sy, next_y, delta_y = _axis(gy, vy)
    bin_width = radius / cells
    bin_index, bin_end = 0, bin_width
    start, horizon, required = 0.0, -math.inf, -math.inf
    visited = 0
    while start < limit:
        if horizon > 0:
            projected = observer + horizon * start
            if projected > altitude_ceiling:
                # Every remaining bin is hidden at all supported altitudes.
                return visited
            if projected >= terrain_ceiling:
                # The obstruction line is above the supplied terrain bound and
                # keeps rising. No later terrain can raise this horizon.
                while bin_end <= limit:
                    required = max(required, observer + horizon * bin_end)
                    if required > altitude_ceiling:
                        break
                    output[offset + bin_index] = required
                    bin_index += 1
                    if bin_index == cells:
                        break
                    bin_end = radius if bin_index + 1 == cells else (bin_index + 1) * bin_width
                return visited
        jump = False
        end = min(next_x, next_y, limit)
        if bounds is not None and math.isfinite(horizon):
            bx, by = x // bounds.columns_per_block, y // bounds.rows_per_block
            block_end = limit
            if vx:
                edge = (bx + (vx > 0)) * bounds.columns_per_block
                block_end = min(block_end, (edge - gx) / vx)
            if vy:
                edge = (by + (vy > 0)) * bounds.rows_per_block
                block_end = min(block_end, (edge - gy) / vy)
            if block_end <= start:
                x, sx, next_x, delta_x = _resume_axis(gx, vx, start)
                y, sy, next_y, delta_y = _resume_axis(gy, vy, start)
                continue
            if bounds.height(x, y) <= observer + horizon * (start if horizon >= 0 else block_end):
                end, jump = block_end, True
        # The outermost north/east strips use the edge vertex, just like the
        # point sampler. Duplicate corners make these strips constant across.
        hidden = jump
        if not jump:
            x0, x1 = max(0, min(spec.width - 1, x)), max(0, min(spec.width - 1, x + 1))
            y0, y1 = max(0, min(spec.height - 1, y)), max(0, min(spec.height - 1, y + 1))
            h00, h10, h01, h11 = read(x0, y0), read(x1, y0), read(x0, y1), read(x1, y1)
            visited += 1
            # A bilinear surface never exceeds its highest corner.
            hidden = max(h00, h10, h01, h11) <= observer + horizon * (start if horizon >= 0 else end)
        if not hidden:
            dx = max(0.0, min(1.0, gx + vx * start - x))
            dy = max(0.0, min(1.0, gy + vy * start - y))
            cross = h11 - h10 - h01 + h00
            height = h00 + (h10 - h00) * dx + (h01 - h00) * dy + cross * dx * dy
            if start == 0:
                height = ground  # Keep the origin consistent with point lookup.
            linear = (h10 - h00 + cross * dy) * vx + (h01 - h00 + cross * dx) * vy
            quadratic = cross * vx * vy
        while start < end:
            stop = min(end, bin_end)
            if hidden:
                needed = observer + horizon * (stop if horizon >= 0 else start)
            else:
                horizon, needed = _interval(horizon, observer, start, stop, height, linear, quadratic)
                length = stop - start
                height += length * (linear + quadratic * length)
                linear += 2 * quadratic * length
            required = max(required, needed)
            start = stop
            if stop == bin_end:
                output[offset + bin_index] = required
                bin_index += 1
                if bin_index == cells:
                    return visited
                bin_end = radius if bin_index + 1 == cells else (bin_index + 1) * bin_width
                required = -math.inf
        if jump:
            x, sx, next_x, delta_x = _resume_axis(gx, vx, start)
            y, sy, next_y, delta_y = _resume_axis(gy, vy, start)
            continue
        # Amanatides–Woo grid traversal; advance both axes at corner crossings.
        if end == next_x:
            x += sx
            next_x += delta_x
        if end == next_y:
            y += sy
            next_y += delta_y
    return visited


def terrain_los_profile(sampler: HeightmapSampler, north: float, east: float, radius: float,
                        *, bearings: int = 360, cells: int = 512,
                        observer_height_ft: float = 0,
                        terrain_ceiling_ft: float | None = None,
                        altitude_ceiling_ft: float | None = None,
                        use_height_bounds: bool = True):
    """Yield progress, then a little-endian float32 minimum-altitude grid.

    Each bin conservatively covers its full radial interval along the sector's
    center ray, clockwise from north. Terrain between rays remains unsampled.
    Unavailable terrain is +infinity, never treated as clear line of sight.
    The observer height is above the corrected surface at the ring center.

    Optional MSL limits allow early termination. The terrain ceiling is a
    caller-supplied upper bound on the surface, including leveling and water.
    An altitude ceiling preserves visibility only up to that target altitude;
    bins guaranteed hidden throughout that range may be left at +infinity.
    Fresh native bounds override the supplied terrain ceiling when available.
    """
    if not all(math.isfinite(v) for v in (north, east, radius)) or radius <= 0:
        raise ValueError("LOS coordinates/radius")
    if not 1 <= bearings <= 1440 or not 1 <= cells <= 1024:
        raise ValueError("LOS resolution")
    if not math.isfinite(observer_height_ft) or observer_height_ft < 0:
        raise ValueError("LOS observer height")
    if any(value is not None and not math.isfinite(value)
           for value in (terrain_ceiling_ft, altitude_ceiling_ft)):
        raise ValueError("LOS height limits")
    ground = sampler.surface_elevation_feet(north, east)
    observer = ground + observer_height_ft
    terrain_ceiling = math.inf if terrain_ceiling_ft is None else terrain_ceiling_ft
    altitude_ceiling = math.inf if altitude_ceiling_ft is None else altitude_ceiling_ft
    bounds = sampler.los_height_bounds() if use_height_bounds else None
    if bounds is not None:
        terrain_ceiling = bounds.maximum
    # Reuse shared vertices, including across neighboring rays, without holding
    # an entire theater/ring in memory. The cache belongs to this calculation.
    read = lru_cache(maxsize=65536)(sampler.surface_grid_height)
    thresholds = array("f", [math.inf]) * (bearings * cells)
    visited = 0
    yield {"current": 0, "total": bearings}
    for bearing in range(bearings):
        angle = (bearing + 0.5) * math.tau / bearings
        dn, de = math.cos(angle), math.sin(angle)
        # Exact cardinal rays should not drift outside a theater boundary.
        dn, de = (0.0 if abs(dn) < 1e-14 else dn), (0.0 if abs(de) < 1e-14 else de)
        visited += _ray(sampler, read, ground, observer, north, east, dn, de, radius, cells,
                        thresholds, bearing * cells, terrain_ceiling, altitude_ceiling, bounds)
        if (bearing + 1) % 8 == 0 or bearing + 1 == bearings:
            yield {"current": bearing + 1, "total": bearings}
    if sys.byteorder != "little":
        thresholds.byteswap()
    yield {"result": {
        "bearings": bearings, "cells": cells, "radius_ft": radius,
        "center": [east, north], "ground_ft": ground, "observer_ft": observer,
        "terrain_ceiling_ft": terrain_ceiling if math.isfinite(terrain_ceiling) else None,
        "altitude_ceiling_ft": altitude_ceiling_ft, "terrain_bounds": bounds is not None,
        "terrain_cells": visited, "terrain_samples": read.cache_info().misses,
        "cell_width_ft": radius / cells,
        "minimum_altitude_f32": base64.b64encode(thresholds.tobytes()).decode("ascii"),
    }}
