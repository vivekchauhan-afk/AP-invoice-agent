"""Decision-accuracy evaluation harness (same idea as davs-dynamics' 26-case evaluate.py).

Runs every scenario in samples/manifest.json, in order, against a FRESH temporary ledger (the live demo
ledger is never touched), then a re-upload of the happy-path PDF (must be caught as a duplicate).
A case passes only if the decision matches AND every expected reason code is present.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from app.config import settings
from app.database import LedgerDB
from app.pipeline import run_invoice_pipeline_stream
from app.seed_data import seed_database

RESULTS_PATH = settings.data_dir / "eval_results.json"

_state: dict[str, Any] = {"status": "idle", "progress": 0, "total": 0, "current": None, "error": None}
_lock = threading.Lock()


def _consume(stream) -> dict[str, Any]:
    completed: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    for chunk in stream:
        lines = chunk.strip().split("\n")
        if len(lines) < 2:
            continue
        event = lines[0].removeprefix("event: ").strip()
        data = json.loads(lines[1].removeprefix("data: "))
        if event == "completed":
            completed = data
        elif event == "pipeline_error":
            error = data.get("error")
    if completed is None:
        raise RuntimeError(error or "stream ended without a result")
    return completed


def run_evaluation(pause_s: float = 15.0, on_progress: Optional[Callable[[int, int, str], None]] = None) -> dict[str, Any]:
    manifest = json.loads((settings.samples_dir / "manifest.json").read_text(encoding="utf-8"))
    cases = [
        {"name": m["title"], "file": m["filename"], "expected": m["expected_decision"],
         "expected_reasons": m.get("expected_reasons", []), "badge": m.get("badge")}
        for m in manifest
    ]
    cases.append({
        "name": "Re-upload of the happy-path PDF (same bytes, renamed)",
        "file": manifest[0]["filename"], "expected": "REJECT_DUPLICATE",
        "expected_reasons": ["DUPLICATE_CONFIRMED"], "badge": "Regression", "reupload": True,
    })
    cases.append({
        "name": "Not an invoice — vendor meeting notes sent to the AP inbox",
        "file": "regression/not_an_invoice_meeting_notes.pdf", "expected": "REJECT_INCOMPLETE",
        "expected_reasons": ["NOT_AN_INVOICE"], "badge": "Regression",
    })

    tmp_dir = Path(tempfile.mkdtemp(prefix="ap_eval_"))
    db = LedgerDB(db_path=tmp_dir / "eval.db")
    seed_database(db, reset=True)
    results = []
    started = time.perf_counter()
    try:
        for i, case in enumerate(cases, 1):
            if on_progress:
                on_progress(i, len(cases), case["name"])
            src = settings.samples_dir / case["file"]
            path = src
            if case.get("reupload"):
                path = tmp_dir / f"forwarded_copy_{case['file']}"
                shutil.copy(src, path)
            t0 = time.perf_counter()
            try:
                out = _consume(run_invoice_pipeline_stream(pdf_path=path, db=db))
                dec = out["decision"]
                actual, reasons = dec["decision"], dec.get("reason_codes", [])
                missing = [r for r in case["expected_reasons"] if r not in reasons]
                models = sorted({t["model"] for t in out.get("llm_traces", [])})
                results.append({
                    **{k: case[k] for k in ("name", "file", "expected", "expected_reasons", "badge")},
                    "actual": actual,
                    "reason_codes": reasons,
                    "missing_reasons": missing,
                    "decision_correct": actual == case["expected"],
                    "passed": actual == case["expected"] and not missing,
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "models": models,
                    "explanation_source": dec.get("explanation_source"),
                    "summary": dec.get("executive_summary", "")[:400],
                })
            except Exception as exc:  # noqa: BLE001
                results.append({
                    **{k: case[k] for k in ("name", "file", "expected", "expected_reasons", "badge")},
                    "actual": "ERROR", "reason_codes": [], "missing_reasons": case["expected_reasons"],
                    "decision_correct": False, "passed": False, "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "models": [], "summary": f"{type(exc).__name__}: {exc}",
                })
            if i < len(cases) and pause_s > 0:
                time.sleep(pause_s)  # stay inside Groq's 8k tokens-per-minute free tier
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    passed = sum(r["passed"] for r in results)
    report = {
        "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "total": len(results),
        "passed": passed,
        "decision_accuracy": round(sum(r["decision_correct"] for r in results) / len(results) * 100, 1),
        "full_accuracy": round(passed / len(results) * 100, 1),
        "duration_s": round(time.perf_counter() - started, 1),
        "cases": results,
    }
    RESULTS_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def load_results() -> Optional[dict[str, Any]]:
    if RESULTS_PATH.exists():
        return json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    return None


def eval_state() -> dict[str, Any]:
    with _lock:
        return dict(_state)


def start_background_eval() -> bool:
    with _lock:
        if _state["status"] == "running":
            return False
        _state.update(status="running", progress=0, total=0, current=None, error=None)

    def progress(i: int, n: int, name: str) -> None:
        with _lock:
            _state.update(progress=i, total=n, current=name)

    def worker() -> None:
        try:
            run_evaluation(on_progress=progress)
            with _lock:
                _state.update(status="idle", current=None)
        except Exception as exc:  # noqa: BLE001
            with _lock:
                _state.update(status="error", error=f"{type(exc).__name__}: {exc}")

    threading.Thread(target=worker, daemon=True).start()
    return True
