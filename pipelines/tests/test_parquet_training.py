from pathlib import Path

import dagster as dg
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from labpipes.contracts import trips_schema
from labpipes.parquet_training import defs, load_boroughs, prepare_month, valid_features


def test_parquet_job_preserves_both_blocking_checks():
    graph = defs.resolve_job_def("train_model").asset_layer.asset_graph
    for asset, check in (("trip_features", "feature_contract"), ("eval_report", "beats_champion")):
        assert graph.get(dg.AssetCheckKey(dg.AssetKey(asset), check)).blocking


def test_rejects_bad_raw_schema_and_insufficient_month(tmp_path: Path):
    path = tmp_path / "trips.parquet"
    pq.write_table(pa.table({"wrong": [1]}), path)
    with pytest.raises(dg.Failure, match="ordered raw schema"):
        prepare_month(path, "2024-01")

    arrow_types = {
        "INT32": pa.int32(), "INT64": pa.int64(), "DOUBLE": pa.float64(), "STRING": pa.string(),
        "TIMESTAMP_MICROS": pa.timestamp("us"),
    }
    arrays = {col.name: pa.array([None], type=arrow_types[col.type]) for col in trips_schema()}
    pq.write_table(pa.table(arrays), path)
    with pytest.raises(dg.Failure, match="blocking data-quality limits exceeded"):
        prepare_month(path, "2024-01")


def test_rejects_feature_leakage_and_invalid_values():
    frame = pd.DataFrame({"pickup_zone_id": [132], "dropoff_zone_id": [230], "pickup_hour": [17],
                          "pickup_dow": [5], "duration_min": [30.0]})
    assert valid_features(frame)
    assert not valid_features(frame.assign(trip_distance=4.0))
    assert not valid_features(frame.assign(duration_min=0.0))
    assert not valid_features(frame.assign(pickup_hour=24))
    assert not valid_features(frame.assign(pickup_zone_id=132.0))


def test_borough_lookup_ignores_tlc_sentinels_outside_supported_zones(tmp_path: Path):
    path = tmp_path / "taxi_zone_lookup.csv"
    zones = pd.DataFrame({"LocationID": range(1, 266), "Borough": ["Queens"] * 263 + ["Unknown", "N/A"]})
    zones.to_csv(path, index=False)
    assert load_boroughs(path) == dict.fromkeys(range(1, 264), "Queens")

    zones.loc[0, "Borough"] = "N/A"
    zones.to_csv(path, index=False)
    with pytest.raises(dg.Failure, match="one known borough per supported location"):
        load_boroughs(path)
