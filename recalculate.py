"""Recalculate the archive and refresh the browser data."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def refresh_dashboard():
    payload = {
        "summary": json.loads((RESULTS / "summary.json").read_text(encoding="utf-8")),
        "csv": {
            str(station): (RESULTS / f"KS{station}_minute_results.csv").read_text(encoding="utf-8-sig")
            for station in (1, 2)
        },
    }
    output = RESULTS / "dashboard-data.js"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(
        "window.earlySignalData = " + json.dumps(payload, allow_nan=False) + ";\n",
        encoding="utf-8",
    )
    temporary.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing-results", action="store_true")
    args = parser.parse_args()
    if not args.existing_results:
        subprocess.run(
            [sys.executable, str(ROOT / "detect.py"), "--data", str(ROOT / "data"),
             "--out", str(RESULTS)],
            check=True,
        )
    refresh_dashboard()
