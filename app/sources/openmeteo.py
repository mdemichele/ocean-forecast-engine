"""Open-Meteo clients: multi-model spectral wave guidance and multi-model 10 m wind.

Wave models (all run operationally by national centres, redistributed by Open-Meteo):
  * ecmwf_wam025      - ECMWF WAM 0.25 deg (IFS-coupled). Total sea only on Open-Meteo.
  * ecmwf_wam         - ECMWF WAM native resolution.
  * ncep_gfswave016   - NOAA WAVEWATCH III (GFS-Wave) 0.16 deg; wind sea + 3 swell partitions.
  * ncep_gfswave025   - NOAA WAVEWATCH III (GFS-Wave) 0.25 deg global.
  * meteofrance_wave  - Meteo-France MFWAM; wind sea + 2 swell partitions.
  * dwd_ewam          - DWD EWAM (European domain only; ignored when empty).

Wind models include ECMWF's machine-learning model AIFS alongside physics NWP.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .http import fetch

MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

WAVE_MODELS = [
    "ecmwf_wam025",
    "ecmwf_wam",
    "ncep_gfswave016",
    "ncep_gfswave025",
    "meteofrance_wave",
    "dwd_ewam",
]

WIND_MODELS = [
    "ecmwf_ifs025",
    "ecmwf_aifs025_single",
    "gfs_seamless",
    "icon_seamless",
    "ukmo_seamless",
    "meteofrance_seamless",
    "jma_seamless",
    "gem_seamless",
]

WAVE_VARS = [
    "wave_height", "wave_direction", "wave_period", "wave_peak_period",
    "wind_wave_height", "wind_wave_direction", "wind_wave_period",
    "swell_wave_height", "swell_wave_direction", "swell_wave_period",
    "secondary_swell_wave_height", "secondary_swell_wave_direction", "secondary_swell_wave_period",
    "tertiary_swell_wave_height", "tertiary_swell_wave_direction", "tertiary_swell_wave_period",
]

WIND_VARS = ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m"]

MODEL_TTL = 30 * 60

# The map needs wind sea + 3 swell partitions, which only NOAA's model provides.
MAP_MODEL = "ncep_gfswave016"


def parse_times(times: list[str]) -> list[datetime]:
    return [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in times]


def split_models(hourly: dict, models: list[str], variables: list[str]) -> dict[str, dict[str, list]]:
    """Turn Open-Meteo's ``{var}_{model}`` columns into ``{model: {var: [...]}}``.

    Models / variables that are entirely null (not provided for this grid point) are dropped.
    """
    out: dict[str, dict[str, list]] = {}
    for m in models:
        cols = {}
        for v in variables:
            col = hourly.get(f"{v}_{m}")
            if col is not None and any(x is not None for x in col):
                cols[v] = col
        if cols:
            out[m] = cols
    return out


async def marine_ensemble(lat: float, lon: float, past_days: int = 3, forecast_days: int = 16) -> dict:
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(WAVE_VARS),
        "models": ",".join(WAVE_MODELS),
        "past_days": past_days,
        "forecast_days": forecast_days,
        "timezone": "GMT",
        "cell_selection": "sea",
    }
    data = await fetch(MARINE_URL, params, ttl=MODEL_TTL, as_json=True)
    hourly = data["hourly"]
    return {
        "grid": {"lat": data.get("latitude"), "lon": data.get("longitude")},
        "times": parse_times(hourly["time"]),
        "models": split_models(hourly, WAVE_MODELS, WAVE_VARS),
    }


async def marine_points(points: list[tuple[float, float]], forecast_days: int, past_days: int = 0) -> list[dict]:
    """One wave model at many points in a single request (columns have no model suffix)."""
    params = {
        "latitude": ",".join(str(lat) for lat, _ in points),
        "longitude": ",".join(str(lon) for _, lon in points),
        "hourly": ",".join(v for v in WAVE_VARS if not v.startswith("wave_")),
        "models": MAP_MODEL,
        "past_days": past_days,
        "forecast_days": forecast_days,
        "timezone": "GMT",
        "cell_selection": "sea",
    }
    data = await fetch(MARINE_URL, params, ttl=MODEL_TTL, as_json=True)
    return data if isinstance(data, list) else [data]


async def marine_extras(lat: float, lon: float, forecast_days: int = 16) -> dict:
    """Sea-surface temperature and surface currents (best-match ocean model)."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "sea_surface_temperature,ocean_current_velocity,ocean_current_direction",
        "forecast_days": forecast_days,
        "timezone": "GMT",
        "cell_selection": "sea",
    }
    data = await fetch(MARINE_URL, params, ttl=MODEL_TTL, as_json=True)
    hourly = data["hourly"]
    return {
        "times": parse_times(hourly["time"]),
        "sst": hourly.get("sea_surface_temperature"),
        "current_speed": hourly.get("ocean_current_velocity"),
        "current_dir": hourly.get("ocean_current_direction"),
    }


async def wind_ensemble(lat: float, lon: float, past_days: int = 1, forecast_days: int = 16) -> dict:
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(WIND_VARS),
        "models": ",".join(WIND_MODELS),
        "past_days": past_days,
        "forecast_days": forecast_days,
        "wind_speed_unit": "kn",
        "daily": "sunrise,sunset",
        "timezone": "GMT",
    }
    data = await fetch(WEATHER_URL, params, ttl=MODEL_TTL, as_json=True)
    hourly = data["hourly"]
    daily = data.get("daily", {})
    # Sunrise/sunset are near-identical across models; take the first model that has them.
    sun = []
    for m in WIND_MODELS:
        rises, sets = daily.get(f"sunrise_{m}"), daily.get(f"sunset_{m}")
        if rises and sets:
            sun = [
                {"sunrise": r + "Z", "sunset": s + "Z"}
                for r, s in zip(rises, sets) if r and s
            ]
            break
    return {
        "times": parse_times(hourly["time"]),
        "models": split_models(hourly, WIND_MODELS, WIND_VARS),
        "sun": sun,
    }


async def weather_points(points: list[tuple[float, float]], past_days: int, forecast_days: int) -> list[dict]:
    """Best-match wind (knots) and rain (mm per hour) at many points in a single request."""
    params = {
        "latitude": ",".join(str(lat) for lat, _ in points),
        "longitude": ",".join(str(lon) for _, lon in points),
        "hourly": "wind_speed_10m,wind_direction_10m,precipitation",
        "past_days": past_days,
        "forecast_days": forecast_days,
        "wind_speed_unit": "kn",
        "timezone": "GMT",
    }
    data = await fetch(WEATHER_URL, params, ttl=MODEL_TTL, as_json=True)
    return data if isinstance(data, list) else [data]
