# Ocean Forecast Engine

A surf and ocean-conditions forecasting engine with a simple web front end. It is built for
Hawaiian breaks, but the spot catalog can point anywhere. It uses public data only and
needs no API keys.

> Status: early prototype, work in progress.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
# open http://localhost:8000
```
