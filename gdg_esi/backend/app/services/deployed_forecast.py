from __future__ import annotations

import copy
import importlib.util
import logging
import math
import os
import sys
import warnings
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from threadpoolctl import threadpool_limits

from app.models import Bank, DatasetMissing, Event, PeakLabel, Transaction

logger = logging.getLogger(__name__)
ALGIERS = ZoneInfo("Africa/Algiers")
ELIGIBLE_EVENT_STATUSES = ("approved", "confirmed", "estimated")
IMPACT_LEVELS = {"low": "faible", "medium": "moyen", "high": "eleve"}
ALERT_HORIZONS = (1, 24, 168, 720)


class UnsupportedDeployedModelSelection(ValueError):
    pass


def _deployment_dir() -> Path:
    configured = os.getenv("DEPLOY_FINAL_DIR")
    if configured:
        return Path(configured)
    for parent in Path(__file__).resolve().parents:
        for directory in ("deploy_final (3)", "deploy_final"):
            candidate = parent / directory
            if candidate.is_dir():
                return candidate
    return Path("/models/deploy_final")


@lru_cache(maxsize=1)
def _load_deployed_model():
    root = _deployment_dir()
    source = root / "forecaster.py"
    strategy = _load_alert_policies()["final_forecast"]
    if strategy not in {"normal", "peaks"}:
        raise RuntimeError(
            f"The deployed final forecast strategy {strategy!r} is not supported."
        )
    artifacts = root / f"volume_model_{strategy}"
    if not source.is_file() or not (artifacts / "meta.json").is_file():
        raise RuntimeError(
            "The deployed forecaster or selected normal/peak volume model artifacts are missing."
        )

    try:
        spec = importlib.util.spec_from_file_location("satim_deploy_final_forecaster", source)
        if spec is None or spec.loader is None:
            raise ImportError("Could not load the deployed forecasting module.")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        model = module.Forecaster.load(artifacts)
    except Exception as exc:
        logger.exception("Could not load deploy_final (%s) forecasting artifacts.", strategy)
        raise RuntimeError("The selected deployed forecasting model could not be loaded.") from exc
    return module, model, strategy


@lru_cache(maxsize=1)
def _load_alert_policies() -> dict:
    path = _deployment_dir() / "alert_policies.joblib"
    if not path.is_file():
        raise RuntimeError("The deploy_final alert policy artifact is missing.")
    try:
        payload = joblib.load(path)
    except Exception as exc:
        logger.exception("Could not load deploy_final alert policies.")
        raise RuntimeError("The deploy_final alert policies could not be loaded.") from exc
    if not isinstance(payload, dict) or not {"policies", "levels"} <= payload.keys():
        raise RuntimeError("The deploy_final alert policy artifact has an invalid structure.")
    if payload.get("final_forecast") not in {"normal", "peaks", "hybrid"}:
        raise RuntimeError("The deploy_final artifact has no valid final forecast strategy.")
    if any(horizon not in payload["policies"] or horizon not in payload["levels"]
           for horizon in ALERT_HORIZONS):
        raise RuntimeError("The deploy_final alert policy artifact is missing a supported horizon.")
    return payload


def _event_rows(
    db: Session,
    bank: Bank,
    module,
    exclude_event_id: int | None = None,
) -> tuple[pd.DataFrame, list[Event]]:
    query = select(Event).where(
        Event.status.in_(ELIGIBLE_EVENT_STATUSES),
        (Event.bank_id == bank.id)
        | ((Event.bank_id.is_(None)) & (Event.visibility == "published")),
    )
    if exclude_event_id is not None:
        query = query.where(Event.id != exclude_event_id)
    events = db.scalars(query.order_by(Event.starts_at)).all()
    rows = []
    for event in events:
        impact = IMPACT_LEVELS.get((event.impact_level or "").lower(), "moyen")
        rows.append(module.make_event(
            event.id,
            event.title,
            event.category,
            event.starts_at,
            event.ends_at,
            channels=",".join(event.channels or []),
            impact=impact,
            bank_id=bank.code if event.bank_id is not None else None,
            source="dec" if event.bank_id is not None else "cal",
            scope=event.scope or "",
            confidence=event.confidence if event.confidence is not None else 1.0,
            known=event.validated_at or event.created_at,
            private=event.visibility == "organization_only",
        ))
    return pd.DataFrame(rows, columns=module.EVENT_COLS), events


def _refresh_bank_history(module, template, bank: Bank, rows, missing_rows):
    model = copy.copy(template)
    data = copy.copy(template.data)
    base = template.data
    bank_code = bank.code
    if bank_code not in data.banks:
        raise UnsupportedDeployedModelSelection(
            "The deployed model does not contain this bank's series."
        )

    if not rows:
        raise UnsupportedDeployedModelSelection(
            "No historical transaction data is available for this bank."
        )

    latest = max(module.local_time(row.occurred_at) for row in rows)
    current_hour = pd.Timestamp(datetime.now(ALGIERS).replace(minute=0, second=0, microsecond=0).replace(tzinfo=None))
    origin = max(latest, current_hour)
    origin_index = data.hour(origin)
    new_length = max(base.NT, origin_index + 1)

    series = data.series
    bank_rows = [
        index for index, row in enumerate(series.itertuples(index=False))
        if row.bank_id == bank_code
    ]
    row_by_channel = {
        module.norm(str(series.iloc[index].channel)): index
        for index in bank_rows
    }
    if not row_by_channel:
        raise UnsupportedDeployedModelSelection(
            "The deployed model has no channel series for this bank."
        )

    values = module.np.full((base.Y.shape[0], new_length), module.np.nan, dtype=base.Y.dtype)
    mask = module.np.zeros((base.mask.shape[0], new_length), dtype=bool)
    values[:, :base.NT] = base.Y
    mask[:, :base.NT] = base.mask
    for index in bank_rows:
        values[index, :] = module.np.nan
    total_row = data.NS + data.banks.index(bank_code)
    values[total_row, :] = module.np.nan

    for stamp, channel, volume in rows:
        row_index = row_by_channel.get(module.norm(str(channel)))
        if row_index is None:
            continue
        hour_index = data.hour(module.local_time(stamp))
        if 0 <= hour_index < new_length:
            values[row_index, hour_index] = float(volume or 0)

    for stamp, channel in missing_rows:
        row_index = row_by_channel.get(module.norm(str(channel)))
        if row_index is not None:
            hour_index = data.hour(module.local_time(stamp))
            if 0 <= hour_index < new_length:
                values[row_index, hour_index] = module.np.nan

    for hour_index in range(new_length):
        active_rows = [index for index in bank_rows if data.launch[index] <= hour_index]
        if active_rows:
            observed = values[active_rows, hour_index]
            if module.np.isfinite(observed).all():
                values[total_row, hour_index] = observed.sum()

    data.Y = values
    data.mask = mask
    data.NT = new_length
    data.capacity = dict(data.capacity)
    fallback_capacity = data.capacity.get(bank_code)
    capacity = (bank.details or {}).get("capacity_tx_per_hour")
    if capacity in (None, ""):
        capacity = fallback_capacity
    try:
        parsed_capacity = float(capacity) if capacity not in (None, "") else None
    except (TypeError, ValueError):
        logger.warning("Ignoring invalid transaction capacity for bank_id=%s.", bank.id)
        try:
            parsed_capacity = float(fallback_capacity)
        except (TypeError, ValueError):
            parsed_capacity = None
    data.capacity[bank_code] = (
        parsed_capacity
        if parsed_capacity is not None and math.isfinite(parsed_capacity)
        else float("inf")
    )
    model.data = data
    return model, origin, max(stamp for stamp, _, _ in rows)


def _float_or_none(value) -> float | None:
    return float(value) if value is not None and pd.notna(value) else None


def _alert_history(db: Session, model, module) -> np.ndarray:
    data = model.data
    history = np.array(data.Y[:data.NS], copy=True)
    rows_by_bank = {}
    for index, row in enumerate(data.series.itertuples(index=False)):
        rows_by_bank.setdefault(str(row.bank_id), []).append(
            (index, module.norm(str(row.channel)))
        )

    labels = db.execute(
        select(PeakLabel, Bank.code).outerjoin(Bank, PeakLabel.bank_id == Bank.id)
    ).all()
    all_channels = {"", "all", "tous", "tout", "*"}
    for label, bank_code in labels:
        if module.norm(label.label_type) not in {"incident_baisse", "maintenance"}:
            continue
        if label.bank_id is not None and bank_code is None:
            continue
        start = max(0, data.hour(module.local_time(label.starts_at)))
        end = min(history.shape[1], data.hour(module.local_time(label.ends_at)) + 1)
        if end <= start:
            continue
        banks = rows_by_bank.items() if bank_code is None else (
            (bank_code, rows_by_bank.get(bank_code, ())),
        )
        channel = module.norm(label.channel)
        for _, series_rows in banks:
            for index, channel_name in series_rows:
                if channel in all_channels or channel == channel_name:
                    history[index, start:end] = np.nan
    return history


def _alert_roll_mean(matrix: np.ndarray, width: int) -> np.ndarray:
    valid = np.isfinite(matrix)
    values = np.where(valid, matrix, 0.0)
    cumulative = np.cumsum(np.pad(values, ((0, 0), (1, 0))), axis=1)
    counts = np.cumsum(np.pad(valid.astype(float), ((0, 0), (1, 0))), axis=1)
    high = np.arange(1, matrix.shape[1] + 1)
    low = np.maximum(high - width, 0)
    count = counts[:, high] - counts[:, low]
    return np.where(
        count > 0,
        (cumulative[:, high] - cumulative[:, low]) / np.maximum(count, 1),
        np.nan,
    )


def _alert_event_timing(module, data, events, rows, targets, origins) -> pd.DataFrame:
    size = len(rows)
    since, to_end, length = (np.full(size, np.nan) for _ in range(3))
    to_next, best = np.full(size, 168.0), np.zeros(size)
    for event in events.itertuples(index=False):
        applies = module.applies_to(data, event)
        if not applies.any():
            continue
        start = (event.start - data.T0) / module.HOUR
        end = (event.end - data.T0) / module.HOUR
        known = -np.inf if pd.isna(event.known) else (event.known - data.T0) / module.HOUR
        seen = applies[rows] & (origins + 1 >= known)
        active = seen & (targets + 1 > start) & (targets < end) & (event.strength >= best)
        since[active] = targets[active] - start
        to_end[active] = end - targets[active]
        length[active] = end - start
        best[active] = event.strength
        upcoming = seen & (targets + 1 <= start) & (start - targets < to_next)
        to_next[upcoming] = start - targets[upcoming]
    return pd.DataFrame({
        "evt_since": since,
        "evt_to_end": to_end,
        "evt_len": length,
        "evt_progress": since / length,
        "evt_to_next": to_next,
    })


def _alert_features(
    module,
    model,
    events: pd.DataFrame,
    history: np.ndarray,
    usual_matrix: np.ndarray,
    surge: np.ndarray,
    rows: np.ndarray,
    targets: np.ndarray,
    leads: np.ndarray,
    model_horizon: int,
    mean_168: np.ndarray,
    mean_672: np.ndarray,
    sd_168: np.ndarray,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    data = model.data
    origins = targets - leads
    dates = data.time(targets)
    past = lambda hours: module.lag_values(history, rows, hours)
    usual = module.lag_values(usual_matrix, rows, targets)

    floor = np.full(len(targets), np.nan)
    periods = dates.to_period("M")
    for month in periods.unique():
        end = data.hour(month.start_time) - max(ALERT_HORIZONS)
        selected = periods == month
        if end > 0:
            window = history[:, max(0, end - 8 * 168):end]
            observed = np.isfinite(window).any(axis=1)
            level = np.full(data.NS, np.nan)
            if observed.any():
                level[observed] = np.nanpercentile(window[observed], 95, axis=1)
            floor[selected] = 0.08 * level[rows[selected]]
    threshold = np.maximum(1.30 * usual, usual + floor)
    threshold[(usual <= 0) | (targets < data.launch[rows])] = np.nan

    # The notebook trains alert policies with an EventFeatures instance that has
    # no fitted volume-model effects; keep policy features independent of them.
    features = module.EventFeatures(model.ev.categories).build(
        data, events, rows, targets, origins
    )
    features = features.assign(
        series=rows,
        hour=dates.hour,
        weekday=dates.dayofweek,
        day=dates.day,
        month_end=dates.is_month_end,
        usual=usual,
        threshold=threshold,
    )
    features = pd.concat(
        [features, _alert_event_timing(module, data, events, rows, targets, origins)],
        axis=1,
    )
    for lag in (0, 1, 2, 24, 168):
        features[f"origin_lag_{lag}"] = np.log1p(past(origins - lag))
    for days in (1, 7, 14, 28, 35, 42, 49, 56):
        if days * 24 >= model_horizon:
            features[f"same_hour_{days}d"] = (
                past(targets - days * 24) + 1
            ) / (usual + 1)

    recent = np.column_stack([
        module.lag_values(surge, rows, origins - lag) for lag in range(24)
    ])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        features["surge_0"] = recent[:, 0]
        features["surge_1"] = recent[:, 1]
        features["surge_2"] = recent[:, 2]
        features["surge_mean3"] = np.nanmean(recent[:, :3], axis=1)
        features["surge_mean6"] = np.nanmean(recent[:, :6], axis=1)
        features["surge_mean24"] = np.nanmean(recent, axis=1)
        features["surge_max6"] = np.nanmax(recent[:, :6], axis=1)
    features["high_hours6"] = (recent[:, :6] > np.log(1.20)).sum(axis=1)
    features["high_hours24"] = (recent > np.log(1.20)).sum(axis=1)
    features["vs_last_week"] = np.log1p(past(origins)) - np.log1p(past(origins - 168))

    lead = targets - origins
    first = 168 * ((lead + 167) // 168)
    rhythm = np.column_stack([
        module.lag_values(surge, rows, targets - first - 168 * week)
        for week in range(8)
    ])
    need = np.log1p(threshold) - np.log1p(usual)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        features["surge_mean168"] = module.lag_values(mean_168, rows, origins)
        features["surge_mean672"] = module.lag_values(mean_672, rows, origins)
        sd = module.lag_values(sd_168, rows, origins)
        features["surge_sd168"] = sd
        features["need"] = need
        features["need_z"] = need / np.maximum(sd, 0.03)
        features["need_vs_drift"] = need - features["surge_mean168"].to_numpy()
        features["wk_peak_freq"] = np.nanmean(
            np.where(np.isfinite(rhythm), (rhythm > np.log(1.30)).astype(float), np.nan),
            axis=1,
        )
        features["wk_mean_surge"] = np.nanmean(rhythm, axis=1)
        features["wk_max_surge"] = np.nanmax(rhythm, axis=1)
    meta = pd.DataFrame({
        "row": rows,
        "t": targets,
        "target_time": dates,
        "h": leads,
        "threshold": threshold,
        "usual": usual,
    })
    return features, meta


def _score_alert_policies(
    db: Session,
    model,
    module,
    events: pd.DataFrame,
    bank: Bank,
    origin,
    hours: int,
) -> dict[tuple[str, int], dict]:
    bundle = _load_alert_policies()
    data = model.data
    bank_rows = np.flatnonzero(data.series.bank_id.to_numpy() == bank.code)
    if not len(bank_rows):
        return {}

    history = _alert_history(db, model, module)
    padded = np.full((data.NS, data.NT + max(ALERT_HORIZONS) + 1), np.nan)
    padded[:, :data.NT] = history
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        usual_stack = np.stack([
            np.pad(
                padded[:, :-168 * weeks],
                ((0, 0), (168 * weeks, 0)),
                constant_values=np.nan,
            )
            for weeks in range(5, 13)
        ])
        usual_matrix = np.where(
            np.isfinite(usual_stack).sum(axis=0) >= 3,
            np.nanmedian(usual_stack, axis=0),
            np.nan,
        )
    surge = np.log1p(history) - np.log1p(usual_matrix[:, :data.NT])
    mean_168 = _alert_roll_mean(surge, 168)
    mean_672 = _alert_roll_mean(surge, 672)
    sd_168 = np.sqrt(np.maximum(_alert_roll_mean(surge ** 2, 168) - mean_168 ** 2, 0))
    origin_index = data.hour(origin)
    parts = []
    previous = 0
    for model_horizon in ALERT_HORIZONS:
        leads = np.arange(previous + 1, min(model_horizon, hours) + 1)
        previous = model_horizon
        if not len(leads):
            continue
        targets = origin_index + leads
        rows = np.tile(bank_rows, len(leads))
        target_rows = np.repeat(targets, len(bank_rows))
        lead_rows = np.repeat(leads, len(bank_rows))
        features, meta = _alert_features(
            module,
            model,
            events,
            history,
            usual_matrix,
            surge,
            rows,
            target_rows,
            lead_rows,
            model_horizon,
            mean_168,
            mean_672,
            sd_168,
        )
        estimator = bundle["policies"][model_horizon][0]
        with threadpool_limits(limits=2):
            risk = estimator.predict_proba(
                features[list(estimator.feature_names_in_)]
            )[:, 1]
        meta["model_horizon"] = model_horizon
        parts.append((meta, risk))
        if model_horizon >= hours:
            break
    if not parts:
        return {}

    meta = pd.concat([part[0] for part in parts], ignore_index=True)
    risk = np.concatenate([part[1] for part in parts])
    smoothed = pd.DataFrame({"row": meta.row.to_numpy(), "risk": risk}).groupby(
        "row", sort=False
    )["risk"].transform(
        lambda values: values.rolling(3, center=True, min_periods=1).mean()
    ).to_numpy()

    results = {}
    series = data.series
    for item, smoothed_probability, raw_probability in zip(
        meta.itertuples(index=False), smoothed, risk, strict=True
    ):
        model_horizon = int(item.model_horizon)
        thresholds = bundle["levels"][model_horizon]
        probability = float(
            smoothed_probability if thresholds["smooth"] else raw_probability
        )
        if not np.isfinite(item.threshold):
            level = "Insufficient history"
        elif probability >= thresholds["warn"]:
            level = "Warning"
        elif probability >= thresholds["watch"]:
            level = "Watch"
        else:
            level = "No alert"
        channel = module.norm(str(series.iloc[int(item.row)].channel))
        results[(channel, int(item.h))] = {
            "probability": probability,
            "threshold_volume": _float_or_none(item.threshold),
            "level": level,
            "model_horizon": model_horizon,
        }
    return results


def generate_forecast(
    db: Session,
    bank: Bank,
    hours: int,
    channel: str | None = None,
    rise_pct: float = 30.0,
    absolute_threshold: int | None = None,
    exclude_event_id: int | None = None,
    include_all_channels: bool = False,
) -> tuple[list[dict], dict]:
    if not 1 <= hours <= 720:
        raise ValueError("The deployed model supports forecast horizons from 1 through 720 hours.")
    if not bank.code:
        raise UnsupportedDeployedModelSelection("This bank has no model code.")

    module, template, strategy = _load_deployed_model()
    strategy_label = "peak-aware" if strategy == "peaks" else "normal"
    history_rows = db.execute(
        select(
            Transaction.occurred_at,
            Transaction.channel,
            func.sum(Transaction.volume),
        )
        .where(Transaction.bank_id == bank.id, Transaction.source == "dataset")
        .group_by(Transaction.occurred_at, Transaction.channel)
        .order_by(Transaction.occurred_at)
    ).all()
    missing_rows = db.execute(
        select(DatasetMissing.occurred_at, DatasetMissing.channel)
        .where(DatasetMissing.bank_id == bank.id)
    ).all()
    model, origin, data_cutoff = _refresh_bank_history(
        module, template, bank, history_rows, missing_rows
    )
    supported_channels = {
        module.norm(str(row.channel)) for row in model.data.series.itertuples(index=False)
        if row.bank_id == bank.code
    }
    if channel and module.norm(channel) not in supported_channels:
        raise UnsupportedDeployedModelSelection(
            "The deployed model does not contain this payment-channel series."
        )

    events, event_records = _event_rows(db, bank, module, exclude_event_id)
    absolute = {bank.code: absolute_threshold} if absolute_threshold is not None else None
    predictions = model.predict(
        events,
        bank.code,
        horizon=hours,
        origin=origin,
        rise_pct=rise_pct,
        absolute=absolute,
        include_private=True,
    )
    origin_index = model.data.hour(origin)
    forecast_end = origin_index + hours
    has_relevant_events = any(
        model.data.hour(module.local_time(event.ends_at)) > origin_index + 1
        and model.data.hour(module.local_time(event.starts_at))
        <= forecast_end + module.PRE_EVENT_HOURS
        and (
            not channel
            or not event.channels
            or module.norm(channel) in {module.norm(item) for item in event.channels}
        )
        for event in event_records
    )
    no_event_predictions = predictions
    if has_relevant_events:
        no_event_predictions = model.predict(
            pd.DataFrame(columns=module.EVENT_COLS),
            bank.code,
            horizon=hours,
            origin=origin,
            rise_pct=rise_pct,
            absolute=absolute,
            include_private=True,
        )
    alert_scores = (
        _score_alert_policies(db, model, module, events, bank, origin, hours)
        if include_all_channels or channel
        else {}
    )
    no_event_by_key = {
        (module.norm(row.channel), int(row.h)): row
        for row in no_event_predictions.itertuples(index=False)
    }
    output = []
    for row in predictions.itertuples(index=False):
        row_channel = module.norm(row.channel)
        if channel and row_channel != module.norm(channel):
            continue
        if not channel and not include_all_channels and row_channel != "all":
            continue
        no_event = no_event_by_key[(module.norm(row.channel), int(row.h))]
        predicted = float(row.forecast)
        baseline = float(no_event.forecast)
        event_delta_pct = 100 * (predicted - baseline) / max(abs(baseline), 1.0)
        timestamp = row.target_time
        if hasattr(timestamp, "to_pydatetime"):
            timestamp = timestamp.to_pydatetime()
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=ALGIERS)
        else:
            timestamp = timestamp.astimezone(ALGIERS)
        point = {
            "timestamp": timestamp.isoformat(),
            "baseline_volume": round(baseline),
            "predicted_volume": round(predicted),
            "lower_bound": round(float(row.lower)),
            "upper_bound": round(float(row.upper)),
            "usual_volume": _float_or_none(row.usual),
            "threshold_volume": _float_or_none(row.threshold),
            "alert_probability": round(float(row.probability), 4),
            "alert": bool(row.alert),
            "alert_should_notify": False,
            "event_uplift_pct": round(event_delta_pct, 2),
            "model": f"deploy_final_catboost_{strategy}",
            "forecast_strategy": strategy,
            "channel": "all" if row_channel == "all" else row.channel,
            "is_demo": False,
        }
        policy = alert_scores.get((row_channel, int(row.h)))
        if policy:
            point.update({
                "volume_alert_probability": point["alert_probability"],
                "volume_alert": point["alert"],
                "alert_probability": policy["probability"],
                "threshold_volume": policy["threshold_volume"],
                "alert": policy["level"] == "Warning",
                "alert_level": policy["level"],
                "alert_model_horizon": policy["model_horizon"],
                "alert_should_notify": (
                    policy["level"] == "Warning" and int(row.h) <= 24
                ),
            })
        output.append(point)

    horizon_start = origin.replace(tzinfo=ALGIERS)
    horizon_end = horizon_start + timedelta(hours=hours)
    eligible_events = [
        {
            "id": event.id,
            "title": event.title,
            "category": event.category,
            "status": event.status,
            "starts_at": event.starts_at,
            "ends_at": event.ends_at,
            "impact_level": event.impact_level,
            "visibility": event.visibility,
        }
        for event in event_records
        if event.starts_at <= horizon_end and event.ends_at >= horizon_start
        if not channel or not event.channels
        or module.norm(channel) in {module.norm(item) for item in event.channels}
    ]
    latest_local = module.local_time(data_cutoff).to_pydatetime()
    if latest_local.tzinfo is None:
        latest_local = latest_local.replace(tzinfo=ALGIERS)
    else:
        latest_local = latest_local.astimezone(ALGIERS)
    artifact_cutoff = (
        (template.data.T0 + timedelta(hours=template.data.NT - 1))
        .replace(tzinfo=ALGIERS)
        .isoformat()
    )
    try:
        capacity = float(model.data.capacity.get(bank.code))
        if not math.isfinite(capacity):
            capacity = None
    except (TypeError, ValueError):
        capacity = None
    model_info = {
        "selected_model": f"deploy_final CatBoost ({strategy_label})",
        "forecast_strategy": strategy,
        "training_performed": False,
        "validation": None,
        "validation_note": "No machine-readable evaluation report was included with deploy_final.",
        "forecast_origin": origin.replace(tzinfo=ALGIERS).isoformat(),
        "data_cutoff": latest_local.isoformat(),
        "artifact_data_cutoff": artifact_cutoff,
        "capacity_tx_per_hour": capacity,
        "supported_horizons": [1, 24, 168, 720],
        "events_considered": eligible_events,
        "note": (
            f"Forecasts use the deploy_final {strategy_label} model with fixed parameters and artifact "
            f"data through {artifact_cutoff}; "
            f"transaction inputs are refreshed through {latest_local.isoformat()}. These are estimates, "
            "and actual outcomes may differ."
        ),
        "event_impact_note": (
            "Event deltas compare model estimates with and without eligible event features; "
            "they are not causal effects or guaranteed outcomes."
        ),
    }
    return output, model_info
