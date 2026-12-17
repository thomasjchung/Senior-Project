"""
Run the whole ML pipeline, in order, writing progress to results/status.json
(shown in the app's ML tab) and logs to results/*.log.

    cd backend
    nohup python -m ml.run_all > ml/results/run_all.out 2>&1 &

Options:
    --steps dataset,meta_label,optimize,evaluate   run a subset
    --trials N --final-trials N                    optimizer budget
    --no-lockbox                                   stop before evaluate (keeps the lockbox unseen)
"""
import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timezone

from ml import config
from ml.common import log, setup_logging

STEPS = ["dataset", "meta_label", "optimize", "evaluate"]
STATUS = config.RESULTS_DIR / "status.json"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save(status: dict) -> None:
    config.RESULTS_DIR.mkdir(exist_ok=True)
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, indent=1))
    tmp.replace(STATUS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", default=",".join(STEPS))
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--final-trials", type=int, default=120)
    ap.add_argument("--no-lockbox", action="store_true")
    args = ap.parse_args()
    steps = [s for s in args.steps.split(",") if s and not (args.no_lockbox and s == "evaluate")]
    unknown = set(steps) - set(STEPS)
    if unknown:
        raise SystemExit(f"unknown steps {unknown}; choose from {STEPS}")

    setup_logging("run_all")
    status = {"running": True, "pid": os.getpid(), "started_at": now(), "finished_at": None,
              "steps": [{"name": s, "state": "pending"} for s in steps]}
    save(status)

    for entry in status["steps"]:
        entry.update(state="running", started_at=now())
        save(status)
        t = time.time()
        log.info("=== %s ===", entry["name"])
        try:
            if entry["name"] == "dataset":
                from ml import dataset
                sys.argv = ["dataset"]
                dataset.main()
            elif entry["name"] == "meta_label":
                from ml import meta_label
                meta_label.main()
            elif entry["name"] == "optimize":
                from ml import optimize
                sys.argv = ["optimize", "--trials", str(args.trials), "--final-trials", str(args.final_trials)]
                optimize.main()
            elif entry["name"] == "evaluate":
                from ml import evaluate
                evaluate.main()
            entry.update(state="done")
        except BaseException as e:  # SystemExit from a step is a failure too
            entry.update(state="failed", error=f"{type(e).__name__}: {e}")
            log.error("%s failed:\n%s", entry["name"], traceback.format_exc())
        entry.update(finished_at=now(), seconds=round(time.time() - t))
        save(status)
        if entry["state"] == "failed":
            break

    status.update(running=False, finished_at=now())
    save(status)


if __name__ == "__main__":
    main()
