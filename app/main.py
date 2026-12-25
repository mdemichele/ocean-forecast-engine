"""FastAPI app: JSON API + static web front end."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .engine import breakdown, divemap, forecast, heightfield, swellmap
from .sources import http
from . import divelog, widget

ROOT = Path(__file__).resolve().parent.parent
SPOTS = json.loads((Path(__file__).parent / "spots.json").read_text())["spots"]
SPOT_INDEX = {s["id"]: s for s in SPOTS}

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await http.close()


app = FastAPI(title="Ocean Forecast Engine", version="0.1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/api/spots")
async def spots():
    return SPOTS


@app.get("/api/forecast/{spot_id}")
async def spot_forecast(spot_id: str):
    spot = SPOT_INDEX.get(spot_id)
    if not spot:
        raise HTTPException(404, f"unknown spot '{spot_id}'")
    try:
        return await forecast.spot_forecast(spot)
    except Exception as exc:
        logging.exception("forecast failed for %s", spot_id)
        raise HTTPException(502, f"upstream data unavailable: {exc}") from exc


@app.get("/api/breakdown/{spot_id}")
async def spot_breakdown(spot_id: str):
    return breakdown.build(await spot_forecast(spot_id))


@app.get("/api/swell-map")
async def swell_map():
    try:
        return await swellmap.maui()
    except Exception as exc:
        logging.exception("swell map failed")
        raise HTTPException(502, f"upstream data unavailable: {exc}") from exc


@app.get("/api/swell-map/heights")
async def swell_map_heights():
    data = await swell_map()
    try:
        return await asyncio.to_thread(heightfield.build, data)
    except heightfield.Unavailable as exc:
        raise HTTPException(501, str(exc)) from exc
    except Exception as exc:
        logging.exception("height shading failed")
        raise HTTPException(500, f"height shading failed: {exc}") from exc


@app.get("/api/dive-map")
async def dive_map():
    try:
        out = await divemap.maui()
    except Exception as exc:
        logging.exception("dive map failed")
        raise HTTPException(502, f"upstream data unavailable: {exc}") from exc
    try:
        out["reports"] = await asyncio.to_thread(divelog.latest_by_site, datetime.now(timezone.utc))
    except Exception:  # the forecast matters more than the log
        logging.exception("dive log unavailable")
        out["reports"] = None
    return out


def _operator(code: str | None) -> dict:
    op = divelog.operator_for(code)
    if not op:
        raise HTTPException(401, "That operator code isn't valid")
    return op


@app.get("/api/dive-log")
def dive_log():
    return {"sites": [{"id": k, "name": v} for k, v in divelog.SITES.items()], "reports": divelog.reports(), "score": divelog.score()}


@app.get("/api/dive-log.csv")
def dive_log_csv():
    return Response(divelog.to_csv(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="maui-dive-log.csv"'})


@app.get("/api/dive-log/me")
def dive_log_me(x_operator_code: str | None = Header(default=None)):
    return {"operator": _operator(x_operator_code)["name"]}


@app.post("/api/dive-log", status_code=201)
async def add_dive_report(report: divelog.Report, x_operator_code: str | None = Header(default=None)):
    op = await asyncio.to_thread(_operator, x_operator_code)
    try:
        if saved := await asyncio.to_thread(divelog.get, str(report.id), op["id"]):
            return saved
        said = await forecast._safe(divemap.snapshot(report.site, report.dived_at), "dive log snapshot")
        return await asyncio.to_thread(divelog.save, report, op["id"], said)
    except divelog.Conflict as exc:
        raise HTTPException(409, "That report id is already in use") from exc


@app.delete("/api/dive-log/{report_id}", status_code=204)
def delete_dive_report(report_id: UUID, x_operator_code: str | None = Header(default=None)):
    if not divelog.delete(str(report_id), _operator(x_operator_code)["id"]):
        raise HTTPException(404, "No report of yours has that id")


@app.get("/api/buoy/{buoy_id}")
async def buoy(buoy_id: str):
    if not buoy_id.isalnum() or len(buoy_id) > 8:
        raise HTTPException(400, "invalid buoy id")
    rep = await forecast.buoy_report(buoy_id)
    if not rep:
        raise HTTPException(404, "no recent data for this buoy")
    payload = forecast._buoy_payload(rep)
    payload["history"] = [
        {"time": forecast._iso(o["time"]), "hs_m": o["hs"], "tp_s": o["tp"], "dir": o["dir"]} for o in rep["history"]
    ]
    return payload


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/widget/{spot_id}")
async def widget_feed(spot_id: str):
    return widget.feed(await spot_forecast(spot_id))


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
@app.get("/spots")
@app.get("/dives")
@app.get("/log")
async def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/spot/{spot_id}")
@app.get("/breakdown")
@app.get("/breakdown/{spot_id}")
async def spot_page(spot_id: str | None = None):
    return FileResponse(ROOT / "static" / "index.html")
