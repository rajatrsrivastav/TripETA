"""Offline interview demo. Use the two installed environments, never a registry."""

import hashlib
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/tripeta-interview"
SHA = "fb9a0f30b615496cea77f57fba951ce15e675b3928aca78f7aae94a7d2ee3167"


def predict(raw: str) -> dict:
    os.environ.update(
        OMP_NUM_THREADS="1",
        MLFLOW_DISABLE_TELEMETRY="true",
        MLFLOW_DISABLE_AGENT_HINT="1",
        MLFLOW_ENABLE_TRACING="false",
    )
    parsed = subprocess.run(
        [
            str(ROOT / "app/.venv/bin/python"),
            "-B",
            "-c",
            (
                "import sys,json; from rideapp.main import PredictRequest,features; "
                "r=PredictRequest.model_validate_json(sys.stdin.read()); "
                "print(json.dumps([r.pickup_datetime.isoformat(),features(r)]))"
            ),
        ],
        cwd=ROOT,
        input=raw,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if parsed.returncode:
        raise SystemExit(
            "Input rejected or app import failed. Check app/.venv and the request."
        )
    pickup, row = json.loads(parsed.stdout)
    blob = (DATA / "python_model.pkl").read_bytes()
    if hashlib.sha256(blob).hexdigest() != SHA:
        raise SystemExit("Unexpected local model. Stopping before deserialization.")
    import cloudpickle
    import pandas as pd
    from tripmodel.model import LightGBMModel

    model = cloudpickle.loads(blob)
    if not isinstance(model, LightGBMModel):
        raise SystemExit("Expected the saved LightGBM model.")
    frame = pd.DataFrame([row])
    miles = float(model.lookup.fill(frame).iloc[0])
    minutes = float(model.predict(None, frame)[0])
    if not math.isfinite(minutes) or minutes <= 0:
        raise SystemExit("Invalid model output.")
    arrival = datetime.fromisoformat(pickup) + timedelta(minutes=minutes)
    return {
        "features": row,
        "estimated_miles": round(miles, 2),
        "duration_minutes": round(minutes, 2),
        "arrival": arrival.strftime("%H:%M"),
        "model": "trip-duration v1 · local LightGBM",
    }


if __name__ == "__main__":
    request = sys.argv[1] if len(sys.argv) == 2 else (DATA / "input.json").read_text()
    print(json.dumps(predict(request), indent=2, ensure_ascii=False))
