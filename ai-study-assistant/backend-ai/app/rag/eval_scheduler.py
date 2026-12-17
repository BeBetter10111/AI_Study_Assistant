"""Periodic RAGAS evaluation (the `ragas-eval` docker compose service).

    python -m app.rag.eval_scheduler            # loop forever
    python -m app.rag.eval_scheduler --once     # run the jobs once and exit

Each job is the normal CLI (app.rag.evaluation / app.kids.evaluation) run in a subprocess, so a crash or a
memory spike in one run never kills the scheduler. A job whose dataset file does not exist is skipped.

Schedule (see RAGAS_SCHEDULE_* in app/config.py):
  RAGAS_SCHEDULE_HOUR >= 0  -> every day at that hour in RAGAS_SCHEDULE_TZ (pick an off-peak hour: the judge
                               shares the GPU with real users)
  RAGAS_SCHEDULE_HOUR = -1  -> every RAGAS_SCHEDULE_INTERVAL_H hours
"""
from __future__ import annotations

import argparse
import logging
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import List, Optional, Sequence

from app.config import settings

log = logging.getLogger("ragas-scheduler")


def resolve_tz(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # unknown name or no tz database in the image
        log.warning("Time zone %r not available, using UTC", name)
        return timezone.utc


def next_run(now: datetime, hour: int, interval_h: float) -> datetime:
    """Next run time after `now` (timezone-aware): daily at `hour`, or `now + interval_h` when hour < 0."""
    if hour < 0:
        return now + timedelta(hours=max(interval_h, 0.1))
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def build_jobs(base_dir: Path = Path(".")) -> List[List[str]]:
    """Command lines to run, one per dataset that exists."""
    out_dir = settings.ragas_output_dir
    specs = [
        ("app.rag.evaluation", settings.ragas_eval_set, settings.ragas_eval_args),
        ("app.kids.evaluation", settings.ragas_kids_eval_set, settings.ragas_kids_eval_args),
    ]
    jobs = []
    for module, dataset, extra in specs:
        if not dataset:
            continue
        if not (base_dir / dataset).is_file():
            log.warning("Skipping %s: dataset %s not found", module, dataset)
            continue
        jobs.append([sys.executable, "-m", module, dataset, "--tag", "scheduled", "--out-dir", out_dir,
                     *shlex.split(extra)])
    return jobs


def run_jobs() -> int:
    """Run every job; return the number that failed."""
    jobs = build_jobs()
    if not jobs:
        log.warning("No evaluation dataset found; nothing to run")
    failed = 0
    for cmd in jobs:
        log.info("Running: %s", shlex.join(cmd))
        started = time.monotonic()
        try:
            rc = subprocess.run(cmd, timeout=settings.ragas_job_timeout_h * 3600).returncode
        except subprocess.TimeoutExpired:
            rc = -1
            log.error("Timed out after %.1f h", settings.ragas_job_timeout_h)
        log.info("Finished (exit %s) in %.0f s", rc, time.monotonic() - started)
        failed += rc != 0
    return failed


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run the RAGAS evaluations on a schedule.")
    ap.add_argument("--once", action="store_true", help="Run the jobs once and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.once:
        return 1 if run_jobs() else 0

    tz = resolve_tz(settings.ragas_schedule_tz)
    if settings.ragas_run_on_start:
        run_jobs()
    while True:
        now = datetime.now(tz)
        when = next_run(now, settings.ragas_schedule_hour, settings.ragas_schedule_interval_h)
        log.info("Next evaluation at %s", when.isoformat(timespec="minutes"))
        time.sleep(max((when - now).total_seconds(), 0))
        run_jobs()


if __name__ == "__main__":
    sys.exit(main())
