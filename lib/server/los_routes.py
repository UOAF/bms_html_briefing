from __future__ import annotations

import json
from collections import OrderedDict
import logging
import math
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from lib.terrain_elevation import TerrainElevationError, get_heightmap_sampler
from lib.terrain_los import terrain_los_profile

logger = logging.getLogger("html_brief_log")
logger_ui = logging.getLogger("ui_logger")

# Each default profile contains about 1 MiB of encoded threshold data.
_CACHE_LIMIT = 64
_PROFILE_OPTIONS = dict(bearings=360, cells=512, observer_height_ft=30,
                        terrain_ceiling_ft=30000, altitude_ceiling_ft=50000)


class LosRequest(BaseModel):
    theater: str = Field(min_length=1, max_length=200)
    north_ft: float = Field(ge=0, allow_inf_nan=False)
    east_ft: float = Field(ge=0, allow_inf_nan=False)
    radius_ft: float = Field(gt=0, le=20_000_000, allow_inf_nan=False)


def register_los_routes(app: FastAPI) -> None:
    # Retain completed geometry profiles across regenerated map documents.
    # The sampler identifies the loaded terrain, water, leveling and bounds.
    # Only the event loop accesses this cache; terrain work runs in threads.
    profiles = OrderedDict()

    @app.post("/api/map/los")
    async def map_los(payload: LosRequest, request: Request):
        cfg = app.state.bms_cfg
        if cfg is None or payload.theater.casefold() != cfg.theater.casefold():
            logger_ui.warning("LOS unavailable: theater mismatch")
            raise HTTPException(409, "LOS unavailable: theater mismatch")
        try:
            sampler = await run_in_threadpool(
                get_heightmap_sampler, cfg.base_dir, cfg.theater,
                theater_size_km=getattr(cfg, "theater_size_km", None),
            )
            spec = sampler.spec
            if (payload.north_ft > spec.max_north_feet or payload.east_ft > spec.max_east_feet
                    or payload.radius_ft > math.hypot(spec.max_north_feet, spec.max_east_feet)):
                raise HTTPException(422, "LOS outside theater")
        except TerrainElevationError as exc:
            logger.warning("LOS unavailable: %s", exc)
            logger_ui.warning("LOS unavailable: %s", exc)
            raise HTTPException(404, "LOS unavailable") from exc

        async def stream():
            started = time.perf_counter()
            settings = _PROFILE_OPTIONS.copy()
            key = (sampler, payload.north_ft, payload.east_ft, payload.radius_ft, tuple(settings.items()))
            cached = profiles.get(key)
            if cached is not None:
                profiles.move_to_end(key)
                logger.info("LOS reused: %s, north=%.1f east=%.1f radius=%.1fft",
                            payload.theater, payload.north_ft, payload.east_ft, payload.radius_ft)
                yield json.dumps({"result": cached}, allow_nan=False) + "\n"
                return
            profile = terrain_los_profile(sampler, payload.north_ft, payload.east_ft, payload.radius_ft,
                                          **settings)
            try:
                while not await request.is_disconnected():
                    # Work in bounded chunks. Disconnects stop the calculation
                    # after the current chunk, without blocking other routes.
                    item = await run_in_threadpool(next, profile, None)
                    if item is None:
                        break
                    if "result" in item:
                        profiles[key] = item["result"]
                        profiles.move_to_end(key)
                        while len(profiles) > _CACHE_LIMIT:
                            profiles.popitem(last=False)
                    yield json.dumps(item, allow_nan=False) + "\n"
                    if "result" in item:
                        logger.info("LOS completed in %.2fs: %s, north=%.1f east=%.1f radius=%.1fft rays=%d",
                                    time.perf_counter() - started, payload.theater,
                                    payload.north_ft, payload.east_ft, payload.radius_ft, item["result"]["bearings"])
                        break
            except Exception as exc:
                logger.exception("LOS calculation failed")
                logger_ui.warning("LOS unavailable: %s", exc)
                yield json.dumps({"error": "LOS unavailable"}) + "\n"
            finally:
                profile.close()

        return StreamingResponse(stream(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store"})
