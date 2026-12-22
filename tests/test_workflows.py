"""Keep GitHub Actions inside the free plan: 2,000 minutes a month for private repos.

This limits what the workflows can use. It can't see the account's billing settings.
"""
from pathlib import Path

import pytest
import yaml

FILES = sorted((Path(__file__).parent.parent / ".github" / "workflows").glob("*.y*ml"))
MAX_TIMEOUT = 10
# Leaves room for test runs and other private repos, which share the same allowance.
MAX_SCHEDULED_MINUTES = 1600


def _load(path):
    wf = yaml.safe_load(path.read_text())
    return wf, wf[True]  # YAML 1.1 reads the key `on` as True


def _count(field, size):
    """How many values a cron field matches: '5', '1,2', '*' or '*/3'."""
    if field == "*":
        return size
    if field.startswith("*/"):
        return len(range(0, size, int(field[2:])))
    assert all(part.isdigit() for part in field.split(",")), f"teach this test to read {field!r}"
    return len(field.split(","))


def _runs_per_month(cron):
    minute, hour, *_ = cron.split()  # day fields are ignored, which can only overcount
    return _count(minute, 60) * _count(hour, 24) * 31


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_every_job_is_short_and_on_a_standard_runner(path):
    for name, job in _load(path)[0]["jobs"].items():
        assert job.get("timeout-minutes", 360) <= MAX_TIMEOUT, f"{name} needs a short timeout-minutes"
        assert job["runs-on"] == "ubuntu-latest", f"{name} must use the standard Linux runner"
        assert "strategy" not in job, f"{name}: a matrix multiplies minutes"


def test_scheduled_jobs_fit_the_free_minutes_even_if_every_run_hangs():
    total = 0
    for path in FILES:
        wf, on = _load(path)
        crons = on.get("schedule", []) if isinstance(on, dict) else []
        runs = sum(_runs_per_month(s["cron"]) for s in crons)
        total += runs * sum(j["timeout-minutes"] for j in wf["jobs"].values())
    assert 0 < total <= MAX_SCHEDULED_MINUTES, f"worst case is {total} minutes a month"
