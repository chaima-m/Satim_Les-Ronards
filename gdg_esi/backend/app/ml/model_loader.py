"""Load the evaluated DevFest model and its original preprocessing bundle once."""
from __future__ import annotations

import csv
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any


DEFAULT_ARTIFACT_DIR = Path(__file__).resolve().parents[2] / "artifacts"


def _load_model_bundle() -> dict[str, Any] | None:
    """Return the trusted, bundled CatBoost pipeline, metadata, and holdout report.

    The pipeline pickle contains the trained CatBoostRegressor, original
    preprocessing functions, training series, and calendar features. It is a
    trusted project artifact and must only be loaded from the configured path.
    """
    artifact_dir = Path(os.environ.get("MODEL_ARTIFACT_DIR", DEFAULT_ARTIFACT_DIR))
    pipeline_path = artifact_dir / "forecast_pipeline.pkl"
    if not pipeline_path.is_file():
        return None

    import cloudpickle

    with pipeline_path.open("rb") as stream:
        payload = cloudpickle.load(stream)
    pipeline = payload.get("forecast_bank") if isinstance(payload, dict) else None
    if not callable(pipeline):
        raise ValueError(f"Forecast pipeline artifact is invalid: {pipeline_path}")

    cbm_path = artifact_dir / "catboost.cbm"
    if cbm_path.is_file():
        import numpy as np
        from catboost import CatBoostRegressor
        model = CatBoostRegressor()
        model.load_model(str(cbm_path))
        namespace = pipeline.__globals__
        embedded = namespace["model"]
        features, _, _ = namespace["features"](np.asarray([0]), np.asarray([16056]), np.asarray([1]))
        expected, actual = embedded.predict(features), model.predict(features)
        if len(embedded.feature_names_ or []) != len(model.feature_names_ or []) or not np.allclose(expected, actual, rtol=1e-6, atol=1e-7):
            raise ValueError("CatBoost binary does not match the supplied preprocessing pipeline.")
        namespace["model"] = model

    metadata_path = artifact_dir / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    metrics: list[dict[str, str]] = []
    metrics_path = artifact_dir / "october_evaluation.csv"
    if metrics_path.exists():
        with metrics_path.open(encoding="utf-8", newline="") as stream:
            metrics = list(csv.DictReader(stream))
    return {"pipeline": pipeline, "metadata": metadata, "metrics": metrics,
            "artifact_dir": str(artifact_dir)}


@lru_cache(maxsize=1)
def load_model_bundle() -> dict[str, Any] | None:
    """Load the optional ML stack; keep API endpoints usable if it is unavailable."""
    try:
        return _load_model_bundle()
    except Exception as exc:
        # The API serves its existing seasonal baseline when optional model
        # dependencies or the serialized bundle cannot be loaded.
        import logging
        logging.getLogger(__name__).warning("Forecast artifact unavailable; using baseline (%s)", type(exc).__name__)
        return None


def load_model(path: str | None = None):
    """Compatibility shim for callers expecting a single optional model."""
    if path:
        import cloudpickle
        with Path(path).open("rb") as stream:
            payload = cloudpickle.load(stream)
        return payload.get("forecast_bank") if isinstance(payload, dict) else payload
    bundle = load_model_bundle()
    return bundle["pipeline"] if bundle else None


def model_metrics() -> list[dict[str, Any]]:
    bundle = load_model_bundle()
    if not bundle:
        return []
    # The CSV has one row per bank. Return observed, bank-averaged metrics by
    # model and horizon; never substitute training metrics for holdout scores.
    groups: dict[tuple[str, int], dict[str, Any]] = {}
    metric_fields = ("WAPE", "MAE", "RMSE", "peak_MAE", "recall_pct", "precision_pct", "false_alarm_rate_pct")
    for row in bundle["metrics"]:
        key = (row["model"], int(row["h"]))
        entry = groups.setdefault(key, {"model": key[0], "horizon_hours": key[1], "banks": 0, "hours": 0,
                                        **{name: [] for name in metric_fields}})
        entry["banks"] += 1
        entry["hours"] += int(row["hours"])
        for name in metric_fields:
            value = row.get(name, "")
            if value not in (None, ""):
                entry[name].append(float(value))
    return [{**{k: v for k, v in entry.items() if k not in metric_fields},
             **{name.lower(): (sum(values) / len(values) if values else None)
                for name, values in ((n, entry[n]) for n in metric_fields)}}
            for entry in groups.values()]
