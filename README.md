# TripETA

TripETA estimates **minutes from pickup to drop-off** for a New York City yellow taxi ride. A rider can supply two taxi zones and a pickup time. The meter's final `trip_distance` is unknown at pickup. Using it to train a predictor would leak information from the future. Instead, the model carries a table of historical zone-pair medians fitted on the training window alone.

**Serving status.** The recorded local LightGBM example predicts **63.45 minutes** from JFK Airport to Times Square at 17:05 New York time on Friday, May 3, 2024. This is a synthetic request, with no observed arrival to score. Current AWS model identity and availability are unverified. The local run registered a challenger and left champion unset.

## How a prediction reaches the rider

```mermaid
flowchart TD
  subgraph Offline["Offline training and evaluation"]
    TLC["Monthly TLC trips"] --> F["Dagster trip_features"]
    F --> C{"feature_contract passes?"}
    C -->|yes| T["training_set: split by month"]
    T -->|earlier months| M["Fit distance lookup and LightGBM"]
    M --> R["MLflow registered candidate"]
    R --> E["eval_report vs champion or fitted baseline"]
    T -->|last month| E
    E --> G{"beats_champion passes?"}
    G -->|yes| A["challenger alias"]
    A -->|separate approved promotion| P["champion alias"]
  end
  subgraph Inference["Request paths"]
    Q["Zones and pickup time"] --> X["App validation and feature conversion"]
    X -->|local CLI or browser| L["Pinned local model artifact"]
    X -->|API with SERVING_URL| S["Serving loads selected MLflow version"]
    P -->|default alias| S
    L --> Y["Duration in minutes"]
    S -->|valid prediction| Y
    X -->|serving unset or unavailable| B["App fallback: 12.25 min"]
  end
```

The [Dagster assets](pipelines/src/labpipes/defs/) implement the warehouse path, including ingestion, quality checks and feature construction. The recorded experiment used a separate local TLC Parquet training path and SQLite-backed MLflow. Its driver, data and registry are outside this checkout. The two paths share the [model implementation](pipelines/src/tripmodel/model.py).

## What the model knows at pickup

The [v1 contract](contracts/features.yaml) defines the following fields. The [app](app/src/rideapp/main.py) converts timezone-aware pickup timestamps to New York time and treats naive timestamps as local.

| Field | Type and meaning |
|---|---|
| `pickup_zone_id`, `dropoff_zone_id` | Integers 1–263, categorical in LightGBM |
| `pickup_hour` | Small integer 0–23 |
| `pickup_dow` | Small integer 0–6, Sunday = 0 |
| `est_distance_miles` | Optional double precision estimate. The app maps a pre-trip `trip_distance_miles` estimate here. Otherwise use the training pair median, then the pickup-zone median of pair medians, then the overall median of pair medians. |
| `duration_min` | Label only, double precision, greater than 0 and at most 180 minutes |
| `trip_month` | Partition key only, char(7) |

The feature table excludes all twelve forbidden fields: `dropoff_at`, `trip_distance`, `fare_amount`, `extra`, `mta_tax`, `tip_amount`, `tolls_amount`, `improvement_surcharge`, `total_amount`, `congestion_surcharge`, `airport_fee` and `payment_type`.

The **fitted baseline** looks up median duration by pickup zone, drop-off zone and hour. Missing groups fall back to zone pair, pickup zone and finally the global training median. **LightGBM** optimizes absolute error using the five inputs above. Its registry version number is independent of the algorithm labels in the source.

## Recorded local evaluation

Training used January–March 2024. Holding out the following month tests later rides without letting April influence the fitted lookup. MAE is the mean absolute difference between predicted and actual duration. Lower is better.

| Measure | Recorded value |
|---|---:|
| Training trips | 9,452,511 |
| April 2024 holdout trips | 3,476,140 |
| Training zone pairs | 35,681 |
| Fitted baseline MAE | 3.9563 min |
| LightGBM MAE | 3.6369 min |
| MAE reduction relative to baseline | 0.3193 min (8.07%, calculated before rounding) |
| Single-row in-process prediction p95 | 0.7206 ms |

| Overlapping April slices | MAE (minutes) |
|---|---:|
| Both endpoints in Manhattan | 3.1528 |
| Pickup hour 00–05 | 2.6157 |
| Either endpoint in airport zones 1, 132 or 138 | 5.9773 |
| Outer area, pickup outside Manhattan and outside airport zones | 7.4243 |

The overall error understates error on outer-area pickups. One holdout month cannot establish year-round accuracy. The p95 times calls on an already loaded model. Browser startup, Python imports, artifact loading and HTTP overhead are outside that measurement. No browser cold-start percentile was recorded.

### What passed

The [pipeline](pipelines/src/labpipes/defs/training.py) registers a candidate before evaluation. The [blocking checks](contracts/mlflow.yaml) protect feature validity and challenger publication. Both `feature_contract` and `beats_champion` passed in this run. With no champion, the comparison used the fitted baseline. The run required at least 0.25 minutes of positive improvement and p95 at most 10 ms. The pipeline rechecks the compared champion before assigning `trip-duration@challenger` to version **1**. [Promotion](.github/workflows/promote.yaml) is a separate approval step.

Local provenance from the saved run report and MLflow metadata:

- Training source `2eccd79ae026c5f46add25018e6e9dd6f05e8ba8`
- Dagster run `5f37909c-51c2-44be-bdf0-4b5275e0ef0c`
- MLflow run `6566ecb2ea6f43c38d3701fa9629e3fd`

[Hosted release checks](docs/results.md) document a separate validation exercise. Passing CI alone does not establish deployment.

## Run the local example

From the repository root on the prepared workstation, use the existing Python 3.12 environments in `app/.venv` and `pipelines/.venv`. No credentials or environment exports are needed. **A fresh clone lacks the private artifacts.** The [CLI](scripts/interview_eta.py) requires the exact trusted `data/tripeta-interview/python_model.pkl` matching its SHA-256. The [browser demo](scripts/interview_web.py) also reads `input.json`, `result.json` and `MLmodel` there. Never substitute an untrusted pickle.

```sh
pipelines/.venv/bin/python -B scripts/interview_eta.py '{"pickup_zone_id":132,"dropoff_zone_id":230,"pickup_datetime":"2024-05-03T17:05:00"}'
```

Expected features include hour 17 and weekday 5. The lookup supplies 17.86 miles. The model returns 63.45 minutes, giving an approximate arrival of 18:08.

```sh
pipelines/.venv/bin/python -B scripts/interview_web.py
```

Open [the local page](http://127.0.0.1:8765/), click **Predict trip duration**, then expand the evaluation details. Stop with Control-C. The button runs the fixed example on this computer. The demo reads the saved model directly and does not consult a live alias.

Inspect the recorded metrics and identity without retraining:

```sh
jq '{run_id,git_sha,feature_contract,beats_champion,rows,evaluation}' data/tripeta-interview/result.json
cat data/tripeta-interview/registered_model_meta
grep -E '^(run_id|model_id):' data/tripeta-interview/MLmodel
```

### API behavior

For `POST /predict`, the app calls the [serving service](serving/src/servingapp/main.py) through `SERVING_URL`. Serving resolves `MODEL_ALIAS` (default `champion`) through MLflow. On a fresh start without a promoted champion, the default service has no model to serve and returns 503 for predictions. If serving is unset, times out or fails, the app returns **12.25 minutes** with `model.name = static-median`. Check the response model name, alias and version before treating a successful HTTP response as trained inference.

## Origins and scope

TripETA builds on the [balwa/nyc-taxi-mlops-lab course template](https://github.com/balwa/nyc-taxi-mlops-lab). The stage commits extend the template with S0 infrastructure and app delivery, S1 ingestion and quality enforcement, S2 gated training, S3 serving and blue-green rollback, S4 recovery verification and S5 monitoring connection preparation. Later work added [hosted release controls](.github/workflows/cd.yaml). The local interview helpers are separate from those stages. OpenAI Codex assisted with the demo helpers and this documentation.
