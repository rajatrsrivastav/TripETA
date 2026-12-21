"""Manually run the approved training pipeline from local TLC files, without Redshift."""

from pathlib import Path

import dagster as dg
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from tripmodel import LABEL, REQUIRED

from .contracts import features_contract, trips_schema
from .defs.quality import QualityPolicy, quality_outcomes
from .defs.schema_check import normalized_schema
from .defs.training import (
    TrainingWindow,
    beats_champion,
    challenger,
    evaluate_candidate,
    register_candidate,
    window_months,
)
from .resources import MlflowTracking, read_footer


class ParquetWindow(TrainingWindow):
    data_dir: str


STAGED_COLUMNS = [
    "vendorid", "tpep_pickup_datetime", "tpep_dropoff_datetime", "pulocationid",
    "dolocationid", "passenger_count", "trip_distance", "ratecodeid", "payment_type",
    "fare_amount", "total_amount",
]
ZONES = REQUIRED[:2]


def prepare_month(path: Path, month: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    parquet = pq.ParquetFile(path)
    footer = read_footer(path)
    if normalized_schema(footer.columns) != normalized_schema(trips_schema()):
        raise dg.Failure(f"{month}: ordered raw schema differs from the frozen contract.")
    names = {column.name.casefold(): column.name for column in footer.columns}
    raw = parquet.read(columns=[names[name] for name in STAGED_COLUMNS]).to_pandas()
    raw.columns = STAGED_COLUMNS
    pickup, dropoff = raw["tpep_pickup_datetime"], raw["tpep_dropoff_datetime"]
    duration = (dropoff.dt.floor("s") - pickup.dt.floor("s")).dt.total_seconds() / 60
    zones = raw[["pulocationid", "dolocationid"]]
    invalid_zones = ((zones < 1) | (zones > 263)).any(axis=1)
    invalid_durations = (duration <= 0) | (duration > 180)
    metrics = {
        "raw_rows": footer.num_rows,
        "staged_rows": len(raw),
        "null_timestamps": int((pickup.isna() | dropoff.isna()).sum()),
        "null_zones": int(zones.isna().any(axis=1).sum()),
        "null_passengers": int(raw["passenger_count"].isna().sum()),
        "null_distances": int(raw["trip_distance"].isna().sum()),
        "invalid_durations": int(invalid_durations.sum()),
        "invalid_zones": int(invalid_zones.sum()),
        "negative_distances": int((raw["trip_distance"] < 0).sum()),
        "negative_passengers": int((raw["passenger_count"] < 0).sum()),
        "duplicate_rows": int(raw.duplicated().sum()),
    }
    _, warnings, blockers = quality_outcomes(QualityPolicy(), metrics)
    if blockers:
        raise dg.Failure(f"{month}: blocking data-quality limits exceeded: {', '.join(blockers)}")
    if warnings:
        dg.get_dagster_logger().warning("%s: data-quality warnings: %s", month, ", ".join(warnings))

    start = pd.Period(month, freq="M")
    # Keep the training/holdout split chronological even if TLC puts a pickup in the wrong file.
    valid = ~invalid_durations & ~invalid_zones & pickup.ge(start.start_time) & pickup.lt((start + 1).start_time)
    features = pd.DataFrame({
        "pickup_zone_id": raw.loc[valid, "pulocationid"].astype("int32"),
        "dropoff_zone_id": raw.loc[valid, "dolocationid"].astype("int32"),
        "pickup_hour": pickup[valid].dt.hour.astype("int16"),
        "pickup_dow": ((pickup[valid].dt.dayofweek + 1) % 7).astype("int16"),
        LABEL: duration[valid],
    })
    distance = raw.loc[valid, "trip_distance"]
    known = distance.gt(0) & np.isfinite(distance)
    distances = features.loc[known, ZONES].assign(est_distance_miles=distance[known])
    return features.reset_index(drop=True), distances.reset_index(drop=True)


def load_boroughs(path: Path) -> dict[int, str]:
    first_zone, last_zone = features_contract()["inputs"][0]["range"]
    zones = pd.read_csv(path, usecols=["LocationID", "Borough"], keep_default_na=False)
    zones = zones[zones["LocationID"].between(first_zone, last_zone)]
    ids = zones["LocationID"]
    missing_borough = zones["Borough"].str.strip().isin(["", "N/A", "Unknown"])
    if ids.duplicated().any() or set(ids) != set(range(first_zone, last_zone + 1)) or missing_borough.any():
        raise dg.Failure("The zone lookup must have one known borough per supported location.")
    return dict(zip(zones["LocationID"], zones["Borough"], strict=True))


@dg.asset(group_name="model", kinds={"parquet"}, io_manager_def=dg.mem_io_manager)
def trip_features(config: ParquetWindow) -> dict:
    months = window_months(config)
    root = Path(config.data_dir)
    boroughs = load_boroughs(root / "taxi_zone_lookup.csv")
    train, distances = [], []
    for month in months[:-1]:
        features, month_distances = prepare_month(root / f"yellow_tripdata_{month}.parquet", month)
        train.append(features)
        distances.append(month_distances)
    holdout, _ = prepare_month(root / f"yellow_tripdata_{months[-1]}.parquet", months[-1])
    return {
        "train": pd.concat(train, ignore_index=True),
        "holdout": holdout,
        "distances": pd.concat(distances, ignore_index=True).groupby(ZONES, as_index=False).median(),
        "boroughs": boroughs,
        "training_window": f"{months[0]}..{months[-2]}",
        "holdout_month": months[-1],
    }


def valid_features(frame: pd.DataFrame) -> bool:
    contract = features_contract()
    columns = [*contract["inputs"], contract["label"]]
    if frame.empty or list(frame.columns) != [spec["name"] for spec in columns]:
        return False
    for spec in columns:
        series = frame[spec["name"]]
        if spec["type"] in {"integer", "smallint"} and not pd.api.types.is_integer_dtype(series):
            return False
        if not pd.api.types.is_numeric_dtype(series) or not series.between(
            *spec["range"], inclusive="right" if spec.get("exclusive_min") else "both"
        ).all() or series.isna().any():
            return False
    return True


@dg.asset_check(asset=trip_features, blocking=True)
def feature_contract(trip_features: dict) -> dg.AssetCheckResult:
    return dg.AssetCheckResult(passed=all(valid_features(trip_features[key]) for key in ("train", "holdout")))


@dg.asset(group_name="model", io_manager_def=dg.mem_io_manager)
def training_set(trip_features: dict) -> dict:
    return trip_features


@dg.asset(group_name="model", kinds={"mlflow"}, io_manager_def=dg.mem_io_manager)
def trained_model(training_set: dict, tracking: MlflowTracking) -> dict:
    return register_candidate(training_set, training_set["train"], training_set["distances"], tracking)


@dg.asset(group_name="model", kinds={"mlflow"}, io_manager_def=dg.mem_io_manager)
def eval_report(training_set: dict, trained_model: dict, tracking: MlflowTracking) -> dg.Output[dict]:
    return evaluate_candidate(
        trained_model, tracking, training_set["holdout"], training_set["boroughs"],
        lambda: (training_set["train"], training_set["distances"]),
    )


train_model = dg.define_asset_job("train_model", executor_def=dg.in_process_executor)
defs = dg.Definitions(
    assets=[trip_features, training_set, trained_model, eval_report, challenger],
    asset_checks=[feature_contract, beats_champion], jobs=[train_model],
    resources={"tracking": MlflowTracking(tracking_uri=dg.EnvVar("MLFLOW_TRACKING_URI"))},
)
