"""Live decision-accuracy evaluation (calls Groq). Writes data/eval_results.json, shown in the UI's Evaluation tab.

Usage:  python scripts/evaluate.py [--pause 15]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Windows terminals with an old code page would crash on "→" / "·" in the report; print them safely instead.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

from app.evaluation import RESULTS_PATH, run_evaluation  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pause", type=float, default=15.0, help="seconds between cases (Groq free tier = 8k TPM)")
    args = ap.parse_args()

    report = run_evaluation(
        pause_s=args.pause,
        on_progress=lambda i, n, name: print(f"[{i}/{n}] {name}", flush=True),
    )
    print()
    for c in report["cases"]:
        mark = "PASS" if c["passed"] else "FAIL"
        print(f"{mark}  {c['expected']:<18} -> {c['actual']:<18} {c['reason_codes']}  ({c['latency_ms']} ms)  {c['name']}")
        if c.get("missing_reasons"):
            print(f"      missing reason codes: {c['missing_reasons']}")
    print(f"\n{report['passed']}/{report['total']} passed · decision accuracy {report['decision_accuracy']}% · "
          f"full accuracy {report['full_accuracy']}% · {report['duration_s']}s")
    print(f"Saved → {RESULTS_PATH}")
    sys.exit(0 if report["passed"] == report["total"] else 1)


if __name__ == "__main__":
    main()
