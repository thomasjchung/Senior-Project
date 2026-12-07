"""Read-only view of the offline ML results (the scripts run separately; see ml/README.md)."""
import json
import os

from flask import Blueprint, jsonify

from ml import config

bp = Blueprint("ml", __name__, url_prefix="/api/ml")
FILES = ("dataset", "meta_label", "optimize", "evaluation")


def _read(name: str):
    path = config.RESULTS_DIR / f"{name}.json"
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


@bp.get("/results")
def results():
    status = _read("status")
    if status and status.get("running") and not _alive(status.get("pid")):
        status["running"] = False
        status["stale"] = True  # the process died without finishing
    log_tail = []
    log_path = config.RESULTS_DIR / "run_all.log"
    if log_path.exists():
        log_tail = log_path.read_text(errors="replace").splitlines()[-15:]
    explore = _read("explore")
    if explore:
        # The per-day series and full strategy definitions are only needed offline
        explore["variants"] = [{k: v for k, v in row.items() if k not in ("daily_r", "strategy")}
                               for row in explore["variants"]]
    return jsonify({"status": status, "log_tail": log_tail, "explore": explore,
                    **{name: _read(name) for name in FILES}})
