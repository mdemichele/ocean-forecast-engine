# Ocean Forecast Engine

A surf and ocean-conditions forecasting engine with a simple web front end. It is built for
Hawaiian breaks, but the spot catalog can point anywhere. It uses **public data only** and
needs no API keys.

It blends several operational spectral wave models, corrects them against live buoy
observations, reconstructs and partitions the buoy's directional spectrum, and transforms
each swell train into breaking surf at a specific break. It then rates conditions using a
multi-model wind ensemble (including ECMWF's machine-learning AIFS) and NOAA tide
predictions.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
# open http://localhost:8000
```

Run every check (tests plus front-end syntax, no network needed):

```bash
scripts/check.sh
```

Working on this with a coding agent? `CLAUDE.md` has the project's rules and layout.

## Maui swell map

The home page (`/`) is a map of Maui showing the direction each swell comes from. The spot
list is at `/spots`.

* Large arrows are the wave trains in the water, up to four at once. Small arrows show the
  same trains at open-water model points, so island shadowing is visible. Color is period.
* Shading is total wave height, all swells and wind waves combined. [RustGIS](https://github.com/opengeos/RustGIS)
  (Apache-2.0) kriges it between the model points and contours it (`app/engine/heightfield.py`).
  It is optional: `pip install -r requirements-map.txt` (Python 3.12+, about 150 MB). Without it
  the map works unshaded. Water far from a model point, like the ʻAuʻau Channel, is left gray.
* Step through 8 days with the slider, or click a swell in the list to follow only that one.
* Heights are raw open-ocean values from NOAA GFS-Wave 0.16° (`app/engine/swellmap.py`), not
  the buoy-corrected ensemble or breaking surf used on the spot pages.
* No paid services, keys or map tiles. [OpenLayers](https://openlayers.org) (BSD-2) is bundled in
  `static/vendor/` (rebuild steps in `ol-entry.js`), and the coastline is a simplified
  [GSHHG](https://www.soest.hawaii.edu/pwessel/gshhg/) (LGPL) extract in `static/geo/`.

## Maui dive map

`/dives` rates eight dive and snorkel sites good, fair or no-go for each daylight hour of the next
seven days, with the best window per day (`app/engine/divemap.py`, sites in `app/dive_sites.json`).

* The line at the top names the next day worth diving: the first with a good window at any site, or a fair one if nothing is good all
  week. The table under the map has each site's best window for each day.
* The worst factor decides: breaking-wave size at the site, wind, and rain over the last 72 hours on the slopes
  above it. Low tide tightens the wave limit at shallow sites. Missing data can lower a rating,
  never raise it.
* The limits are starting guesses, not published standards, and so are each site's `facing` and
  `window`. Tune them against real dives, and say in the PR what you compared.
* Visibility is inferred, not measured. Currents are not covered.
* Open water advisories from the state Department of Health (`app/sources/doh.py`) make the sites they cover no-go today, and
  no better than fair on later days. A site is covered if it is within 1 km of the mapped area. An advisory that can't be placed holds
  every shoreline site at fair. Island-wide ones are only a note at Molokini, which has no streams.
* The advisory feed is the one behind the department's own map and isn't documented. If it fails or changes, the page says it
  couldn't check. Its certificate has expired before (October 2026). Don't turn off certificate checks to get around that.
* Active National Weather Service alerts show as a banner. They do not change the ratings.
* Most positions are from the state's
  [day-use mooring list](https://dlnr.hawaii.gov/dobor/?p=442). Kapalua, Black Rock and Ulua were placed by hand.

### Reef water report card

Below the map, and in each site's details: long-term murkiness, nitrate and phosphorus at the nearest beach
sampled by the volunteers of [Hui O Ka Wai Ola](https://www.huiokawaiola.com). It never changes a dive rating.

* The app reads `app/reef_water.json`, a small summary, and makes no request for it. New data comes out about every three
  months. Download the latest `.tsv` from [hui-reports](https://github.com/brathfon/hui-reports/tree/main/reports/web-export-quarterly-reports),
  then run `python scripts/build_reef_water.py <file>`.
* Low, middle and high are thirds of the Maui beaches sampled in the last three years, by median. They are not state limits.
* A trend needs six years of data and p < 0.01 on a seasonal Kendall test.
* `water_station` in `app/dive_sites.json` picks the beach: the closest with steady sampling through this year. Black Rock's is about
  a mile north, because the closer one stopped in 2018. Molokini has none.
* 22 phosphorus results from April 2024 are dropped. Each is its nitrogen result times the ratio of the two atomic weights,
  which looks like a lab spreadsheet error.
* Data: Hui O Ka Wai Ola Water Quality Data, [doi:10.5281/zenodo.1173717](https://doi.org/10.5281/zenodo.1173717), CC BY 4.0.

## Dive log (beta)

This is a trial. Don't build more on it until boat operators are using it: `python -m app.divelog list` shows how many reports each has sent.

`/log` lets boat operators record what a dive was really like: their overall call, visibility, current, surge, water
temperature and notes (`app/divelog.py`). The newest report at each site shows on the dive map for two days.

```bash
python -m app.divelog add "Aloha Dive Co"      # prints their code once
python -m app.divelog list
python -m app.divelog revoke "Aloha Dive Co"   # keeps their past reports
```

* Anyone who can open the app can read reports. Adding one takes an operator's code, and operators can delete only their own.
* Each report stores what the app says for that site and time, if it's sent within a day of the dive. `/log` shows how often the
  two match, and `/api/dive-log.csv` has everything. Use that to tune the limits in `divemap.py`. Reports never change a rating themselves.
* Reports are saved on the phone first and sent when there's a signal. The page has to be opened before losing it.
* Everything is in one SQLite file, `data/dive_log.sqlite3`, which git ignores. Set `DIVE_LOG_DB` to move it, and back it up.
  Use HTTPS if other people can reach the app, because codes are sent with each report.

## Data sources (all free, keyless)

| What | Source | Notes |
|---|---|---|
| Wave models | [Open-Meteo Marine API](https://open-meteo.com/en/docs/marine-weather-api) | ECMWF WAM (0.25° + native), NOAA WAVEWATCH III / GFS-Wave (0.16° + 0.25°), Météo-France MFWAM, DWD EWAM (Europe only). Wind sea + up to 3 swell partitions, 3-day hindcast + 16-day forecast |
| Wind | [Open-Meteo Forecast API](https://open-meteo.com/en/docs) | ECMWF IFS, **ECMWF AIFS (ML)**, NOAA GFS, DWD ICON, UK Met Office, Météo-France, JMA, CMC GEM |
| Buoys | [NOAA NDBC realtime2](https://www.ndbc.noaa.gov/) | Bulk obs (`.txt`) + directional spectra (`.data_spec`, `.swdir`, `.swdir2`, `.swr1`, `.swr2`) |
| Tides | [NOAA CO-OPS](https://api.tidesandcurrents.noaa.gov/api/prod/) | Harmonic high/low predictions, MLLW |
| Alerts | [NWS API](https://www.weather.gov/documentation/services-web-api) | Active surf, wind, flood and marine alerts, for the dive map |
| Water advisories | [Hawaii DOH Clean Water Branch](https://eha-cloud.doh.hawaii.gov/cwb/) | Open brown water, bacteria and sewage advisories, for the dive map |
| Reef water | [Hui O Ka Wai Ola](https://doi.org/10.5281/zenodo.1173717) | Beach sampling since 2016, CC BY 4.0. Bundled summary, updated by hand each quarter |
| SST / currents | Open-Meteo Marine (best-match ocean model) | |

## How the engine works

```
                ┌──────────── Open-Meteo: 5 wave models (hindcast + forecast) ───────────┐
NDBC buoy obs ──┤ 1. verify each model vs buoy → multiplicative bias, RMSE                │
                │ 2. QC: drop members that fail verification                             │
                │ 3. inverse-MSE weighted ensemble + uncertainty band                    │
                │ 4. nowcast: nudge toward latest buoy obs (12 h e-folding)              │
                └─────────────────────────────┬───────────────────────────────────────────┘
                                              ▼
            swell partitions (wind sea + 3 swells), rescaled to ensemble energy
                                              ▼
  per break: swell window × refraction/obliquity (integrated over directional spread)
             → Komar–Gaudiano breaking height → combine in energy → face / Hawaiian ft
                                              ▼
       wind ensemble (8 models) + NOAA tide curve  →  0–10 rating per hour & per day

NDBC directional spectra → Maximum Entropy Method E(f,θ) → watershed partitioning
                         → observed swell trains (height, period, direction, spread)
```

### 1. Buoy spectral analysis (`app/engine/spectral.py`)
* **Maximum Entropy Method** (Lygre & Krogstad, 1986) reconstructs the full directional
  spectrum E(f, θ) from the first four Fourier coefficients a heave-pitch-roll buoy
  reports. MEM resolves bimodal seas (for example a NW groundswell plus NE trade swell)
  far better than truncated-Fourier or cos-2s estimators. This is covered by a unit test.
* **Watershed partitioning** (Gerling 1992; Hanson & Phillips 2001) links every spectral
  bin to its steepest-ascent neighbour, then merges poorly separated peaks. The result
  is the individual wave trains the buoy actually sees.

### 2. Multi-model ensemble (`app/engine/ensemble.py`)
* Each model's 3-day hindcast is verified against the buoy, hour by hour.
* **Multiplicative bias**: a least-squares ratio through the origin, shrunk toward 1
  with a 12-hour prior. It relaxes back to 1 with lead time (120-hour e-folding).
* **Quality control** rejects members whose bias is pinned at the clip limit with little
  or no correlation. Exact-zero Hs (missing data) is masked.
* **Skill weighting**: inverse corrected mean-square error, the optimal linear blend
  for independent, unbiased errors.
* **Nowcast blending**: the obs/ensemble ratio at the latest buoy report is applied
  with 12-hour exponential decay.
* **Uncertainty**: the weighted member spread is combined with the verified RMSE, and
  the band grows with lead time.

### 3. Nearshore transform (`app/engine/surf.py`)
For each partition: Gaussian directional spread (15° for swell, 30° for wind sea) is
integrated against the break's swell window (soft 12° edges approximate island
shadowing) and a cos(θ − facing) refraction/obliquity term. The result is scaled by the
spot `gain`, then broken with **Komar & Gaudiano (1979)**:
`H_b = 0.39 g^(1/5) (T H0²)^(2/5)`, which captures why long-period swell breaks bigger.
Partitions combine in energy. The face range runs from H_s to H_1/10 (×1.27, Rayleigh).
The Hawaiian scale is taken as half the face height.

### 4. Wind, tide, rating
* Wind: scalar-mean speed, vector-mean direction, model spread. Classified as glassy,
  offshore, cross-offshore, cross-shore, cross-onshore or onshore against each break's
  offshore direction.
* Tide: half-cosine interpolation between NOAA high/low predictions. This works at
  subordinate stations, which don't publish hourly predictions.
* Rating: `10 · size^0.6 · wind^0.5 · period^0.35 · tide^0.1`. Size is judged against
  each break's ideal range.

## API

| Endpoint | Returns |
|---|---|
| `GET /api/spots` | Spot catalog |
| `GET /api/forecast/{spot_id}` | Hourly forecast (surf, swells, wind, tide, rating, power, SST), daily summary, tides, sun, buoy analysis, ensemble skill and verification |
| `GET /api/swell-map` | 3-hourly swell trains and per-point arrows around Maui |
| `GET /api/swell-map/heights` | Wave-height bands for each swell-map frame, as GeoJSON geometry (501 without RustGIS) |
| `GET /api/dive-map` | Hourly ratings, reasons and best windows for Maui dive sites, long-term water sampling, plus active alerts |
| `GET /api/dive-log`, `GET /api/dive-log.csv` | Dive reports, and how the app's ratings compare |
| `POST /api/dive-log`, `DELETE /api/dive-log/{id}` | Add or delete a report. Needs an `X-Operator-Code` header |
| `GET /api/buoy/{id}` | Latest buoy obs, MEM spectrum, partitions, 3-day history |
| `GET /api/health` | Liveness |

Responses are cached in memory: models for 30 minutes, buoys for 10 minutes, tides for 6 hours.

## Adding or tuning a spot

Edit `app/spots.json`. Key fields:

* `model_lat/model_lon`: a deep-water point offshore of the break
* `window`: `[from, to]` swell directions (clockwise) the break is open to
* `facing`: the direction the break faces
* `offshore_wind`: the wind-from direction that blows straight offshore
* `ideal_face_ft`: the size range the break handles well
* `gain`: calibration multiplier. Tune it by comparing forecasts with observed surf
* `buoy`: NDBC station for bias correction (or `null`)
* `tide_station`: NOAA CO-OPS station id

## Forecast archive and verification

Commercial forecasters (Surfline's LOTUS included) get most of their edge from years of
forecasts paired with what actually happened, which they use to calibrate each spot. This
starts that record.

* `python -m app.archive` snapshots every spot (hourly forecast, each wave model's raw Hs,
  buoy history and partitions) to `data/archive/YYYY/MM/DD/HHZ/<spot>.json.gz`.
* `.github/workflows/archive.yml` runs it once a day (11:40 UTC, 1:40 am in Hawaii) and commits to the
  `forecast-archive` branch, keeping `main` code-only. Cron only runs once this is on
  the default branch.
* `python -m app.verify --archive <dir>` scores the ensemble and every raw model against
  the buoys by lead time (bias, MAE, RMSE, forecast/observed ratio).

## Phone widget feed

`app/widget.py` trims a spot's forecast to a few kilobytes: 48 hours, 7 days, coming tides.

* From the app: `GET /api/widget/{spot_id}`
* As a file: `python -m app.widget hookipa --out /tmp/feed`

A phone widget needs an address it can read without a login, so
`.github/workflows/widget-feed.yml` can publish the files to a public repo every 3 hours. It is
separate from this one to keep generated data out of the code. It does nothing until you set it up:

1. Create a public repo with a README (for example `surf-feed`). It holds only the feed.
2. Make a key pair (`ssh-keygen -t ed25519 -f feed_key -N ""`). Add `feed_key.pub` to that repo
   under Settings > Deploy keys, with write access.
3. In this repo, under Settings > Secrets and variables > Actions, add the secret
   `WIDGET_DEPLOY_KEY` (the contents of `feed_key`) and the variables `WIDGET_REPO`
   (`owner/surf-feed`) and `WIDGET_SPOTS` (spot ids separated by spaces). Then delete both key files.
4. Run the workflow once from the Actions tab. The feed is then at
   `https://raw.githubusercontent.com/<owner>/surf-feed/main/<spot_id>.json`.

## Roadmap ideas

* Learn per-spot `gain` and per-model biases by season and direction from the archive
  (a true MOS), then a small learned surf-height model trained on logged sessions.
* Per-partition bias correction (match model swells to observed buoy partitions).
* Spectral refraction with real bathymetry (SWAN or a ray-tracing transfer function per
  break), or PacIOOS SWAN/WW3 Hawaii regional output via ERDDAP.
* CDIP buoys and nearshore wave predictions (MOP) for more stations.
* Swell-arrival tracking: back-propagate observed partitions with deep-water group speed
  to identify storm sources.

## Disclaimer

This is model guidance, not a safety product. Ocean conditions can change rapidly, so
always check conditions in person and heed lifeguards and NWS warnings.

## License

The code is under the [MIT License](LICENSE). These bundled files keep their own terms:

* `static/vendor/ol.js` and `ol.css`: OpenLayers, BSD-2-Clause (`static/vendor/ol-LICENSE.md`)
* `static/geo/hawaii-coast.geojson`: from GSHHG, LGPL
* `app/reef_water.json`: summarized from Hui O Ka Wai Ola data, CC BY 4.0

Live forecast data comes from the sources listed above, each with its own terms of use.
