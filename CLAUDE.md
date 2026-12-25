# Ocean Forecast Engine

Surf forecasts for Hawaiian breaks: a Python/FastAPI engine and a plain JavaScript front
end with no build step. The README explains the science, the API and the scheduled jobs.
Read the section for the part you are changing.

## Done means the check passes

```bash
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt  # once
scripts/check.sh
```

Run `scripts/check.sh` before every commit. It needs Node for the front-end syntax check but
no network, and CI runs the same file. If you change behavior, add or update a test that
would have failed before your change.

`tests/test_known_sea.py` is the main one: it runs the whole engine against a made-up sea
whose right answer is known. If it fails, assume the engine is wrong, not the test. Never
loosen its tolerance to get a pass.

The check does not look at the page. For front-end changes, also run
`uvicorn app.main:app --reload`, open `/`, `/dives`, `/spots`, `/spot/hookipa` and `/breakdown/hookipa`,
and look for console errors. This needs network access to the data sources below.

## Where things are

| Path | What it does |
|---|---|
| `app/sources/` | Fetches from Open-Meteo, NDBC buoys and NOAA tides. All requests go through `http.fetch`, which caches and retries |
| `app/engine/forecast.py` | Assembles a spot forecast from everything else. Start here |
| `app/engine/` (rest) | The math: ensemble, spectra, surf height, wind, tide, rating |
| `app/spots.json` | The spot catalog. Fields are explained in the README |
| `app/engine/divemap.py`, `app/dive_sites.json` | Dive map ratings and sites. Water advisories come from `app/sources/doh.py` |
| `scripts/build_reef_water.py`, `app/reef_water.json` | Reef water report card. The JSON is generated: rerun the script, don't edit it |
| `app/divelog.py`, `static/divelog.js` | Boat operator dive log, in beta. Fix bugs, but don't extend it until operators use it. SQLite storage, operator codes, offline queue |
| `app/archive.py`, `app/verify.py` | Daily snapshots, and scoring them against the buoys |
| `app/widget.py` | Small feed for the phone widget |
| `static/` | Front end. `static/vendor/ol.js` is generated: rebuild it from `ol-entry.js`, don't edit it |

## Rules

- **Free, keyless data only.** Don't add a paid service or anything that needs an API key.
- **`main` holds code only.** Forecast data goes to the `forecast-archive` branch, written by the
  archive job. Never merge that branch into `main` or rewrite its history: old forecasts
  can't be fetched again.
- **This repo is public.** Never commit keys, operator codes or personal data. The widget feed is
  a separate repo that holds only what `app/widget.py` writes.
- **Sources fail independently.** Losing wind, tides or a buoy must still give a forecast. Only
  the wave models are required.
- **Saved formats have readers.** Raise `SCHEMA` in `archive.py` or `widget.py` when a field
  changes meaning or goes away. `verify.py` must still read old snapshots.
- **Stay inside GitHub's free Actions minutes.** Every job needs a short `timeout-minutes` and a
  standard Linux runner. `tests/test_workflows.py` enforces this and caps the scheduled jobs.
- **Be polite to the free APIs.** Keep the caching, and fetch spots one at a time in batch jobs.

- **Dive reports are people's data.** They live in `data/`, which git ignores. Never commit them, and never change old ones in a migration
  without a backup.

## Easy to get wrong

- Directions are degrees true and say where swell or wind comes **from**. A window of `[270, 40]`
  wraps through north, so compare angles with `surf.ang_diff`.
- The engine works in meters and UTC. Feet and local time are for output.
- Swell map heights are raw model values. Spot pages use the buoy-corrected ensemble. They are
  not meant to match.
- Dive ratings are a safety hint. Missing data must never make one better, and the worst factor decides.
- Reef water levels are months old and compare beaches with each other. Keep them out of the dive ratings.
- Don't change a spot's `gain` by feel. Use archived forecasts or observed surf, and say
  which in the PR.

## Working here

- One change per branch and PR. Don't push to `main`.
- In the PR, say what changed, how you checked it and what you couldn't check.
- When a mistake is likely to happen again, add a test for it. If a test can't catch it, add a
  line here.
