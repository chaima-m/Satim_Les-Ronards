"""Forecast error metrics and a reproducible reader for the archived comparison."""
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.metrics import mean_absolute_error, mean_squared_error


def evaluate(actual, predicted):
    actual, predicted = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    error = np.abs(actual - predicted)
    denominator = np.abs(actual).sum()
    return {"mae": float(mean_absolute_error(actual, predicted)),
            "rmse": float(np.sqrt(mean_squared_error(actual, predicted))),
            "wape_pct": float(100 * error.sum() / denominator) if denominator else None,
            "mape_nonzero_pct": float(100 * np.mean(error[actual != 0] / np.abs(actual[actual != 0]))
                                      if np.any(actual != 0) else None)}


def summarize_archived_report(path: str | Path | None = None):
    """Group supplied per-bank scores by model/horizon; does not re-evaluate them."""
    target = Path(path) if path else Path(__file__).resolve().parents[2] / "artifacts" / "october_evaluation.csv"
    fields = ("WAPE", "MAE", "RMSE", "peak_MAE", "recall_pct", "precision_pct", "false_alarm_rate_pct")
    groups = defaultdict(lambda: {name: [] for name in fields} | {"banks": 0, "hours": []})
    with target.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            group = groups[(row["model"], int(row["h"]))]
            group["banks"] += 1
            group["hours"].append(int(row["hours"]))
            for name in fields:
                if row.get(name, ""):
                    group[name].append(float(row[name]))
    return [{"model": model, "horizon_hours": horizon, "banks": values["banks"],
        "mean_evaluated_hours_per_bank": sum(values["hours"]) / max(1, len(values["hours"])),
        **{name.lower(): (sum(values[name]) / len(values[name]) if values[name] else None) for name in fields}}
        for (model, horizon), values in sorted(groups.items(), key=lambda key: (key[0][0], key[0][1]))]


if __name__ == "__main__":
    print(json.dumps({"source": "archived report; exact evaluation split not recorded",
                      "metrics": summarize_archived_report()}, indent=2))
